"""Extract player gold/CS frames, death context, gold turning point, and objective vision prep.

Never exposes raw coordinates or other players' identifiers.
"""

from __future__ import annotations

import math
from typing import Any

MS_PER_MINUTE = 60000.0
EARLY_DEATH_WINDOW_MINUTES = 15.0
DEATH_WARD_LOOKBACK_MS = 90000
OBJECTIVE_WARD_LOOKBACK_MS = 60000
TURNING_POINT_MIN_DROP_GOLD = -400
# 빠진 프레임 때문에 2분 이상 구간을 '1분'으로 표시하지 않도록 인접 프레임만 비교한다.
TURNING_POINT_WINDOW_MINUTES = (0.95, 1.05)
MAX_DEATH_RECORDS = 200
# 시작 아이템 구매(0~90초)는 귀환으로 세지 않는다.
START_ITEM_WINDOW_MS = 90000
BACK_AFTER_DEATH_MS = 60000
# 부품 하나를 살 수 있는 골드를 2분 넘게 들고 있으면 귀환·구매 시점을 다시 볼 장면으로 본다.
UNSPENT_GOLD_THRESHOLD = 1500
UNSPENT_MIN_SPAN_MINUTES = 2.0
# 같은 상점 방문으로 묶을 연속 구매 간격과 표시할 최대 방문 수.
SHOP_VISIT_GAP_MS = 45000
MAX_SHOP_VISITS = 30
MAX_OBJECTIVE_RECORDS = 12

MONSTER_LABELS: dict[str, str] = {
    'DRAGON': '드래곤',
    'RIFT_HERALD': '전령',
    'BARON_NASHOR': '바론',
    'HORDE': '공허 유충',
    'ATAKHAN': '아타칸',
}


def _finite_non_negative(value: Any) -> float | None:
    if type(value) in (int, float) and math.isfinite(value) and value >= 0:
        return float(value)
    return None


def _count_wards_in_window(ward_timestamps: list[float], event_ms: float, lookback_ms: int) -> int:
    lower = event_ms - lookback_ms
    return sum(1 for stamp in ward_timestamps if lower <= stamp <= event_ms)


def _find_largest_gold_drop(points: list[dict[str, Any]], deaths: list[float]) -> dict[str, Any] | None:
    worst: dict[str, Any] | None = None
    previous: dict[str, Any] | None = None
    for point in points:
        diff = point.get('gold_difference')
        if diff is None:
            continue
        low, high = TURNING_POINT_WINDOW_MINUTES
        if previous is not None and low <= point['minute'] - previous['minute'] <= high:
            swing = int(round(diff - previous['gold_difference']))
            if swing <= TURNING_POINT_MIN_DROP_GOLD and (worst is None or swing < worst['gold_swing']):
                worst = {
                    'from_minute': previous['minute'],
                    'to_minute': point['minute'],
                    'gold_swing': swing,
                    'gold_difference_after': int(round(diff)),
                }
        previous = point
    if worst is not None:
        worst['deaths_in_window'] = sum(worst['from_minute'] < minute <= worst['to_minute'] for minute in deaths)
    return worst


def _shop_visits(purchases: list[tuple[float, int]]) -> list[dict[str, Any]]:
    """Group purchases made within a short gap into one shop visit, like a per-back build order."""
    visits: list[dict[str, Any]] = []
    last_stamp = -math.inf
    for stamp, item_id in sorted(purchases):
        if stamp - last_stamp > SHOP_VISIT_GAP_MS:
            visits.append({'minute': round(stamp / MS_PER_MINUTE, 2), 'items': []})
        visits[-1]['items'].append(item_id)
        last_stamp = stamp
    return visits[:MAX_SHOP_VISITS]


def _shopping_summary(
    bank: list[tuple[float, float]], purchases: list[tuple[float, int]], death_stamps: list[float]
) -> dict[str, Any] | None:
    """Shop visits, first back after start items and the longest stretch of unspent gold, from observed data only."""
    first_back = None
    backs = [stamp for stamp, _ in purchases if stamp > START_ITEM_WINDOW_MS]
    if backs:
        stamp = min(backs)
        before = [gold for minute, gold in bank if minute * MS_PER_MINUTE <= stamp]
        first_back = {
            'minute': round(stamp / MS_PER_MINUTE, 2),
            'gold_before': int(before[-1]) if before else None,
            'after_death': any(stamp - BACK_AFTER_DEATH_MS <= death <= stamp for death in death_stamps),
        }
    longest = None
    run: list[tuple[float, float]] = []
    low, high = TURNING_POINT_WINDOW_MINUTES
    for minute, gold in [*bank, (math.inf, 0.0)]:
        adjacent = bool(run) and low <= minute - run[-1][0] <= high
        if gold >= UNSPENT_GOLD_THRESHOLD and (adjacent or not run):
            run.append((minute, gold))
            continue
        if run and run[-1][0] - run[0][0] >= UNSPENT_MIN_SPAN_MINUTES:
            span = run[-1][0] - run[0][0]
            if longest is None or span > longest['to_minute'] - longest['from_minute']:
                longest = {
                    'from_minute': run[0][0],
                    'to_minute': run[-1][0],
                    'peak_gold': int(max(gold_value for _, gold_value in run)),
                }
        run = [(minute, gold)] if gold >= UNSPENT_GOLD_THRESHOLD else []
    visits = _shop_visits(purchases)
    if first_back is None and longest is None and not visits:
        return None
    return {'first_back': first_back, 'longest_unspent': longest, 'visits': visits}


