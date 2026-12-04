"""Unit tests for the extended 97k backfill Phase 2/3 analytics module."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from pipeline.backfill import latest_published_run, run_backfill_pipeline
from src.analyze_backfill import run_analysis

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


def _synthetic_backfill(tmp_path: Path) -> tuple[Path, Path]:
    rows = []
    for region, base_dur, win_bias in (('EUN', 1860, 0), ('KR', 1740, 1)):
        for game_idx in range(1, 36):
            for pid in range(1, 11):
                team_idx = 0 if pid <= 5 else 1
                win = team_idx == ((game_idx + win_bias) % 2)
                role = ROLES[(pid - 1) % 5]
                champ_id, champ_name, _ = CHAMPS[(pid - 1) % 5]
                # Vary process metrics across participants so K=4 has distinct clusters.
                profile_mod = (game_idx + pid) % 4
                gpm_mult = [1.0, 1.05, 0.75, 1.35][profile_mod]
                dpm_mult = [1.0, 0.95, 0.70, 1.45][profile_mod]
                vis_mult = [1.8, 0.7, 0.75, 1.05][profile_mod]
                kills = [2, 4, 1, 8][profile_mod]
                assists = [6, 7, 2, 7][profile_mod]
                rows.append(
                    {
                        'region': region,
                        'game_id': (1000 if region == 'EUN' else 2000) + game_idx,
                        'start_utc': f'2025-12-{(game_idx % 28) + 1:02d}T12:00:00Z',
                        'duration': base_dur + (game_idx % 5) * 30,
                        'queue': 'RANKED_SOLO_5x5',
                        'platform_id': 'EUN1' if region == 'EUN' else 'KR',
                        'game_version': '15.24.1',
                        'participant_id': pid,
                        'champion_id': champ_id,
                        'champion_name': champ_name,
                        'position': role,
                        'win': win,
                        'kills': kills,
                        'deaths': 3 if not win else 2,
                        'assists': assists,
                        'gold_earned': int(10500 * gpm_mult),
                        'damage_to_champ': int(18000 * dpm_mult),
                        'damage_taken': 16000,
                        'vision_score': int(22 * vis_mult),
                        'solo_tier': '',
                        'team_baronKills': 1 if win else 0,
                        'team_dragonKills': 3 if win else 1,
                        'team_towerKills': 8 if win else 2,
                        'team_champKills': 20,
                        'team_riftHeraldKills': 1 if win else 0,
                        'team_inhibitorKills': 1 if win else 0,
                        'puuid_hash': f'{region.lower()}_u{(game_idx * 7 + pid) % 25}',
                        'sample_bucket': 50,
                        'sample_hop': 1,
                    }
                )
    export_path = tmp_path / 'synth.pkl.gz'
    pd.DataFrame(rows).to_pickle(export_path, compression='gzip')
    catalogue_path = _make_catalogue(tmp_path / 'catalogue.json')
    return export_path, catalogue_path


def test_run_analysis_exports_all_aggregate_csvs_without_pii(tmp_path: Path) -> None:
    export_path, catalogue_path = _synthetic_backfill(tmp_path)
    work_dir = tmp_path / 'work'
    out_dir = tmp_path / 'out'
    run_backfill_pipeline(export_path, catalogue_path, work_dir, '2026-12-04')
    run_dir = latest_published_run(work_dir)

    summary = run_analysis(run_dir, out_dir)
    assert summary['participants_rows'] == 700
    assert summary['paired_patches'] == 1
    assert summary['paired_champion_positions'] == 5
    assert len(summary['exported_files']) == 8

    for filename in summary['exported_files']:
        csv_path = out_dir / filename
        assert csv_path.is_file()
        frame = pd.read_csv(csv_path)
        assert not frame.empty
        assert 'puuid_hash' not in frame.columns
        assert 'game_id' not in frame.columns

    seg = pd.read_csv(out_dir / 'backfill_segment_summary.csv')
    assert len(seg) == 4
    assert abs(seg['share_pct'].sum() - 100.0) < 0.2
    consistency = pd.read_csv(out_dir / 'backfill_player_consistency.csv')
    assert set(consistency['region']) == {'EUN', 'KR'}
