"""Unit tests for timeline turning points, death context, and objective vision prep."""

from __future__ import annotations

from service.timeline import timeline_summary


def _frame(minute: int, own_gold: int, enemy_gold: int, own_cs: int, enemy_cs: int, events: list | None = None) -> dict:
    return {
        'timestamp': minute * 60000,
        'participantFrames': {
            '1': {'totalGold': own_gold, 'minionsKilled': own_cs, 'jungleMinionsKilled': 0},
            '6': {'totalGold': enemy_gold, 'minionsKilled': enemy_cs, 'jungleMinionsKilled': 0},
        },
        'events': events or [],
    }


def test_timeline_extracts_death_context_turning_point_and_objectives_without_coordinates() -> None:
    raw = {
        'info': {
            'frames': [
                _frame(0, 500, 500, 0, 0),
                _frame(
                    7,
                    2400,
                    2400,
                    50,
                    50,
                    events=[
                        {
                            'type': 'WARD_PLACED',
                            'timestamp': 7 * 60000 + 20000,
                            'creatorId': 1,
                            'wardType': 'YELLOW_TRINKET',
                        },
                    ],
                ),
                _frame(
                    8,
                    2700,
                    2900,
                    56,
                    60,
                    events=[
                        {
                            'type': 'ELITE_MONSTER_KILL',
                            'timestamp': 8 * 60000 + 5000,
                            'monsterType': 'DRAGON',
                            'killerTeamId': 100,
                        },
                    ],
                ),
                _frame(
                    11,
                    3800,
                    3900,
                    82,
                    84,
                    events=[
                        {
                            'type': 'CHAMPION_KILL',
                            'timestamp': 11 * 60000 + 30000,
                            'killerId': 6,
                            'victimId': 1,
                            'assistingParticipantIds': [7],
                            'position': {'x': 1234, 'y': 5678},
                        },
                    ],
                ),
                _frame(12, 3900, 4700, 84, 96),
            ]
        }
    }

    summary = timeline_summary(raw, participant_id=1, opponent_id=6, team_id=100)
    assert summary['available'] is True
    assert summary['deaths'] == [11.5]
    assert summary['early_death_context'] == {
        'minute': 11.5,
        'attackers': 2,
        'ward_placed_before_90s': 0,
    }
    assert summary['turning_point'] == {
        'from_minute': 11.0,
        'to_minute': 12.0,
        'gold_swing': -700,
        'gold_difference_after': -800,
        'deaths_in_window': 1,
    }
    assert summary['objectives'] == [
        {
            'minute': 8.08,
            'monster': '드래곤',
            'ally_secured': True,
            'ward_placed_before_60s': 1,
        }
    ]
    assert 'position' not in str(summary)


def test_turning_point_skips_windows_longer_than_one_minute() -> None:
    raw = {'info': {'frames': [_frame(10, 4000, 4000, 80, 80), _frame(12, 4200, 5200, 90, 100)]}}
    assert timeline_summary(raw, participant_id=1, opponent_id=6, team_id=100)['turning_point'] is None


def test_timeline_handles_invalid_payload_safely() -> None:
    empty = timeline_summary(None, 1, 6, 100)
    assert empty['available'] is False
    assert empty['early_death_context'] is None
    assert empty['turning_point'] is None
    assert empty['objectives'] == []
