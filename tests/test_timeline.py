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


def _bank_frame(minute: int, current_gold: int, events: list | None = None) -> dict:
    frame = _frame(minute, 500 + minute * 400, 500 + minute * 400, minute * 7, minute * 7, events)
    frame['participantFrames']['1']['currentGold'] = current_gold
    return frame


def test_shopping_finds_first_back_and_longest_unspent_gold() -> None:
    death = {'type': 'CHAMPION_KILL', 'timestamp': 6 * 60000 + 10000, 'victimId': 1, 'killerId': 6}
    buy = {'type': 'ITEM_PURCHASED', 'timestamp': 6 * 60000 + 40000, 'participantId': 1, 'itemId': 1036}
    start_item = {'type': 'ITEM_PURCHASED', 'timestamp': 20000, 'participantId': 1, 'itemId': 1055}
    other_buy = {'type': 'ITEM_PURCHASED', 'timestamp': 3 * 60000, 'participantId': 6, 'itemId': 1055}
    gold_by_minute = [500, 300, 600, 900, 1200, 1400, 1700, 200, 900, 1600, 1900, 2300, 2500, 400]
    frames = [_bank_frame(0, 500, [start_item])]
    for minute, gold in enumerate(gold_by_minute[1:], start=1):
        events = {3: [other_buy], 6: [death, buy]}.get(minute, [])
        frames.append(_bank_frame(minute, gold, events))
    shopping = timeline_summary({'info': {'frames': frames}}, 1, 6, 100)['shopping']
    assert shopping['first_back'] == {'minute': 6.67, 'gold_before': 1700, 'after_death': True}
    assert shopping['longest_unspent'] == {'from_minute': 9.0, 'to_minute': 12.0, 'peak_gold': 2500}


def test_shopping_ignores_short_or_gapped_gold_holds() -> None:
    frames = [
        _bank_frame(0, 500),
        _bank_frame(1, 1600),
        _bank_frame(2, 1700),
        _bank_frame(5, 1800),
        _bank_frame(6, 1900),
    ]
    assert timeline_summary({'info': {'frames': frames}}, 1, 6, 100)['shopping'] is None


def test_shop_visits_group_purchases_and_respect_undo() -> None:
    def buy(seconds: int, item: int) -> dict:
        return {'type': 'ITEM_PURCHASED', 'timestamp': seconds * 1000, 'participantId': 1, 'itemId': item}

    undo = {'type': 'ITEM_UNDO', 'timestamp': 431000, 'participantId': 1, 'beforeId': 1037, 'afterId': 0}
    frames = [
        _bank_frame(0, 500, [buy(5, 1055), buy(8, 2003)]),
        _bank_frame(7, 300, [buy(420, 1036), buy(425, 1037), undo, buy(440, 3006)]),
    ]
    frames[1]['participantFrames']['1']['level'] = 8
    frames[1]['participantFrames']['6']['level'] = 7
    summary = timeline_summary({'info': {'frames': frames}}, 1, 6, 100)
    assert summary['shopping']['visits'] == [
        {'minute': 0.08, 'items': [1055, 2003]},
        {'minute': 7.0, 'items': [1036, 3006]},
    ]
    assert summary['shopping']['first_back']['minute'] == 7.0
    assert summary['points'][-1]['level_difference'] == 1
