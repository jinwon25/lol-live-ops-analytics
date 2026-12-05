"""Unit tests for the lightweight runtime style profile and coaching card builder."""

from __future__ import annotations

from pathlib import Path

from service.style_profile import DEFAULT_REFERENCE_PATH, summarize_recent_style


def _match(
    role: str,
    *,
    gold: int,
    team_gold: int = 50000,
    damage: int,
    team_damage: int = 100000,
    damage_taken: int,
    team_damage_taken: int = 100000,
    vision: int,
    team_vision: int = 120,
    kills: int,
    assists: int,
    team_kills: int = 25,
    deaths: int = 5,
    team_deaths: int = 25,
) -> dict:
    return {
        'role': role,
        'gold': gold,
        'team_gold': team_gold,
        'damage': damage,
        'team_damage': team_damage,
        'damage_taken': damage_taken,
        'team_damage_taken': team_damage_taken,
        'vision': vision,
        'team_vision': team_vision,
        'kills': kills,
        'assists': assists,
        'team_kills': team_kills,
        'deaths': deaths,
        'team_deaths': team_deaths,
    }


def test_style_profile_requires_minimum_games() -> None:
    items = [
        _match('BOT', gold=13000, damage=30000, damage_taken=16000, vision=16, kills=8, assists=7),
        _match('BOT', gold=13000, damage=30000, damage_taken=16000, vision=16, kills=8, assists=7),
    ]
    result = summarize_recent_style(items)
    assert result['available'] is False
    assert result['games_analyzed'] == 2
    assert result['minimum_games'] == 3


def test_style_profile_identifies_carry_and_frontline_with_triggers() -> None:
    carry_matches = [
        _match(
            'BOT',
            gold=16500,
            damage=42000,
            damage_taken=18000,
            vision=15,
            kills=12,
            assists=8,
            deaths=3,
        )
        for _ in range(5)
    ]
    carry_res = summarize_recent_style(carry_matches)
    assert carry_res['available'] is True
    assert carry_res['primary_style'] == '팀 캐리형'
    assert carry_res['is_hybrid'] is False
    assert sum(item['pct'] for item in carry_res['probabilities']) in range(98, 103)
    assert '티어' in carry_res['caveat']

    frontline_matches = [
        _match(
            'TOP',
            gold=10200,
            damage=22000,
            damage_taken=36000,
            vision=6,
            kills=4,
            assists=8,
            deaths=9,
            team_deaths=25,
        )
        for _ in range(5)
    ]
    front_res = summarize_recent_style(frontline_matches)
    assert front_res['available'] is True
    assert any('데스' in text for text in front_res['improvements'])
    assert any('시야' in text for text in front_res['improvements'])


def test_style_profile_applies_role_context_paradox_for_support_and_bot() -> None:
    low_econ_support = [
        _match(
            'SUPPORT',
            gold=6200,
            damage=6000,
            damage_taken=14000,
            vision=52,
            kills=0,
            assists=7,
            deaths=4,
        )
        for _ in range(5)
    ]
    sup_res = summarize_recent_style(low_econ_support)
    assert sup_res['available'] is True
    assert sup_res['primary_role'] == 'SUPPORT'
    assert sup_res['primary_style'] == '팀 보조형'
    assert sup_res['role_context'] is not None
    assert '서포터' in sup_res['role_context']

    low_econ_bot = [
        _match(
            'BOT',
            gold=8500,
            damage=12000,
            damage_taken=14000,
            vision=15,
            kills=1,
            assists=3,
            deaths=5,
        )
        for _ in range(5)
    ]
    bot_res = summarize_recent_style(low_econ_bot)
    assert bot_res['available'] is True
    assert bot_res['primary_role'] == 'BOT'
    assert bot_res['primary_style'] == '팀 보조형'
    assert bot_res['role_context'] is not None
    assert '원딜' in bot_res['role_context']


def test_style_profile_handles_missing_reference_gracefully(tmp_path: Path) -> None:
    missing = tmp_path / 'missing.json'
    result = summarize_recent_style([], reference_path=missing)
    assert result['available'] is False
    assert DEFAULT_REFERENCE_PATH.is_file()
