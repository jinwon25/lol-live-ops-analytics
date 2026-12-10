"""현재 패치 KR 솔로랭크 표본을 티어별 층화 추출 + BFS 연쇄 확장으로 수집한다."""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import math
import os
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
from dotenv import load_dotenv

from service.evidence import catalogue, review_store
from service.meta import (
    aggregate,
    clean_game,
    latest_previous_patch_report,
    save_patch_to_history,
)
from service.riot import RiotError, RiotGateway
from service.riot_transport import DEFAULT_APP_LIMITS, configure_json_logger

TIERS = [
    'IRON',
    'BRONZE',
    'SILVER',
    'GOLD',
    'PLATINUM',
    'EMERALD',
    'DIAMOND',
    'MASTER',
]
LOW_ELO_TIERS = ['IRON', 'BRONZE', 'SILVER', 'GOLD']
DIVISIONS = ('II', 'III', 'I', 'IV')
DEFAULT_DIVISION = 'II'
APEX_TIERS = frozenset({'MASTER', 'GRANDMASTER', 'CHALLENGER'})
RANKED_SOLO_QUEUE = 'RANKED_SOLO_5x5'
RANKED_SOLO_QUEUE_ID = 420
MIN_REQUEST_DELAY_SECONDS = 1.25
ADAPTIVE_MIN_DELAY_SECONDS = 0.05
ADAPTIVE_SAFETY_RATIO = 0.88
TRANSIENT_RETRY_SLEEP_SECONDS = 2.0
DEFAULT_HTTP_TIMEOUT_SECONDS = 15.0
CHECKPOINT_FLUSH_INTERVAL = 25
MAX_FRONTIER_PER_TIER = 200
MAX_QUERIED_PUUIDS = 20000

collector_logger = configure_json_logger('lol_live_ops.collector')