def _classify_rift_zone(x: float, y: float, team_id: int) -> str:
    """Bucket Summoner's Rift coordinates into 7 semantic zones without storing raw coordinates."""
    if (x < 3200 and y < 3200) or (x > 11600 and y > 11600):
        return '본진·기지'
    if x < 2600 or y > 12200:
        return '탑 라인'
    if y < 2600 or x > 12200:
        return '바텀 라인'
    if abs(x - y) < 1600:
        return '미드 라인'
    if abs((x + y) - 14800) < 1650:
        return '용·바론 강가'
    is_blue_half = (x + y) < 14800
    is_ally_jungle = (team_id == 100 and is_blue_half) or (team_id == 200 and not is_blue_half)
    return '아군 정글' if is_ally_jungle else '상대 정글'


def timeline_summary(raw: Any, participant_id: int, opponent_id: int, team_id: int) -> dict[str, Any]:
    """Summarize Match-V5 timeline frames into actionable Iron-Gold review evidence."""
    info = raw.get('info', {}) if isinstance(raw, dict) else {}
    frames = info.get('frames', []) if isinstance(info, dict) else []
    if not isinstance(frames, list):
        return {
            'available': False,
            'points': [],
            'deaths': [],
            'early_death_context': None,
            'turning_point': None,
            'objectives': [],
            'shopping': None,
            'death_zones': [],
            'solo_deaths': 0,
        }

    points: list[dict[str, Any]] = []
    deaths: list[float] = []
    death_events: list[tuple[float, int]] = []
    death_zone_events: list[tuple[float, str]] = []
    ward_timestamps: list[float] = []
    raw_objectives: list[tuple[float, str, bool]] = []
    bank: list[tuple[float, float]] = []
    purchases: list[tuple[float, int]] = []

    for frame in frames:
        if not isinstance(frame, dict):
            continue
        timestamp = _finite_non_negative(frame.get('timestamp'))
        pf = frame.get('participantFrames', {})
        if timestamp is None or not isinstance(pf, dict):
            continue
        own = pf.get(str(participant_id), {})
        other = pf.get(str(opponent_id), {})
        current_gold = _finite_non_negative(own.get('currentGold')) if isinstance(own, dict) else None
        if current_gold is not None:
            bank.append((round(timestamp / MS_PER_MINUTE, 2), current_gold))
        if isinstance(own, dict) and isinstance(other, dict):
            gold = _finite_non_negative(own.get('totalGold'))
            enemy_gold = _finite_non_negative(other.get('totalGold'))
            own_minions = _finite_non_negative(own.get('minionsKilled'))
            own_jungle = _finite_non_negative(own.get('jungleMinionsKilled'))
            enemy_minions = _finite_non_negative(other.get('minionsKilled'))
            enemy_jungle = _finite_non_negative(other.get('jungleMinionsKilled'))
            own_level = _finite_non_negative(own.get('level'))
            enemy_level = _finite_non_negative(other.get('level'))
            own_cs = own_minions + own_jungle if own_minions is not None and own_jungle is not None else None
            enemy_cs = enemy_minions + enemy_jungle if enemy_minions is not None and enemy_jungle is not None else None
            # Keep actual observed frame timestamps rather than interpolating fixed minutes.
            points.append(
                {
                    'minute': round(timestamp / MS_PER_MINUTE, 2),
                    'gold': gold,
                    'opponent_gold': enemy_gold,
                    'gold_difference': gold - enemy_gold if gold is not None and enemy_gold is not None else None,
                    'cs': own_cs,
                    'opponent_cs': enemy_cs,
                    'cs_difference': own_cs - enemy_cs if own_cs is not None and enemy_cs is not None else None,
                    'level_difference': own_level - enemy_level
                    if own_level is not None and enemy_level is not None
                    else None,
                }
            )

        events = frame.get('events', [])
        if not isinstance(events, list):
            continue
        for event in events:
            if not isinstance(event, dict):
                continue
            event_type = event.get('type')
            stamp = _finite_non_negative(event.get('timestamp'))
            if stamp is None:
                continue
            if event_type == 'WARD_PLACED' and event.get('creatorId') == participant_id:
                if event.get('wardType') != 'UNDEFINED':
                    ward_timestamps.append(stamp)
            elif event_type == 'CHAMPION_KILL' and event.get('victimId') == participant_id:
                minute = round(stamp / MS_PER_MINUTE, 2)
                deaths.append(minute)
                assists = event.get('assistingParticipantIds')
                assist_count = len(assists) if isinstance(assists, list) else 0
                killer_id = event.get('killerId')
                attackers = (1 if isinstance(killer_id, int) and killer_id > 0 else 0) + assist_count
                death_events.append((stamp, attackers))
                pos = event.get('position')
                if isinstance(pos, dict):
                    px = _finite_non_negative(pos.get('x'))
                    py = _finite_non_negative(pos.get('y'))
                    if px is not None and py is not None:
                        death_zone_events.append((stamp, _classify_rift_zone(px, py, team_id)))
            elif event_type == 'ITEM_PURCHASED' and event.get('participantId') == participant_id:
                if type(event.get('itemId')) is int and event['itemId'] > 0:
                    purchases.append((stamp, event['itemId']))
            elif event_type == 'ITEM_UNDO' and event.get('participantId') == participant_id:
                # 구매 취소는 가장 최근의 같은 아이템 구매를 지운다.
                undone = event.get('beforeId')
                for index in range(len(purchases) - 1, -1, -1):
                    if purchases[index][1] == undone:
                        del purchases[index]
                        break
            elif event_type == 'ELITE_MONSTER_KILL':
                monster_key = str(event.get('monsterType', ''))
                if monster_key in MONSTER_LABELS:
                    ally_secured = event.get('killerTeamId') == team_id
                    raw_objectives.append((stamp, MONSTER_LABELS[monster_key], ally_secured))

    early_deaths = [
        (stamp, attackers) for stamp, attackers in death_events if stamp / MS_PER_MINUTE < EARLY_DEATH_WINDOW_MINUTES
    ]
    early_death_context: dict[str, Any] | None = None
    if early_deaths:
        first_stamp, first_attackers = min(early_deaths, key=lambda pair: pair[0])
        early_death_context = {
            'minute': round(first_stamp / MS_PER_MINUTE, 2),
            'attackers': first_attackers,
            'ward_placed_before_90s': _count_wards_in_window(ward_timestamps, first_stamp, DEATH_WARD_LOOKBACK_MS),
        }

    objectives = [
        {
            'minute': round(stamp / MS_PER_MINUTE, 2),
            'monster': label,
            'ally_secured': ally_secured,
            'ward_placed_before_60s': _count_wards_in_window(ward_timestamps, stamp, OBJECTIVE_WARD_LOOKBACK_MS),
        }
        for stamp, label, ally_secured in sorted(raw_objectives, key=lambda item: item[0])[:MAX_OBJECTIVE_RECORDS]
    ]

    zone_counts: dict[str, int] = {}
    zone_no_ward: dict[str, int] = {}
    for d_stamp, zone in death_zone_events:
        zone_counts[zone] = zone_counts.get(zone, 0) + 1
        if _count_wards_in_window(ward_timestamps, d_stamp, DEATH_WARD_LOOKBACK_MS) == 0:
            zone_no_ward[zone] = zone_no_ward.get(zone, 0) + 1
    total_zoned = sum(zone_counts.values())
    death_zones = [
        {
            'zone': zone,
            'deaths': count,
            'share_pct': round(count / total_zoned * 100, 1) if total_zoned else 0.0,
            'no_ward_deaths': zone_no_ward.get(zone, 0),
        }
        for zone, count in sorted(zone_counts.items(), key=lambda pair: (-pair[1], pair[0]))
    ]
    solo_deaths = sum(1 for _, attackers in death_events if attackers == 1)

    return {
        'available': bool(points),
        'points': points,
        'deaths': deaths[:MAX_DEATH_RECORDS],
        'early_death_context': early_death_context,
        'turning_point': _find_largest_gold_drop(points, deaths),
        'objectives': objectives,
        'shopping': _shopping_summary(bank, purchases, [stamp for stamp, _ in death_events]),
        'death_zones': death_zones,
        'solo_deaths': solo_deaths,
        'caveat': '같은 포지션 상대와 비교한 실제 프레임 수치입니다. 라인 교대·로밍·정글 개입과 교환 이득은 이 차이만으로 판단할 수 없습니다.',
    }
