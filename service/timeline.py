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
        }

    points: list[dict[str, Any]] = []
    deaths: list[float] = []
    death_events: list[tuple[float, int]] = []
    ward_timestamps: list[float] = []
    raw_objectives: list[tuple[float, str, bool]] = []

    for frame in frames:
        if not isinstance(frame, dict):
            continue
        timestamp = _finite_non_negative(frame.get('timestamp'))
        pf = frame.get('participantFrames', {})
        if timestamp is None or not isinstance(pf, dict):
            continue
        own = pf.get(str(participant_id), {})
        other = pf.get(str(opponent_id), {})
        if isinstance(own, dict) and isinstance(other, dict):
            gold = _finite_non_negative(own.get('totalGold'))
            enemy_gold = _finite_non_negative(other.get('totalGold'))
            own_minions = _finite_non_negative(own.get('minionsKilled'))
            own_jungle = _finite_non_negative(own.get('jungleMinionsKilled'))
            enemy_minions = _finite_non_negative(other.get('minionsKilled'))
            enemy_jungle = _finite_non_negative(other.get('jungleMinionsKilled'))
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

    return {
        'available': bool(points),
        'points': points,
        'deaths': deaths[:MAX_DEATH_RECORDS],
        'early_death_context': early_death_context,
        'turning_point': _find_largest_gold_drop(points, deaths),
        'objectives': objectives,
        'caveat': '같은 포지션 상대와 비교한 실제 프레임 수치입니다. 라인 교대·로밍·정글 개입과 교환 이득은 이 차이만으로 판단할 수 없습니다.',
    }
