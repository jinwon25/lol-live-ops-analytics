"""Unit tests for the v2 outcome-neutral probabilistic segmentation module."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from pipeline.backfill import latest_published_run, run_backfill_pipeline
from src.segment_v2 import ARCHETYPE_SPECS, build_coaching_feedback, run_segment_v2

ROLES = ('TOP', 'JUNGLE', 'MIDDLE', 'BOTTOM', 'SUPPORT')
CHAMPS = [
    (1, 'Ahri', '아리'),
    (2, 'LeeSin', '리 신'),
    (3, 'Fiddlesticks', '피들스틱'),
    (4, 'MissFortune', '미스 포츈'),
    (5, 'Thresh', '쓰레쉬'),
]


def _make_catalogue(path: Path) -> Path:
    catalogue = {
        'version': '16.19.1',
        'champions': [{'id': cid, 'name': ko} for _, cid, ko in CHAMPS],
    }
    path.write_text(json.dumps(catalogue, ensure_ascii=False), encoding='utf-8')
    return path


def _make_synthetic_backfill(tmp_path: Path) -> tuple[Path, Path]:
    rows = []
    # Four distinct team-relative archetypes spread across 40 players (>= 6 games each) and two seasons.
    profiles = [
        (1.45, 1.55, 1.15, 0.90, 9, 6, 4),  # Carry engine
        (0.95, 1.00, 1.55, 0.60, 4, 7, 7),  # Frontline brawler
        (1.05, 1.10, 0.70, 1.75, 4, 8, 3),  # Vision control
        (0.65, 0.55, 0.70, 0.90, 1, 2, 4),  # Low-econ support
    ]
    for region in ('EUN', 'KR'):
        for game_idx in range(1, 33):
            patch = '15.24.1' if game_idx <= 16 else '16.10.1'
            # Simulate Season 16 vision score jump (+30%) to verify drift invariance.
            season_vision_scale = 1.0 if game_idx <= 16 else 1.3
            for pid in range(1, 11):
                team_idx = 0 if pid <= 5 else 1
                win = team_idx == (game_idx % 2)
                role = ROLES[(pid - 1) % 5]
                champ_id, champ_name, _ = CHAMPS[(pid - 1) % 5]
                player_slot = (game_idx + pid) % 20
                archetype_idx = player_slot % 4
                g_m, d_m, dt_m, v_m, kills, assists, deaths = profiles[archetype_idx]
                win_scale = 1.15 if win else 0.90
                rows.append(
                    {
                        'region': region,
                        'game_id': (1000 if region == 'EUN' else 2000) + game_idx,
                        'start_utc': f'2025-12-{(game_idx % 28) + 1:02d}T12:00:00Z',
                        'duration': 1680 + (game_idx % 4) * 120,
                        'queue': 'RANKED_SOLO_5x5',
                        'platform_id': 'EUN1' if region == 'EUN' else 'KR',
                        'game_version': patch,
                        'participant_id': pid,
                        'champion_id': champ_id,
                        'champion_name': champ_name,
                        'position': role,
                        'win': win,
                        'kills': kills,
                        'deaths': deaths,
                        'assists': assists,
                        'gold_earned': int(10000 * g_m * win_scale),
                        'damage_to_champ': int(17000 * d_m * win_scale),
                        'damage_taken': int(18000 * dt_m),
                        'vision_score': int(24 * v_m * season_vision_scale),
                        'solo_tier': '',
                        'team_baronKills': 1 if win else 0,
                        'team_dragonKills': 3 if win else 1,
                        'team_towerKills': 8 if win else 2,
                        'team_champKills': 22,
                        'team_riftHeraldKills': 1 if win else 0,
                        'team_inhibitorKills': 1 if win else 0,
                        'puuid_hash': f'{region.lower()}_u{player_slot:02d}',
                        'sample_bucket': 50,
                        'sample_hop': 1,
                    }
                )
    export_path = tmp_path / 'synth_v2.pkl.gz'
    pd.DataFrame(rows).to_pickle(export_path, compression='gzip')
    catalogue_path = _make_catalogue(tmp_path / 'catalogue.json')
    return export_path, catalogue_path


def test_run_segment_v2_exports_two_tier_profiles_without_pii(tmp_path: Path) -> None:
    export_path, catalogue_path = _make_synthetic_backfill(tmp_path)
    work_dir = tmp_path / 'work'
    out_dir = tmp_path / 'out'
    run_backfill_pipeline(export_path, catalogue_path, work_dir, '2026-12-04')
    run_dir = latest_published_run(work_dir)

    summary = run_segment_v2(run_dir, out_dir, min_player_games=5)
    assert summary['valid_rows'] == 640
    assert summary['tier2_players'] > 0
    assert len(summary['exported_files']) == 6

    for filename in summary['exported_files']:
        csv_path = out_dir / filename
        assert csv_path.is_file()
        frame = pd.read_csv(csv_path)
        assert not frame.empty
        assert 'puuid_hash' not in frame.columns
        assert 'game_id' not in frame.columns

    match_profiles = pd.read_csv(out_dir / 'backfill_seg_v2_match_profiles.csv')
    assert set(match_profiles['style']) == set(ARCHETYPE_SPECS.keys())
    player_profiles = pd.read_csv(out_dir / 'backfill_seg_v2_player_profiles.csv')
    assert set(player_profiles['style']) == set(ARCHETYPE_SPECS.keys())


def test_build_coaching_feedback_distinguishes_hybrid_and_triggers() -> None:
    hybrid_card = build_coaching_feedback(
        {'앞선 교전형': 0.52, '시야 운영형': 0.31, '팀 캐리형': 0.12, '팀 보조형': 0.05},
        death_share=0.28,
        z_vision_share=-1.1,
    )
    assert hybrid_card['is_hybrid'] is True
    assert '혼합' in hybrid_card['headline']
    assert len(hybrid_card['improvements']) == 2
    assert '데스' in hybrid_card['improvements'][0]

    confident_card = build_coaching_feedback(
        {'팀 캐리형': 0.78, '앞선 교전형': 0.12, '시야 운영형': 0.06, '팀 보조형': 0.04},
        z_gold_share=0.9,
        dmg_gold_gap=-0.035,
    )
    assert confident_card['is_hybrid'] is False
    assert confident_card['headline'] == '팀 캐리형 (78%)'
    assert any('딜 비중' in item for item in confident_card['improvements'])