class _BudgetReached(Exception):
    """Raised internally when --max-calls budget is cleanly reached."""


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def save_checkpoint(path: Path, state: dict[str, Any]) -> None:
    """Persist checkpoint atomically as compact gzipped JSON (gitignored .local/)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    encoded = json.dumps(state, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    with gzip.open(temporary, 'wb', compresslevel=6) as handle:
        handle.write(encoded)
    temporary.replace(path)


def load_checkpoint(gz_path: Path, legacy_path: Path) -> dict[str, Any] | None:
    """Load gzipped checkpoint if present, falling back cleanly to legacy uncompressed JSON."""
    if gz_path.exists():
        with gzip.open(gz_path, 'rb') as handle:
            data = json.loads(handle.read().decode('utf-8'))
            return data if isinstance(data, dict) else None
    if legacy_path.exists():
        data = json.loads(legacy_path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    return None


def compute_adaptive_delay(budget: Any, host: str, fallback_delay: float) -> float:
    """Compute a safe inter-request delay from RiotGateway's header-learned rate limits.

    - Dev/Personal key (20/1s, 100/120s) -> ~1.36s (88% utilization, zero 429s)
    - Production key (500/10s, 30000/600s) -> 0.05s (auto scales up with zero code changes)
    """
    if fallback_delay <= 0.0:
        return 0.0
    limits = getattr(budget, 'limits', {}).get(host) or DEFAULT_APP_LIMITS
    candidates = [
        seconds / max(limit * ADAPTIVE_SAFETY_RATIO, 1.0)
        for seconds, limit in limits.items()
        if isinstance(seconds, int) and isinstance(limit, int) and seconds > 0 and limit > 0
    ]
    if not candidates:
        return fallback_delay
    return max(ADAPTIVE_MIN_DELAY_SECONDS, round(max(candidates), 3))


def select_rotated_division(window_end: datetime, divisions: list[str] | tuple[str, ...]) -> tuple[str, int]:
    """Deterministically rotate division and league page across 4-hour collection slots."""
    if not divisions:
        return DEFAULT_DIVISION, 1
    slot = int(window_end.timestamp()) // 14400
    division = divisions[slot % len(divisions)]
    page_offset = (slot // len(divisions)) % 3
    return division, page_offset + 1


def _cohort_key(scope: dict[str, Any]) -> tuple[Any, ...]:
    """Identify compatible patch checkpoints so division/page rotation accumulates seamlessly."""
    return (
        scope.get('region'),
        scope.get('queue'),
        scope.get('patch'),
        tuple(scope.get('seed_tiers') or ()),
    )


def build_league_endpoint(
    tier_or_queue: str,
    tier_or_division: str = DEFAULT_DIVISION,
    division: str | None = None,
) -> str:
    """Return the Riot League-V4 endpoint path for the given tier (supports both 2-arg and 3-arg forms)."""
    if division is not None:
        queue = tier_or_queue
        normalized_tier = tier_or_division.upper()
        resolved_division = division
    else:
        queue = RANKED_SOLO_QUEUE
        normalized_tier = tier_or_queue.upper()
        resolved_division = tier_or_division

    if normalized_tier == 'MASTER':
        return f'/lol/league/v4/masterleagues/by-queue/{queue}'
    if normalized_tier == 'GRANDMASTER':
        return f'/lol/league/v4/grandmasterleagues/by-queue/{queue}'
    if normalized_tier == 'CHALLENGER':
        return f'/lol/league/v4/challengerleagues/by-queue/{queue}'
    return f'/lol/league/v4/entries/{queue}/{normalized_tier}/{resolved_division}'


def allocate_stratified_seeds(
    tier_seed_maps_or_total: dict[str, dict[str, int]] | int,
    total_seeds_or_tiers: int | list[str] | tuple[str, ...] = TIERS,
    tiers: list[str] | tuple[str, ...] = TIERS,
) -> dict[str, int] | list[tuple[str, str]]:
    """Compute equal stratified quotas per tier or select round-robin PUUIDs per tier."""
    if isinstance(tier_seed_maps_or_total, int):
        total_quota = tier_seed_maps_or_total
        target_tiers = list(total_seeds_or_tiers) if isinstance(total_seeds_or_tiers, (list, tuple)) else list(tiers)
        if not target_tiers or total_quota <= 0:
            return {}
        base_quota, remainder = divmod(total_quota, len(target_tiers))
        return {tier: base_quota + (1 if idx < remainder else 0) for idx, tier in enumerate(target_tiers)}

    tier_seed_maps = tier_seed_maps_or_total
    total_seeds = int(total_seeds_or_tiers) if isinstance(total_seeds_or_tiers, int) else 40
    active_tiers = [tier for tier in tiers if tier_seed_maps.get(tier)]
    if not active_tiers or total_seeds <= 0:
        return []

    per_tier_quota = max(1, math.ceil(total_seeds / len(active_tiers)))
    ordered_by_tier: dict[str, list[str]] = {}
    for tier in active_tiers:
        candidates = tier_seed_maps[tier]
        sorted_puuids = sorted(
            candidates,
            key=lambda puuid: (-candidates[puuid], hashlib.sha256(puuid.encode()).hexdigest()),
        )
        ordered_by_tier[tier] = sorted_puuids[:per_tier_quota]

    stratified_list: list[tuple[str, str]] = []
    seen_puuids: set[str] = set()
    for slot_index in range(per_tier_quota):
        for tier in active_tiers:
            tier_candidates = ordered_by_tier.get(tier, [])
            if slot_index < len(tier_candidates):
                puuid = tier_candidates[slot_index]
                if puuid not in seen_puuids:
                    seen_puuids.add(puuid)
                    stratified_list.append((tier, puuid))
                    if len(stratified_list) >= total_seeds:
                        return stratified_list
    return stratified_list


def _pop_frontier_batch(
    frontier_by_tier: dict[str, list[str]],
    tiers: list[str],
    limit: int,
    queried_hashes: set[str],
) -> list[tuple[str, str]]:
    """Pop unqueried active PUUIDs round-robin across tiers from the BFS frontier."""
    batch: list[tuple[str, str]] = []
    seen_now: set[str] = set()
    while len(batch) < limit:
        progressed = False
        for tier in tiers:
            queue = frontier_by_tier.get(tier)
            if not queue:
                continue
            while queue:
                puuid = queue.pop(0)
                puuid_hash = hashlib.sha256(puuid.encode()).hexdigest()
                if puuid_hash in queried_hashes or puuid_hash in seen_now:
                    continue
                seen_now.add(puuid_hash)
                batch.append((tier, puuid))
                progressed = True
                break
            if len(batch) >= limit:
                break
        if not progressed:
            break
    return batch


def _enqueue_match_participants(
    raw_match: Any,
    seed_tier: str,
    frontier_by_tier: dict[str, list[str]],
    queried_hashes: set[str],
) -> int:
    """Harvest active current-patch participant PUUIDs into the ephemeral BFS frontier."""
    info = raw_match.get('info', {}) if isinstance(raw_match, dict) else {}
    participants = info.get('participants') if isinstance(info, dict) else None
    if not isinstance(participants, list):
        return 0
    queue = frontier_by_tier.setdefault(seed_tier, [])
    existing = set(queue)
    added = 0
    for p in participants:
        if len(queue) >= MAX_FRONTIER_PER_TIER:
            break
        if not isinstance(p, dict):
            continue
        puuid = p.get('puuid')
        if not isinstance(puuid, str) or not puuid or puuid in existing:
            continue
        if hashlib.sha256(puuid.encode()).hexdigest() in queried_hashes:
            continue
        queue.append(puuid)
        existing.add(puuid)
        added += 1
    return added


async def collect(args: argparse.Namespace) -> dict[str, Any]:
    load_dotenv(ROOT / 'service/.env', override=False)
    api_key = os.environ.get('RIOT_API_KEY', '').strip()
    if not api_key:
        raise SystemExit('RIOT_API_KEY 설정이 필요합니다.')

    cat = catalogue()
    patch = '.'.join(cat['version'].split('.')[:2])
    selected_tiers = list(args.tiers) if getattr(args, 'tiers', None) else list(TIERS)
    bfs_enabled = bool(getattr(args, 'bfs_expansion', False))
    adaptive_rate = bool(getattr(args, 'adaptive_rate', False))
    rotate_divisions = bool(getattr(args, 'rotate_divisions', False))
    divisions_arg = getattr(args, 'divisions', None)
    division_pool = (
        list(divisions_arg) if divisions_arg else (list(DIVISIONS) if rotate_divisions else [DEFAULT_DIVISION])
    )

    # 재실행해도 같은 기간을 조회하도록 종료 시각을 고정한다. 생략하면 지금 시각.
    window_end = getattr(args, 'end', None) or datetime.now(UTC)
    window_start = window_end - timedelta(days=args.days)
    cutoff = window_start.isoformat()

    active_division, start_page = (
        select_rotated_division(window_end, division_pool)
        if rotate_divisions or len(division_pool) > 1
        else (division_pool[0], 1)
    )

    scope = {
        'region': 'KR',
        'queue': RANKED_SOLO_QUEUE_ID,
        'patch': patch,
        'seed_tiers': selected_tiers,
        'seed_division': active_division,
        'seed_divisions': division_pool,
        'days': args.days,
        'seed_pages': args.pages,
        'sampling': (
            'stratified_4tier_bfs_snowball' if bfs_enabled else 'stratified_by_tier_season_games_desc_hash_tiebreak'
        ),
    }

    current_meta_path = ROOT / 'service/data/current_meta.json'
    history_path = ROOT / 'service/data/meta_history.json'
    if current_meta_path.is_file():
        try:
            existing_meta = json.loads(current_meta_path.read_text(encoding='utf-8'))
            existing_patch = str(existing_meta.get('scope', {}).get('patch', ''))
            if existing_patch and existing_patch != patch and int(existing_meta.get('games', 0)) > 0:
                save_patch_to_history(existing_meta, history_path)
        except (OSError, ValueError):
            pass

    checkpoint_gz = ROOT / '.local/meta-active-checkpoint.json.gz'
    checkpoint_legacy = ROOT / '.local/meta-active-checkpoint.json'
    state: dict[str, Any] = {
        'scope': scope,
        'games': {},
        'attempted': [],
        'tier_counts': {tier: 0 for tier in selected_tiers},
        'frontier_by_tier': {tier: [] for tier in selected_tiers},
        'queried_puuids': [],
    }
    saved = load_checkpoint(checkpoint_gz, checkpoint_legacy)
    if saved is not None:
        # Do not bypass Retry-After cooldown from a previous 429 response.
        if saved.get('not_before', 0) > time.time():
            wait_seconds = int(saved['not_before'] - time.time()) + 1
            raise SystemExit(f'이전 429 응답의 Retry-After 대기 중입니다. {wait_seconds}초 뒤 다시 실행하세요.')
        if _cohort_key(saved.get('scope', {})) == _cohort_key(scope) and not args.fresh:
            state = saved
            state['scope'] = scope
            state.setdefault('tier_counts', {tier: 0 for tier in selected_tiers})
            state.setdefault('frontier_by_tier', {tier: [] for tier in selected_tiers})
            state.setdefault('queried_puuids', [])
            for tier in selected_tiers:
                state['tier_counts'].setdefault(tier, 0)
                state['frontier_by_tier'].setdefault(tier, [])

    state['games'] = {key: game for key, game in state['games'].items() if game['played_at'] >= cutoff}
    attempted = set(state['attempted'])
    queried_puuids = set(state.get('queried_puuids', []))
    frontier_by_tier: dict[str, list[str]] = state['frontier_by_tier']
    initial_game_count = len(state['games'])
    dirty_matches = 0
    bfs_discovered = 0

    gateway_instance = RiotGateway()
    calls = 0
    last_call_ts = 0.0
    skipped = 0
    stopped = None
    budget_reached = False

    def flush_checkpoint(*, force: bool = False) -> None:
        nonlocal dirty_matches
        if not force and dirty_matches < CHECKPOINT_FLUSH_INTERVAL:
            return
        state['attempted'] = sorted(attempted)
        state['queried_puuids'] = sorted(queried_puuids)[-MAX_QUERIED_PUUIDS:]
        state['frontier_by_tier'] = {
            tier: frontier_by_tier.get(tier, [])[:MAX_FRONTIER_PER_TIER] for tier in selected_tiers
        }
        save_checkpoint(checkpoint_gz, state)
        dirty_matches = 0

    async with httpx.AsyncClient(
        headers={'X-Riot-Token': api_key},
        timeout=DEFAULT_HTTP_TIMEOUT_SECONDS,
        follow_redirects=False,
    ) as client:

        async def fetch_riot(host: str, path: str, params: dict[str, Any] | None = None) -> Any:
            nonlocal calls, last_call_ts
            for attempt in range(2):
                if calls >= args.max_calls:
                    raise _BudgetReached()
                effective_delay = (
                    compute_adaptive_delay(gateway_instance.budget, host, args.delay) if adaptive_rate else args.delay
                )
                if effective_delay > 0.0:
                    await asyncio.sleep(max(0.0, effective_delay - (time.monotonic() - last_call_ts)))
                last_call_ts = time.monotonic()
                calls += 1
                try:
                    return await gateway_instance.get(client, host, path, params)
                except RiotError as error:
                    if error.status == 502 and not attempt:
                        await asyncio.sleep(TRANSIENT_RETRY_SLEEP_SECONDS)
                        continue
                    # Local pre-flight budget wait (distinct from upstream Riot HTTP 429): sleep briefly once.
                    if (
                        error.status == 429
                        and not attempt
                        and error.message.startswith('호출 제한에 도달했습니다')
                        and 0 < (error.retry_after or 0) <= 15
                    ):
                        await asyncio.sleep(float(error.retry_after or 1) + 0.5)
                        calls -= 1
                        continue
                    raise

        async def process_seed_batch(seed_batch: list[tuple[str, str]]) -> bool:
            nonlocal skipped, dirty_matches, bfs_discovered
            for index, (seed_tier, puuid) in enumerate(seed_batch):
                puuid_hash = hashlib.sha256(puuid.encode()).hexdigest()
                if bfs_enabled and puuid_hash in queried_puuids:
                    continue
                try:
                    match_ids = await fetch_riot(
                        'asia',
                        f'/lol/match/v5/matches/by-puuid/{quote(puuid, safe="")}/ids',
                        {
                            'queue': RANKED_SOLO_QUEUE_ID,
                            'type': 'ranked',
                            'start': 0,
                            'count': args.per_seed,
                            'startTime': int(window_start.timestamp()),
                            'endTime': int(window_end.timestamp()),
                        },
                    )
                except RiotError as error:
                    if error.status == 404:
                        queried_puuids.add(puuid_hash)
                        collector_logger.warning(
                            'Skipping 404 seed match-ids lookup',
                            extra={'structured_data': {'event': 'meta_seed_404', 'seed_tier': seed_tier}},
                        )
                        continue
                    raise
                queried_puuids.add(puuid_hash)
                if not isinstance(match_ids, list):
                    raise RiotError(502, '경기 목록 응답 형식을 확인해주세요.')
                for match_id in match_ids:
                    if not isinstance(match_id, str) or not re.fullmatch(r'KR_[0-9]+', match_id):
                        continue
                    digest = hashlib.sha256(match_id.encode()).hexdigest()
                    if digest in attempted:
                        continue
                    if len(state['games']) >= args.matches:
                        return True
                    try:
                        raw_match = await fetch_riot('asia', '/lol/match/v5/matches/' + match_id)
                    except RiotError as error:
                        if error.status == 404:
                            attempted.add(digest)
                            skipped += 1
                            dirty_matches += 1
                            collector_logger.warning(
                                'Skipping 404 match detail lookup',
                                extra={'structured_data': {'event': 'meta_match_404', 'seed_tier': seed_tier}},
                            )
                            flush_checkpoint(force=False)
                            continue
                        raise
                    cleaned_game = clean_game(raw_match, patch, cat)
                    attempted.add(digest)
                    dirty_matches += 1
                    if cleaned_game:
                        cleaned_game['seed_tier'] = seed_tier
                        state['games'][digest] = cleaned_game
                        state['tier_counts'][seed_tier] = state['tier_counts'].get(seed_tier, 0) + 1
                        if bfs_enabled:
                            bfs_discovered += _enqueue_match_participants(
                                raw_match, seed_tier, frontier_by_tier, queried_puuids
                            )
                    else:
                        skipped += 1
                    flush_checkpoint(force=False)

                collector_logger.info(
                    'Seed collection progress',
                    extra={
                        'structured_data': {
                            'event': 'meta_seed_progress',
                            'seed_index': index + 1,
                            'seed_total': len(seed_batch),
                            'seed_tier': seed_tier,
                            'unique_games': len(state['games']),
                            'frontier_size': sum(len(v) for v in frontier_by_tier.values()),
                            'riot_api_calls': calls,
                        }
                    },
                )
            return False

        try:
            # 1. Start from warm BFS frontier if available; top up missing tiers from League-V4.
            initial_batch: list[tuple[str, str]] = []
            if bfs_enabled:
                initial_batch = _pop_frontier_batch(frontier_by_tier, selected_tiers, args.seeds, queried_puuids)

            tiers_needing_league = (
                [
                    tier
                    for tier in selected_tiers
                    if sum(1 for t, _ in initial_batch if t == tier) < max(1, args.seeds // max(len(selected_tiers), 1))
                ]
                if bfs_enabled
                else selected_tiers
            )

            if tiers_needing_league:
                tier_seed_maps: dict[str, dict[str, int]] = {tier: {} for tier in tiers_needing_league}
                for tier in tiers_needing_league:
                    endpoint = build_league_endpoint(tier, active_division)
                    max_pages = 1 if tier in APEX_TIERS else args.pages
                    for page_idx in range(max_pages):
                        page = 1 if tier in APEX_TIERS else (start_page + page_idx)
                        params = None if tier in APEX_TIERS else {'page': page}
                        seeds_payload = await fetch_riot('kr', endpoint, params)
                        seeds = seeds_payload.get('entries') if isinstance(seeds_payload, dict) else seeds_payload
                        if not isinstance(seeds, list):
                            raise RiotError(502, f'{tier} 랭크 출발 표본 응답 형식을 확인해주세요.')
                        for row in seeds:
                            if (
                                isinstance(row, dict)
                                and isinstance(row.get('puuid'), str)
                                and row['puuid']
                                and type(row.get('wins')) is int
                                and type(row.get('losses')) is int
                            ):
                                puuid = row['puuid']
                                if bfs_enabled and hashlib.sha256(puuid.encode()).hexdigest() in queried_puuids:
                                    continue
                                tier_seed_maps[tier][puuid] = row['wins'] + row['losses']

                needed = max(len(tiers_needing_league), args.seeds - len(initial_batch)) if bfs_enabled else args.seeds
                league_seeds = allocate_stratified_seeds(tier_seed_maps, needed, tiers_needing_league)
                assert isinstance(league_seeds, list)
                initial_batch.extend(league_seeds)

            if not initial_batch:
                raise RiotError(502, '티어별 랭크 표본에서 PUUID를 확인하지 못했습니다.')

            stop_collection = await process_seed_batch(initial_batch)

            # 2. BFS Snowball loop: keep expanding newly discovered active current-patch players
            #    round-robin across IRON/BRONZE/SILVER/GOLD until max_calls or max_matches is hit.
            while bfs_enabled and not stop_collection and calls < args.max_calls and len(state['games']) < args.matches:
                next_batch = _pop_frontier_batch(frontier_by_tier, selected_tiers, args.seeds, queried_puuids)
                if not next_batch:
                    break
                stop_collection = await process_seed_batch(next_batch)

        except _BudgetReached:
            budget_reached = True
        except RiotError as error:
            stopped = {'status': error.status, 'retry_after': error.retry_after, 'reason': error.message}
            if error.status == 429:
                state['not_before'] = time.time() + (error.retry_after or 120)
            collector_logger.warning(
                'Meta collection stopped due to Riot API error',
                extra={
                    'structured_data': {
                        'event': 'meta_collection_stopped',
                        'status_code': error.status,
                        'retry_after': error.retry_after,
                        'reason': error.message,
                        'riot_api_calls': calls,
                    }
                },
            )
        finally:
            if state['games'] or attempted or state.get('not_before'):
                flush_checkpoint(force=True)

    previous_report = latest_previous_patch_report(patch, history_path)
    report = aggregate(
        list(state['games'].values()),
        scope,
        {
            'calls_this_run': calls,
            'new_games_this_run': max(0, len(state['games']) - initial_game_count),
            'attempted_unique': len(attempted),
            'excluded_this_run': skipped,
            'max_calls': args.max_calls,
            'max_matches': args.matches,
            'budget_reached': budget_reached,
            'bfs_enabled': bfs_enabled,
            'bfs_discovered_this_run': bfs_discovered,
            'frontier_remaining': sum(len(v) for v in frontier_by_tier.values()),
            'adaptive_rate': adaptive_rate,
            'window_end': window_end.isoformat(),
            'tier_counts': state.get('tier_counts', {}),
            'stopped': stopped,
        },
        previous_report=previous_report,
    )
    if report['games']:
        atomic_json(current_meta_path, report)
        snapshot_id = review_store.persist_meta_snapshot(report)
        report['snapshot_id'] = snapshot_id
    atomic_json(
        ROOT / '.local/last-collection-status.json',
        {
            'patch': patch,
            'games': report['games'],
            'participants': report['participants'],
            'calls_this_run': calls,
            'excluded_this_run': skipped,
            'budget_reached': budget_reached,
            'stopped': stopped,
        },
    )

    collector_logger.info(
        'Meta collection completed',
        extra={
            'structured_data': {
                'event': 'meta_collection_completed',
                'games': report['games'],
                'new_games_this_run': report['collection']['new_games_this_run'],
                'participants': report['participants'],
                'tier_counts': state.get('tier_counts', {}),
                'frontier_remaining': report['collection']['frontier_remaining'],
                'budget_reached': budget_reached,
                'riot_api_calls': calls,
            }
        },
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seeds', type=int, default=24, choices=range(1, 161))
    parser.add_argument('--per-seed', type=int, default=15, choices=range(1, 21))
    parser.add_argument('--matches', type=int, default=15000, choices=range(1, 25001))
    parser.add_argument('--max-calls', type=int, default=480, choices=range(1, 5001))
    parser.add_argument('--days', type=int, default=14, choices=range(1, 22))
    parser.add_argument('--delay', type=float, default=1.35)
    parser.add_argument('--pages', type=int, default=2, choices=range(1, 6))
    parser.add_argument('--tiers', nargs='+', choices=TIERS, default=list(LOW_ELO_TIERS))
    parser.add_argument('--divisions', nargs='+', choices=DIVISIONS, default=None)
    parser.add_argument('--rotate-divisions', action='store_true')
    parser.add_argument('--bfs-expansion', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--adaptive-rate', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--fresh', action='store_true')
    parser.add_argument('--end', type=datetime.fromisoformat, help='조회 종료 시각(ISO 8601, 시간대 포함)')
    args = parser.parse_args()
    if args.end and args.end.tzinfo is None:
        parser.error('--end에는 시간대를 포함해야 합니다. 예: 2026-11-18T06:00:00+00:00')
    if not args.adaptive_rate and args.delay < MIN_REQUEST_DELAY_SECONDS:
        parser.error(f'고정 지연 모드에서는 요청 간격이 최소 {MIN_REQUEST_DELAY_SECONDS}초 이상이어야 합니다.')
    asyncio.run(collect(args))


if __name__ == '__main__':
    main()
