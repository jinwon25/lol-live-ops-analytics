"""Unit tests for the EUN/KR backfill Parquet/CSV mart pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from pipeline.backfill import QualityError, latest_published_run, run_backfill_pipeline, status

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


def _make_game_rows(
    region: str,
    game_id: int,
    *,
    patch: str = '15.24.1',
    duration: int = 1800,
    invalid_winners: bool = False,
    zero_team_kills: bool = False,
) -> list[dict]:
    rows = []
    for idx in range(1, 11):
        team_idx = 0 if idx <= 5 else 1
        role = ROLES[(idx - 1) % 5]
        champ_id, champ_name, _ = CHAMPS[(idx - 1) % 5]
        if champ_name == 'Fiddlesticks' and idx == 3:
            champ_name = 'FiddleSticks'
        win = False if invalid_winners else (team_idx == 0)
        kills = 0 if zero_team_kills else (3 if win else 1)
        assists = 0 if zero_team_kills else 2
        team_kills = 0 if zero_team_kills else kills * 5
        rows.append(
            {
                'region': region,
                'game_id': game_id,
                'start_utc': '2025-12-10T12:00:00Z',
                'duration': duration,
                'queue': 'RANKED_SOLO_5x5',
                'platform_id': 'EUN1' if region == 'EUN' else 'KR',
                'game_version': patch,
                'participant_id': idx,
                'champion_id': champ_id,
                'champion_name': champ_name,
                'position': role,
                'win': win,
                'kills': kills,
                'deaths': 2,
                'assists': assists,
                'gold_earned': 11000,
                'damage_to_champ': 18000,
                'damage_taken': 15000,
                'vision_score': 24,
                'solo_tier': '',
                'team_baronKills': 1 if win else 0,
                'team_dragonKills': 3 if win else 1,
                'team_towerKills': 8 if win else 2,
                'team_champKills': team_kills,
                'team_riftHeraldKills': 1 if win else 0,
                'team_inhibitorKills': 1 if win else 0,
                'puuid_hash': f'{region.lower()}_p{(game_id * 3 + idx) % 40}',
                'sample_bucket': 50,
                'sample_hop': 1,
            }
        )
    return rows


def test_backfill_pipeline_quarantines_invalid_games_and_publishes_marts(tmp_path: Path) -> None:
    rows: list[dict] = []
    for i in range(1, 32):
        rows.extend(_make_game_rows('EUN', 1000 + i, patch='15.24.1'))
        rows.extend(_make_game_rows('KR', 2000 + i, patch='15.24.1', duration=1700))
    # One invalid winner game (all 10 False) and one zero-kill game (null KP)
    rows.extend(_make_game_rows('EUN', 9991, invalid_winners=True))
    rows.extend(_make_game_rows('KR', 9992, zero_team_kills=True))

    export_path = tmp_path / 'sample.pkl.gz'
    pd.DataFrame(rows).to_pickle(export_path, compression='gzip')
    catalogue_path = _make_catalogue(tmp_path / 'catalogue.json')
    work_dir = tmp_path / 'work'

    published = run_backfill_pipeline(export_path, catalogue_path, work_dir, '2026-12-04')
    audit = published['audit']
    assert audit['selected_rows'] == 640
    assert audit['accepted_games'] == 63
    assert audit['accepted_rows'] == 630
    assert audit['quarantined_games'] == 1
    assert audit['quarantined_games_by_reason']['invalid_winner_count'] == 1
    assert audit['unknown_champion_names'] == 0

    run_dir = latest_published_run(work_dir)
    with duckdb.connect(':memory:') as db:
        roles = {
            row[0]
            for row in db.execute(
                f"SELECT DISTINCT role FROM read_parquet('{(run_dir / 'participants.parquet').as_posix()}')"
            ).fetchall()
        }
        assert roles == {'TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT'}
        fiddle_names = {
            row[0]
            for row in db.execute(
                f"SELECT DISTINCT champion_name FROM read_parquet('{(run_dir / 'participants.parquet').as_posix()}') "
                "WHERE champion_id = 3"
            ).fetchall()
        }
        assert fiddle_names == {'Fiddlesticks'}
        null_kp = db.execute(
            f"SELECT count(*) FROM read_parquet('{(run_dir / 'participants.parquet').as_posix()}') "
            'WHERE kill_participation IS NULL'
        ).fetchone()[0]
        assert null_kp == 10

        mart = db.execute(f"SELECT * FROM read_parquet('{(run_dir / 'champion_patch.parquet').as_posix()}')").df()
        assert len(mart) == 10
        assert mart['win_rate_pct'].notna().all()

    state = status(work_dir)
    assert state['latest']['batch_date'] == '2026-12-04'


def test_backfill_pipeline_rejects_duplicate_primary_keys(tmp_path: Path) -> None:
    rows = _make_game_rows('EUN', 1001)
    rows.append(dict(rows[0]))
    export_path = tmp_path / 'dup.pkl.gz'
    pd.DataFrame(rows).to_pickle(export_path, compression='gzip')
    catalogue_path = _make_catalogue(tmp_path / 'catalogue.json')

    with pytest.raises(QualityError, match='Duplicate primary keys'):
        run_backfill_pipeline(export_path, catalogue_path, tmp_path / 'work', '2026-12-04')
