"""개인 식별자를 제거한 Match-V5 표본 집계(티어별·빌드·룬·매치업·패치 전후 Δ 포함)."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeGuard

ROOT = Path(__file__).resolve().parents[1]
ROLES = {'TOP': 'TOP', 'JUNGLE': 'JUNGLE', 'MIDDLE': 'MID', 'BOTTOM': 'BOT', 'UTILITY': 'SUPPORT'}
MINIMUM = 30
BUILD_MIN_GAMES = 10
MATCHUP_MIN_GAMES = 5
METRIC_MIN_GAMES = 5
MAX_HISTORY_PATCHES = 6

# Exclude trinkets, consumables, basic starter items, and support quest base items from core item rankings.
EXCLUDED_CORE_ITEMS = frozenset(
    {
        0,
        1054,
        1055,
        1056,
        1082,
        1083,
        1101,
        1102,
        1103,
        1104,
        2003,
        2031,
        2055,
        2138,
        2139,
        2140,
        3340,
        3363,
        3364,
        3865,
        3866,
        3867,
    }
)


def _is_number(value: object) -> TypeGuard[int | float]:
    """Return True for plain int/float values (bool is intentionally excluded)."""
    return type(value) in (int, float)


def _is_positive_int(value: object) -> TypeGuard[int]:
    return type(value) is int and value > 0


def _extract_perks(participant: dict[str, Any]) -> tuple[int | None, int | None, int | None]:
    perks = participant.get('perks')
    if not isinstance(perks, dict):
        return None, None, None
    styles = perks.get('styles')
    if not isinstance(styles, list) or not styles:
        return None, None, None
    primary = styles[0] if isinstance(styles[0], dict) else {}
    secondary = styles[1] if len(styles) > 1 and isinstance(styles[1], dict) else {}
    primary_style = primary.get('style') if _is_positive_int(primary.get('style')) else None
    sub_style = secondary.get('style') if _is_positive_int(secondary.get('style')) else None
    selections = primary.get('selections')
    keystone = None
    if isinstance(selections, list) and selections and isinstance(selections[0], dict):
        perk_id = selections[0].get('perk')
        if _is_positive_int(perk_id):
            keystone = perk_id
    return keystone, primary_style, sub_style


def _extract_items(participant: dict[str, Any]) -> list[int]:
    items: list[int] = []
    seen: set[int] = set()
    for slot in range(6):
        item_id = participant.get(f'item{slot}')
        if _is_positive_int(item_id) and item_id not in EXCLUDED_CORE_ITEMS and item_id not in seen:
            seen.add(item_id)
            items.append(item_id)
    return items


def _extract_spells(participant: dict[str, Any]) -> list[int] | None:
    s1 = participant.get('summoner1Id')
    s2 = participant.get('summoner2Id')
    if _is_positive_int(s1) and _is_positive_int(s2):
        return sorted([s1, s2])
    return None


def clean_game(data: Any, patch: str, catalogue: dict[str, Any]) -> dict[str, Any] | None:
    info = data.get('info', {}) if isinstance(data, dict) else {}
    if not isinstance(info, dict):
        return None
    ps = info.get('participants')
    version = '.'.join(str(info.get('gameVersion', '')).split('.')[:2])
    if info.get('queueId') != 420 or info.get('platformId') != 'KR' or version != patch:
        return None
    duration, ended = info.get('gameDuration'), info.get('gameEndTimestamp')
    if not _is_number(duration) or not 300 <= duration <= 5400 or not _is_number(ended) or not math.isfinite(ended):
        return None
    if not isinstance(ps, list) or len(ps) != 10 or not all(isinstance(p, dict) for p in ps):
        return None
    if any(p.get('gameEndedInEarlySurrender') for p in ps):
        return None
    ids = {int(c['key']): c['id'] for c in catalogue['champions']}
    raw_rows: list[dict[str, Any]] = []
    for p in ps:
        if (
            type(p.get('championId')) is not int
            or p['championId'] not in ids
            or p.get('teamPosition') not in ROLES
            or type(p.get('win')) is not bool
            or p.get('teamId') not in (100, 200)
        ):
            return None
        row: dict[str, Any] = {
            'champion_id': ids[p['championId']],
            'role': ROLES[p['teamPosition']],
            'win': p['win'],
            'team': p['teamId'],
        }
        keystone, primary_style, sub_style = _extract_perks(p)
        if keystone is not None:
            row['keystone'] = keystone
        if primary_style is not None:
            row['primary_style'] = primary_style
        if sub_style is not None:
            row['sub_style'] = sub_style
        spells = _extract_spells(p)
        if spells is not None:
            row['spells'] = spells
        core_items = _extract_items(p)
        if core_items:
            row['items'] = core_items
        if _is_number(p.get('kills')) and _is_number(p.get('deaths')) and _is_number(p.get('assists')):
            row['kills'] = int(p['kills'])
            row['deaths'] = int(p['deaths'])
            row['assists'] = int(p['assists'])
        minions = p.get('totalMinionsKilled')
        neutral = p.get('neutralMinionsKilled')
        if _is_number(minions) or _is_number(neutral):
            row['cs'] = int((minions if _is_number(minions) else 0) + (neutral if _is_number(neutral) else 0))
        if _is_number(p.get('visionScore')):
            row['vision'] = int(p['visionScore'])
        if _is_number(p.get('totalDamageDealtToChampions')):
            row['dmg'] = int(p['totalDamageDealtToChampions'])
        if _is_number(p.get('goldEarned')):
            row['gold'] = int(p['goldEarned'])
        raw_rows.append(row)
    if len({(r['team'], r['role']) for r in raw_rows}) != 10 or len({r['champion_id'] for r in raw_rows}) != 10:
        return None
    for team in (100, 200):
        if len({r['win'] for r in raw_rows if r['team'] == team}) != 1:
            return None
    if sum(r['win'] for r in raw_rows) != 5:
        return None

    role_team_champ = {(r['team'], r['role']): r['champion_id'] for r in raw_rows}
    cleaned_rows: list[dict[str, Any]] = []
    for r in raw_rows:
        enemy_team = 200 if r['team'] == 100 else 100
        cleaned = {k: v for k, v in r.items() if k != 'team'}
        cleaned['opponent_id'] = role_team_champ[(enemy_team, r['role'])]
        cleaned_rows.append(cleaned)

    teams = info.get('teams', [])
    bans: list[str] = []
    bans_known = False
    if (
        isinstance(teams, list)
        and len(teams) == 2
        and all(isinstance(t, dict) and isinstance(t.get('bans'), list) for t in teams)
    ):
        values = [b.get('championId') for t in teams for b in t['bans'] if isinstance(b, dict)]
        if len(values) == 10 and all(type(v) is int and (v in ids or v == -1) for v in values):
            bans = [ids[v] for v in values if v in ids]
            bans_known = True
    try:
        played_at = datetime.fromtimestamp(ended / 1000, UTC).isoformat()
    except (ValueError, OverflowError, OSError):
        return None
    return {
        'played_at': played_at,
        'duration': int(duration),
        'rows': cleaned_rows,
        'bans': bans,
        'bans_known': bans_known,
    }


def wilson(wins: int, n: int) -> list[float]:
    z = 1.96
    p = wins / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [round(100 * (center - spread), 1), round(100 * (center + spread), 1)]


def _top_build_entries(
    counts: Counter[Any],
    wins: Counter[Any],
    total_games: int,
    *,
    key_name: str,
    limit: int,
    transform: Any = None,
) -> list[dict[str, Any]]:
    if total_games <= 0 or not counts:
        return []
    entries: list[dict[str, Any]] = []
    for key, n in counts.most_common(limit):
        out_val = transform(key) if transform is not None else key
        entries.append(
            {
                key_name: out_val,
                'games': n,
                'pick_pct': round(n / total_games * 100, 1),
                'win_rate': round(wins[key] / n * 100, 1) if n >= BUILD_MIN_GAMES else None,
            }
        )
    return entries


def aggregate(
    games: list[dict[str, Any]],
    scope: dict[str, Any],
    collection: dict[str, Any],
    *,
    previous_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    picks: Counter[tuple[str, str]] = Counter()
    wins: Counter[tuple[str, str]] = Counter()
    roles: Counter[str] = Counter()
    bans: Counter[str] = Counter()
    tier_games: Counter[str] = Counter()

    # Zero-extra-API-call enriched accumulators
    tier_pair_games: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    tier_pair_wins: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    keystone_games: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
    keystone_wins: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
    spell_games: dict[tuple[str, str], Counter[tuple[int, int]]] = defaultdict(Counter)
    spell_wins: dict[tuple[str, str], Counter[tuple[int, int]]] = defaultdict(Counter)
    item_games: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
    item_wins: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
    matchup_games: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    matchup_wins: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    bot_duo_games: Counter[tuple[str, str]] = Counter()
    bot_duo_wins: Counter[tuple[str, str]] = Counter()
    perf_sums: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {
            'kda_n': 0.0,
            'kills': 0.0,
            'deaths': 0.0,
            'assists': 0.0,
            'cs_n': 0.0,
            'cs_per_min': 0.0,
            'vis_n': 0.0,
            'vision': 0.0,
            'dmg_n': 0.0,
            'dmg_per_min': 0.0,
            'gold_n': 0.0,
            'gold_per_min': 0.0,
        }
    )

    durations: list[int] = []
    for game in games:
        seed_tier = game.get('seed_tier')
        if isinstance(seed_tier, str) and seed_tier:
            tier_games[seed_tier] += 1
        dur = game.get('duration')
        dur_min = (float(dur) / 60.0) if _is_number(dur) and dur > 0 else None
        if _is_number(dur) and dur > 0:
            durations.append(int(dur))

        for r in game['rows']:
            key = (r['champion_id'], r['role'])
            won = int(r['win'])
            picks[key] += 1
            wins[key] += won
            roles[r['role']] += 1

            if isinstance(seed_tier, str) and seed_tier:
                tier_pair_games[key][seed_tier] += 1
                tier_pair_wins[key][seed_tier] += won
            if _is_positive_int(r.get('keystone')):
                ks = int(r['keystone'])
                keystone_games[key][ks] += 1
                keystone_wins[key][ks] += won
            spells = r.get('spells')
            if isinstance(spells, list) and len(spells) == 2 and all(_is_positive_int(s) for s in spells):
                sp_key = (int(spells[0]), int(spells[1]))
                spell_games[key][sp_key] += 1
                spell_wins[key][sp_key] += won
            row_items = r.get('items')
            if isinstance(row_items, list):
                for item_id in row_items:
                    if _is_positive_int(item_id) and item_id not in EXCLUDED_CORE_ITEMS:
                        item_games[key][item_id] += 1
                        item_wins[key][item_id] += won
            opp = r.get('opponent_id')
            if isinstance(opp, str) and opp:
                matchup_games[key][opp] += 1
                matchup_wins[key][opp] += won

            ps = perf_sums[key]
            if _is_number(r.get('kills')) and _is_number(r.get('deaths')) and _is_number(r.get('assists')):
                ps['kda_n'] += 1
                ps['kills'] += float(r['kills'])
                ps['deaths'] += float(r['deaths'])
                ps['assists'] += float(r['assists'])
            if dur_min and _is_number(r.get('cs')):
                ps['cs_n'] += 1
                ps['cs_per_min'] += float(r['cs']) / dur_min
            if _is_number(r.get('vision')):
                ps['vis_n'] += 1
                ps['vision'] += float(r['vision'])
            if dur_min and _is_number(r.get('dmg')):
                ps['dmg_n'] += 1
                ps['dmg_per_min'] += float(r['dmg']) / dur_min
            if dur_min and _is_number(r.get('gold')):
                ps['gold_n'] += 1
                ps['gold_per_min'] += float(r['gold']) / dur_min

        bans.update(set(game['bans']))
        for side_win in (True, False):
            bot_champ = next(
                (r['champion_id'] for r in game['rows'] if r['win'] is side_win and r['role'] == 'BOT'), None
            )
            sup_champ = next(
                (r['champion_id'] for r in game['rows'] if r['win'] is side_win and r['role'] == 'SUPPORT'), None
            )
            if bot_champ and sup_champ:
                duo_key = (bot_champ, sup_champ)
                bot_duo_games[duo_key] += 1
                bot_duo_wins[duo_key] += int(side_win)

    ban_games = sum(bool(g['bans_known']) for g in games)
    prev_patch = str(previous_report.get('scope', {}).get('patch', '')) if isinstance(previous_report, dict) else ''
    prev_map: dict[tuple[str, str], dict[str, Any]] = {}
    if isinstance(previous_report, dict) and prev_patch and prev_patch != scope.get('patch'):
        for prev_item in previous_report.get('items', []):
            if isinstance(prev_item, dict) and 'champion_id' in prev_item and 'role' in prev_item:
                prev_map[(prev_item['champion_id'], prev_item['role'])] = prev_item

    items: list[dict[str, Any]] = []
    for (champion, role), n in picks.items():
        eligible = n >= MINIMUM
        interval = wilson(wins[(champion, role)], n) if eligible else None
        win_rate = round(wins[(champion, role)] / n * 100, 1) if eligible else None
        pick_rate = round(n / roles[role] * 100, 2)
        ban_rate = round(bans[champion] / ban_games * 100, 2) if ban_games else None

        entry: dict[str, Any] = {
            'champion_id': champion,
            'role': role,
            'games': n,
            'wins': wins[(champion, role)],
            'win_rate': win_rate,
            'interval': interval,
            'pick_rate': pick_rate,
            'ban_rate': ban_rate,
            'signal': 'positive'
            if eligible and interval is not None and interval[0] > 50
            else 'uncertain'
            if eligible
            else 'small_sample',
        }

        key = (champion, role)
        if tier_pair_games[key]:
            entry['by_tier'] = {
                tier: {
                    'games': tg,
                    'wins': tier_pair_wins[key][tier],
                    'win_rate': round(tier_pair_wins[key][tier] / tg * 100, 1) if tg >= MINIMUM else None,
                }
                for tier, tg in sorted(tier_pair_games[key].items())
            }

        top_ks = _top_build_entries(keystone_games[key], keystone_wins[key], n, key_name='perk_id', limit=2)
        if top_ks:
            entry['top_keystones'] = top_ks
        top_sp = _top_build_entries(spell_games[key], spell_wins[key], n, key_name='spells', limit=2, transform=list)
        if top_sp:
            entry['top_spells'] = top_sp
        top_it = _top_build_entries(item_games[key], item_wins[key], n, key_name='item_id', limit=6)
        if top_it:
            entry['top_items'] = top_it

        eligible_matchups: list[dict[str, Any]] = [
            {
                'opponent_id': opp,
                'games': mg,
                'wins': matchup_wins[key][opp],
                'win_rate': round(matchup_wins[key][opp] / mg * 100, 1),
            }
            for opp, mg in matchup_games[key].items()
            if mg >= MATCHUP_MIN_GAMES
        ]
        if eligible_matchups:
            hardest = sorted(
                eligible_matchups, key=lambda m: (float(m['win_rate']), -int(m['games']), str(m['opponent_id']))
            )[:5]
            easiest = sorted(
                eligible_matchups, key=lambda m: (-float(m['win_rate']), -int(m['games']), str(m['opponent_id']))
            )[:5]
            entry['matchups'] = {'hardest': hardest, 'easiest': easiest}

        ps = perf_sums[key]
        if ps['kda_n'] >= METRIC_MIN_GAMES:
            avg_k = ps['kills'] / ps['kda_n']
            avg_d = ps['deaths'] / ps['kda_n']
            avg_a = ps['assists'] / ps['kda_n']
            entry['avg_kda'] = round((avg_k + avg_a) / max(avg_d, 1.0), 2)
        if ps['cs_n'] >= METRIC_MIN_GAMES:
            entry['avg_cs_per_min'] = round(ps['cs_per_min'] / ps['cs_n'], 2)
        if ps['vis_n'] >= METRIC_MIN_GAMES:
            entry['avg_vision'] = round(ps['vision'] / ps['vis_n'], 1)
        if ps['dmg_n'] >= METRIC_MIN_GAMES:
            entry['avg_dmg_per_min'] = round(ps['dmg_per_min'] / ps['dmg_n'], 1)
        if ps['gold_n'] >= METRIC_MIN_GAMES:
            entry['avg_gold_per_min'] = round(ps['gold_per_min'] / ps['gold_n'], 1)

        prev_item = prev_map.get(key)
        if prev_item is not None:
            prev_wr = prev_item.get('win_rate')
            prev_pr = prev_item.get('pick_rate')
            prev_br = prev_item.get('ban_rate')
            entry['patch_delta'] = {
                'prev_patch': prev_patch,
                'win_rate_pp': round(win_rate - float(prev_wr), 1)
                if win_rate is not None and prev_wr is not None
                else None,
                'pick_rate_pp': round(pick_rate - float(prev_pr), 2) if prev_pr is not None else None,
                'ban_rate_pp': round(ban_rate - float(prev_br), 2)
                if ban_rate is not None and prev_br is not None
                else None,
            }

        items.append(entry)

    total_games = len(games)
    tier_breakdown = (
        {
            tier: {'games': count, 'share_pct': round(count / total_games * 100, 1)}
            for tier, count in sorted(tier_games.items())
        }
        if total_games and tier_games
        else {}
    )
    seed_tiers = scope.get('seed_tiers') or ['SILVER']
    seed_tier_label = '/'.join(str(t) for t in seed_tiers)
    previous_patch_meta = (
        {
            'patch': prev_patch,
            'games': int(previous_report.get('games', 0)),
            'collected_at': previous_report.get('collected_at'),
        }
        if prev_map and isinstance(previous_report, dict)
        else None
    )

    bot_duos: list[dict[str, Any]] = [
        {
            'bot_id': bot_id,
            'support_id': sup_id,
            'games': dg,
            'wins': bot_duo_wins[(bot_id, sup_id)],
            'win_rate': round(bot_duo_wins[(bot_id, sup_id)] / dg * 100, 1) if dg >= BUILD_MIN_GAMES else None,
            'observed_win_rate': round(bot_duo_wins[(bot_id, sup_id)] / dg * 100, 1),
        }
        for (bot_id, sup_id), dg in bot_duo_games.items()
        if dg >= MATCHUP_MIN_GAMES
    ]
    bot_duos.sort(key=lambda d: (-int(d['games']), -float(d['observed_win_rate']), str(d['bot_id'])))

    return {
        'schema_version': 2,
        'collected_at': datetime.now(UTC).isoformat(),
        'scope': scope,
        'games': total_games,
        'participants': sum(roles.values()),
        'role_denominators': dict(roles),
        'ban_denominator': ban_games,
        'minimum_games': MINIMUM,
        'avg_game_duration_sec': round(sum(durations) / len(durations), 1) if durations else None,
        'tier_breakdown': tier_breakdown,
        'bot_duos': bot_duos[:15],
        'previous_patch': previous_patch_meta,
        'collection': collection,
        'period': {
            'first': min((g['played_at'] for g in games), default=None),
            'last': max((g['played_at'] for g in games), default=None),
        },
        'items': sorted(items, key=lambda r: (r['role'], -r['games'], r['champion_id'])),
        'sources': [
            {'title': 'Riot Match-V5', 'url': 'https://developer.riotgames.com/apis#match-v5'},
            {'title': 'Riot League-V4', 'url': 'https://developer.riotgames.com/apis#league-v4'},
        ],
        'caveats': [
            f'KR {seed_tier_label} 출발 계정 및 동일 경기 참가자 연쇄 확장(BFS)으로 수집한 표본입니다. 모든 참가자의 경기 당시 티어를 개별 검증하지 않았습니다.',
            '픽 비중은 해당 포지션의 참여 행 대비 비중, 밴 비중은 밴 정보가 확인된 경기 대비 비중입니다.',
            '승률 구간은 Wilson 95% 참고 구간이며, 30경기 미만 조합은 승률을 표시하지 않습니다. 빌드·룬은 10경기 이상, 매치업은 5경기 이상부터 승률을 표시합니다.',
            '반복 선수·경기 내 의존성과 다중 비교를 보정하지 않아 확정 인과효과나 숨은 MMR 점수가 아닙니다.',
        ],
    }


def build_history_entry(report: dict[str, Any]) -> dict[str, Any]:
    """Compress a current_meta report into a compact PII-free patch snapshot for patch-over-patch delta."""
    return {
        'patch': str(report.get('scope', {}).get('patch', '')),
        'collected_at': report.get('collected_at'),
        'games': int(report.get('games', 0)),
        'participants': int(report.get('participants', 0)),
        'period': report.get('period', {}),
        'tier_breakdown': report.get('tier_breakdown', {}),
        'scope': report.get('scope', {}),
        'items': [
            {
                'champion_id': item['champion_id'],
                'role': item['role'],
                'games': item['games'],
                'win_rate': item.get('win_rate'),
                'pick_rate': item.get('pick_rate'),
                'ban_rate': item.get('ban_rate'),
            }
            for item in report.get('items', [])
            if isinstance(item, dict) and 'champion_id' in item and 'role' in item
        ],
    }


def load_meta_history(path: Path | None = None) -> dict[str, Any]:
    target = path or (ROOT / 'service/data/meta_history.json')
    if not target.is_file():
        return {'schema_version': 1, 'patches': []}
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
        if isinstance(data, dict) and isinstance(data.get('patches'), list):
            return data
    except (OSError, ValueError):
        pass
    return {'schema_version': 1, 'patches': []}


def save_patch_to_history(
    report: dict[str, Any],
    path: Path | None = None,
    *,
    max_patches: int = MAX_HISTORY_PATCHES,
) -> dict[str, Any]:
    """Archive a completed patch report into meta_history.json (newest first, capped at max_patches)."""
    target = path or (ROOT / 'service/data/meta_history.json')
    entry = build_history_entry(report)
    patch = entry['patch']
    history = load_meta_history(target)
    if not patch or entry['games'] <= 0:
        return history
    remaining = [p for p in history['patches'] if isinstance(p, dict) and p.get('patch') != patch]
    updated = {'schema_version': 1, 'patches': [entry, *remaining][:max_patches]}
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(target)
    return updated


def latest_previous_patch_report(current_patch: str, path: Path | None = None) -> dict[str, Any] | None:
    """Return the most recent archived patch snapshot whose patch differs from current_patch."""
    history = load_meta_history(path)
    for entry in history.get('patches', []):
        if isinstance(entry, dict) and entry.get('patch') and entry.get('patch') != current_patch:
            return entry
    return None


def meta_history(path: Path | None = None) -> dict[str, Any]:
    """Return public patch history summaries without exposing personal identifiers."""
    history = load_meta_history(path)
    return {
        'schema_version': history.get('schema_version', 1),
        'patch_count': len(history.get('patches', [])),
        'patches': [
            {
                'patch': p.get('patch'),
                'collected_at': p.get('collected_at'),
                'games': p.get('games', 0),
                'participants': p.get('participants', 0),
                'period': p.get('period', {}),
                'tier_breakdown': p.get('tier_breakdown', {}),
                'eligible_items': sum(1 for item in p.get('items', []) if item.get('win_rate') is not None),
            }
            for p in history.get('patches', [])
            if isinstance(p, dict)
        ],
    }


def current_meta() -> dict[str, Any]:
    path = ROOT / 'service/data/current_meta.json'
    if not path.exists():
        return {'available': False, 'items': [], 'reason': '현재 패치 표본을 수집 중입니다.'}
    from service.evidence import catalogue

    data = json.loads(path.read_text(encoding='utf-8'))
    patch = '.'.join(catalogue()['version'].split('.')[:2])
    age = (datetime.now(UTC) - datetime.fromisoformat(data['collected_at'])).total_seconds()
    return {
        **data,
        'available': bool(data['games']),
        'stale': age > 3 * 86400 or data['scope']['patch'] != patch,
        'static_patch': patch,
    }
