"""Validate and publish EUN/KR backfill participant snapshots into Parquet/CSV marts."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from pipeline.historic import (
    ROOT,
    QualityError,
    _atomic_json,
    _json,
    _now,
    _registry,
    _sha,
    _snapshot,
    _stage,
    status,
)

VERSION = 'backfill-v1'
VALID_REGIONS = frozenset({'EUN', 'KR'})
VALID_ROLES = frozenset({'TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT'})
ROLE_NORMALIZATION = {
    'TOP': 'TOP',
    'JUNGLE': 'JUNGLE',
    'MIDDLE': 'MID',
    'MID': 'MID',
    'BOTTOM': 'BOT',
    'BOT': 'BOT',
    'SUPPORT': 'SUPPORT',
}
PLAYERS_PER_GAME = 10
PLAYERS_PER_TEAM = 5
TEAMS_PER_GAME = 2
MIN_DURATION_SEC = 300
MAX_DURATION_SEC = 5400
MINIMUM_PICKS_FOR_RATES = 30
MAX_KP_TOLERANCE = 1.001
PICK_RATE_SUM_TOLERANCE = 1e-5
SECONDS_PER_MINUTE = 60.0

FILES = (
    'participants.parquet',
    'quarantine.parquet',
    'champion_patch.parquet',
    'champion_patch.csv',
    'patch_health.csv',
)

REQUIRED_INPUT_COLUMNS = (
    'region',
    'game_id',
    'start_utc',
    'duration',
    'queue',
    'platform_id',
    'game_version',
    'participant_id',
    'champion_id',
    'champion_name',
    'position',
    'win',
    'kills',
    'deaths',
    'assists',
    'gold_earned',
    'damage_to_champ',
    'damage_taken',
    'vision_score',
    'solo_tier',
    'team_baronKills',
    'team_dragonKills',
    'team_towerKills',
    'team_champKills',
    'team_riftHeraldKills',
    'team_inhibitorKills',
    'puuid_hash',
    'sample_bucket',
    'sample_hop',
)

OUTPUT_COLUMNS = [
    'region',
    'patch',
    'game_id',
    'participant_id',
    'team_side',
    'start_utc',
    'duration_sec',
    'queue',
    'platform_id',
    'game_version',
    'champion_id',
    'champion_name',
    'champion_ko',
    'role',
    'win',
    'kills',
    'deaths',
    'assists',
    'kda',
    'kill_participation',
    'gold_earned',
    'gpm',
    'dmg_to_champ',
    'dpm_champ',
    'dmg_taken',
    'vision_score',
    'solo_tier',
    'team_baron_kills',
    'team_dragon_kills',
    'team_tower_kills',
    'team_champ_kills',
    'team_rift_herald_kills',
    'team_inhibitor_kills',
    'puuid_hash',
    'sample_bucket',
    'sample_hop',
]


def _code_sha() -> str:
    files = [
        Path(__file__),
        ROOT / 'pipeline/historic.py',
        ROOT / 'sql/pipeline/backfill_champion_patch.sql',
        ROOT / 'sql/pipeline/backfill_patch_health.sql',
    ]
    return hashlib.sha256(''.join(_sha(path) for path in files).encode()).hexdigest()


def _read_backfill_frame(path: Path):
    import pandas as pd

    suffixes = ''.join(path.suffixes).lower()
    if suffixes.endswith(('.pkl.gz', '.pkl', '.pickle')):
        return pd.read_pickle(path)
    if suffixes.endswith('.csv'):
        return pd.read_csv(path, keep_default_na=False, low_memory=False)
    if suffixes.endswith('.parquet'):
        return pd.read_parquet(path)
    raise QualityError(f'Unsupported backfill input format: {path.name}')


def _parse_strict_win(series):
    import pandas as pd

    if pd.api.types.is_bool_dtype(series):
        return series.astype('int64')
    if pd.api.types.is_numeric_dtype(series):
        if series.isna().any() or not series.isin([0, 1]).all():
            raise QualityError('Win column contains values outside {0, 1}.')
        return series.astype('int64')
    normalized = series.astype(str).str.strip().str.lower()
    mapping = {'true': 1, 'false': 0, '1': 1, '0': 0}
    mapped = normalized.map(mapping)
    if mapped.isna().any():
        raise QualityError('Win column contains invalid boolean strings.')
    return mapped.astype('int64')


def extract(
    export_path: str | Path,
    catalogue_path: str | Path,
    work_dir: str | Path,
    batch_date: str,
    *,
    refresh: bool = False,
) -> str:
    """Pin backfill snapshot and static catalogue bytes to batch_date."""
    if date.fromisoformat(batch_date).isoformat() != batch_date:
        raise ValueError('batch_date must follow YYYY-MM-DD format.')
    work = Path(work_dir).resolve()
    source = Path(export_path)
    catalogue = Path(catalogue_path)
    with _stage(work, batch_date, 'extract'):
        with _registry(work) as con:
            saved = con.execute('SELECT manifest_path FROM batch_inputs WHERE batch_date=?', (batch_date,)).fetchone()
        if saved and not refresh:
            return str(work / saved['manifest_path'])
        sources = {
            'backfill': _snapshot(source, work, source.name),
            'catalogue': _snapshot(catalogue, work, 'catalogue.json'),
        }
        identity = {
            'batch_date': batch_date,
            'version': VERSION,
            'code_sha256': _code_sha(),
            'sources': sources,
        }
        dataset_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        relative = Path('snapshots') / f'{dataset_id}.json'
        _atomic_json(work / relative, {**identity, 'dataset_id': dataset_id})
        with _registry(work) as con:
            if refresh:
                con.execute(
                    'INSERT INTO batch_inputs VALUES (?, ?) ON CONFLICT(batch_date) '
                    'DO UPDATE SET manifest_path=excluded.manifest_path',
                    (batch_date, relative.as_posix()),
                )
            else:
                con.execute('INSERT OR IGNORE INTO batch_inputs VALUES (?, ?)', (batch_date, relative.as_posix()))
            selected = con.execute(
                'SELECT manifest_path FROM batch_inputs WHERE batch_date=?', (batch_date,)
            ).fetchone()
        return str(work / selected['manifest_path'])


def transform(manifest_path: str | Path) -> str:
    """Normalize schema, quarantine incomplete games, and build DuckDB/Parquet marts."""
    import duckdb
    import numpy as np
    import pandas as pd

    manifest_file = Path(manifest_path).resolve()
    work, manifest = manifest_file.parent.parent, _json(manifest_file)
    with _stage(work, manifest['batch_date'], 'transform'):
        if manifest['code_sha256'] != _code_sha():
            raise QualityError('Transform code changed. Use --refresh-snapshot to create a new snapshot.')
        sources = manifest['sources']
        for entry in sources.values():
            if _sha(work / entry['path']) != entry['sha256']:
                raise QualityError('Snapshot checksum mismatch.')

        raw = _read_backfill_frame(work / sources['backfill']['path'])
        missing_cols = [col for col in REQUIRED_INPUT_COLUMNS if col not in raw.columns]
        if missing_cols:
            raise QualityError(f'Missing required columns: {", ".join(missing_cols)}')
        if raw.empty:
            raise QualityError('Backfill snapshot has no rows.')

        frame = pd.DataFrame(
            {
                'region': raw['region'].astype(str).str.strip().str.upper(),
                'game_id': pd.to_numeric(raw['game_id'], errors='raise'),
                'participant_id': pd.to_numeric(raw['participant_id'], errors='raise'),
                'start_utc': raw['start_utc'].astype(str).str.strip(),
                'duration_sec': pd.to_numeric(raw['duration'], errors='raise'),
                'queue': raw['queue'].astype(str).str.strip(),
                'platform_id': raw['platform_id'].astype(str).str.strip().str.upper(),
                'game_version': raw['game_version'].astype(str).str.strip(),
                'champion_id': pd.to_numeric(raw['champion_id'], errors='raise'),
                'champion_name': raw['champion_name'].astype(str).str.strip(),
                'role': raw['position'].astype(str).str.strip().str.upper().map(ROLE_NORMALIZATION),
                'win': _parse_strict_win(raw['win']),
                'kills': pd.to_numeric(raw['kills'], errors='raise'),
                'deaths': pd.to_numeric(raw['deaths'], errors='raise'),
                'assists': pd.to_numeric(raw['assists'], errors='raise'),
                'gold_earned': pd.to_numeric(raw['gold_earned'], errors='raise'),
                'dmg_to_champ': pd.to_numeric(raw['damage_to_champ'], errors='raise'),
                'dmg_taken': pd.to_numeric(raw['damage_taken'], errors='raise'),
                'vision_score': pd.to_numeric(raw['vision_score'], errors='raise'),
                'solo_tier': raw['solo_tier'].astype(str).str.strip().replace({'': 'UNKNOWN', 'nan': 'UNKNOWN'}),
                'team_baron_kills': pd.to_numeric(raw['team_baronKills'], errors='raise'),
                'team_dragon_kills': pd.to_numeric(raw['team_dragonKills'], errors='raise'),
                'team_tower_kills': pd.to_numeric(raw['team_towerKills'], errors='raise'),
                'team_champ_kills': pd.to_numeric(raw['team_champKills'], errors='raise'),
                'team_rift_herald_kills': pd.to_numeric(raw['team_riftHeraldKills'], errors='raise'),
                'team_inhibitor_kills': pd.to_numeric(raw['team_inhibitorKills'], errors='raise'),
                'puuid_hash': raw['puuid_hash'].astype(str).str.strip(),
                'sample_bucket': pd.to_numeric(raw['sample_bucket'], errors='raise'),
                'sample_hop': pd.to_numeric(raw['sample_hop'], errors='raise'),
            }
        )

        if not frame['region'].isin(VALID_REGIONS).all():
            raise QualityError('Region values must be within EUN or KR.')
        if frame['role'].isna().any():
            raise QualityError('Position contains unsupported role labels.')
        if frame.duplicated(['region', 'game_id', 'participant_id']).any():
            raise QualityError('Duplicate primary keys detected for (region, game_id, participant_id).')

        integer_columns = [
            'game_id',
            'participant_id',
            'duration_sec',
            'champion_id',
            'win',
            'kills',
            'deaths',
            'assists',
            'gold_earned',
            'dmg_to_champ',
            'dmg_taken',
            'vision_score',
            'team_baron_kills',
            'team_dragon_kills',
            'team_tower_kills',
            'team_champ_kills',
            'team_rift_herald_kills',
            'team_inhibitor_kills',
            'sample_bucket',
            'sample_hop',
        ]
        values = frame[integer_columns].to_numpy(dtype=float)
        if not np.isfinite(values).all() or (values < 0).any() or not (values == np.floor(values)).all():
            raise QualityError('Numeric fields contain negative, non-finite, or non-integer values.')
        for col in integer_columns:
            frame[col] = frame[col].astype('int64')

        if not frame['participant_id'].between(1, PLAYERS_PER_GAME).all():
            raise QualityError('participant_id must be between 1 and 10.')

        version_parts = frame['game_version'].str.split('.')
        if (version_parts.str.len() < 2).any():
            raise QualityError('game_version must contain major.minor segments.')
        frame['patch'] = version_parts.str[0] + '.' + version_parts.str[1]
        frame['team_side'] = np.where(frame['participant_id'] <= PLAYERS_PER_TEAM, 100, 200).astype('int64')

        grouped = frame.groupby(['region', 'game_id'], sort=False)
        stats = grouped.agg(
            players=('participant_id', 'size'),
            winners=('win', 'sum'),
            durations=('duration_sec', 'nunique'),
            duration=('duration_sec', 'first'),
            patches=('patch', 'nunique'),
        )
        reasons = {
            'incomplete_participants': stats.players != PLAYERS_PER_GAME,
            'invalid_winner_count': stats.winners != PLAYERS_PER_TEAM,
            'inconsistent_duration': stats.durations != 1,
            'inconsistent_patch': stats.patches != 1,
            'duration_outside_5_90_minutes': ~stats.duration.between(MIN_DURATION_SEC, MAX_DURATION_SEC),
        }

        role_counts = frame.groupby(['region', 'game_id', 'team_side', 'role'], sort=False).size()
        duplicate_roles = role_counts[role_counts != 1].index.droplevel([2, 3])
        team_stats = frame.groupby(['region', 'game_id', 'team_side'], sort=False).agg(
            size=('win', 'size'),
            outcomes=('win', 'nunique'),
        )
        bad_teams = team_stats[(team_stats['size'] != PLAYERS_PER_TEAM) | (team_stats.outcomes != 1)].index.droplevel(2)
        team_counts = team_stats.groupby(level=[0, 1]).size()
        reasons['duplicate_team_role'] = pd.Series(stats.index.isin(duplicate_roles), index=stats.index)
        reasons['invalid_team_structure'] = pd.Series(stats.index.isin(bad_teams), index=stats.index) | (
            team_counts.reindex(stats.index) != TEAMS_PER_GAME
        )

        bad = pd.DataFrame(reasons, index=stats.index).any(axis=1)
        bad_index = stats[bad].index
        key_index = frame.set_index(['region', 'game_id']).index
        rejected = key_index.isin(bad_index)

        quarantine = frame[rejected].copy()
        reason_by_game = {key: ','.join(name for name, mask in reasons.items() if mask.loc[key]) for key in bad_index}
        quarantine['quarantine_reason'] = [
            reason_by_game[(reg, gid)] for reg, gid in zip(quarantine.region, quarantine.game_id, strict=True)
        ]

        clean = frame[~rejected].copy()
        if clean.empty:
            raise QualityError('No valid games remained after quarantine.')

        # Recompute per-minute and team-relative metrics strictly on complete games.
        duration_min = clean['duration_sec'] / SECONDS_PER_MINUTE
        clean['kda'] = (clean['kills'] + clean['assists']) / clean['deaths'].clip(lower=1)
        clean['gpm'] = clean['gold_earned'] / duration_min
        clean['dpm_champ'] = clean['dmg_to_champ'] / duration_min
        team_kills = clean.groupby(['region', 'game_id', 'team_side'])['kills'].transform('sum')
        clean['kill_participation'] = np.where(team_kills > 0, (clean['kills'] + clean['assists']) / team_kills, np.nan)

        cat = _json(work / sources['catalogue']['path'])
        names = {champ['id']: champ['name'] for champ in cat['champions']}
        canonical = {name.casefold(): name for name in names}
        clean['champion_name'] = clean['champion_name'].map(lambda name: canonical.get(name.casefold(), name))
        clean['champion_ko'] = clean['champion_name'].map(names)
        clean = clean[OUTPUT_COLUMNS]

        run = work / 'runs' / manifest['batch_date'] / uuid.uuid4().hex
        run.mkdir(parents=True)
        with duckdb.connect(':memory:') as db:
            db.register('normalized', clean)
            db.register('quarantined', quarantine)
            db.execute(
                'COPY (SELECT * FROM normalized ORDER BY region, patch, game_id, participant_id) TO ? (FORMAT PARQUET)',
                [str(run / 'participants.parquet')],
            )
            db.execute('COPY quarantined TO ? (FORMAT PARQUET)', [str(run / 'quarantine.parquet')])
            db.execute('CREATE VIEW participants AS SELECT * FROM normalized')
            for mart_name, sql_name in (
                ('champion_patch', 'backfill_champion_patch'),
                ('patch_health', 'backfill_patch_health'),
            ):
                sql = (ROOT / f'sql/pipeline/{sql_name}.sql').read_text(encoding='utf-8')
                db.execute(f'CREATE TEMP TABLE {mart_name} AS {sql}')
                db.execute(f'COPY {mart_name} TO ? (HEADER, FORMAT CSV)', [str(run / f'{mart_name}.csv')])
            db.execute('COPY champion_patch TO ? (FORMAT PARQUET)', [str(run / 'champion_patch.parquet')])

        audit = {
            'selected_rows_by_region': {
                str(region): int(count) for region, count in frame['region'].value_counts().sort_index().items()
            },
            'selected_rows': len(frame),
            'accepted_rows': len(clean),
            'accepted_games': int((~bad).sum()),
            'accepted_games_by_region': {
                str(region): int(count)
                for region, count in clean.groupby('region')['game_id'].nunique().sort_index().items()
            },
            'quarantined_rows': len(quarantine),
            'quarantined_games': int(bad.sum()),
            'quarantined_games_by_reason': {reason: int(mask.sum()) for reason, mask in reasons.items()},
            'unknown_champion_names': int(clean['champion_ko'].isna().sum()),
            'catalogue_version': cat['version'],
            'minimum_picks_for_rates': MINIMUM_PICKS_FOR_RATES,
            'unit': '경기×참여자',
            'regions': sorted(clean['region'].unique().tolist()),
            'patches_count': int(clean['patch'].nunique()),
            'is_current_match_data': False,
            'tier_coverage': 'UNKNOWN (경기 당시 티어 미제공)',
            'partition_semantics': '입력 스냅샷의 수집 배치 날짜이며 경기 발생 날짜가 아님',
        }
        _atomic_json(
            run / 'manifest.json',
            {**manifest, 'audit': audit, 'artifacts': {name: _sha(run / name) for name in FILES}},
        )
        return str(run)


def _fetch_one(db: Any, query: str) -> tuple[Any, ...]:
    row = db.execute(query).fetchone()
    if row is None:
        raise QualityError('Expected a result row from DuckDB verification query.')
    return tuple(row)


def _verify(run: Path) -> dict[str, Any]:
    import duckdb

    manifest = _json(run / 'manifest.json')
    for name in FILES:
        if manifest['artifacts'].get(name) != _sha(run / name):
            raise QualityError('Artifact checksum mismatch.')
    with duckdb.connect(':memory:') as db:
        db.read_parquet(str(run / 'participants.parquet')).create_view('participants')
        db.read_parquet(str(run / 'champion_patch.parquet')).create_view('mart')
        rows, games = _fetch_one(db, 'SELECT count(*), count(DISTINCT (region, game_id)) FROM participants')
        duplicate_keys = _fetch_one(
            db, 'SELECT count(*) - count(DISTINCT (region, game_id, participant_id)) FROM participants'
        )[0]
        invalid = _fetch_one(
            db,
            f"""SELECT count(*) FROM participants WHERE
                region NOT IN ('EUN', 'KR')
                OR role NOT IN ('TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT')
                OR win NOT IN (0, 1)
                OR duration_sec NOT BETWEEN {MIN_DURATION_SEC} AND {MAX_DURATION_SEC}
                OR NOT isfinite(gpm) OR NOT isfinite(dpm_champ) OR gpm < 0 OR dpm_champ < 0
                OR (kill_participation IS NOT NULL AND (kill_participation < 0 OR kill_participation > {MAX_KP_TOLERANCE}))""",
        )[0]
        bad_denominators = _fetch_one(
            db,
            f"""SELECT count(*) FROM (
                SELECT region, patch, role FROM mart GROUP BY ALL
                HAVING abs(sum(pick_rate_pct) - 100) > {PICK_RATE_SUM_TOLERANCE}
                    OR sum(games) != max(role_participants)
            )""",
        )[0]
        bad_rates = _fetch_one(
            db,
            f"""SELECT count(*) FROM mart WHERE wins > games OR wins < 0
                OR (games < {MINIMUM_PICKS_FOR_RATES} AND (
                    win_rate_pct IS NOT NULL OR wilson_low_pct IS NOT NULL OR wilson_high_pct IS NOT NULL
                ))
                OR (games >= {MINIMUM_PICKS_FOR_RATES} AND (
                    win_rate_pct IS NULL OR wilson_low_pct IS NULL OR wilson_high_pct IS NULL
                ))""",
        )[0]
        null_kp = _fetch_one(db, 'SELECT count(*) FROM participants WHERE kill_participation IS NULL')[0]
        missing_mart_rows = _fetch_one(
            db,
            """WITH expected AS (
                    SELECT region, patch, role, count(*) AS n FROM participants GROUP BY ALL
                ), actual AS (
                    SELECT region, patch, role, sum(games) AS n FROM mart GROUP BY ALL
                )
                SELECT count(*) FROM expected FULL OUTER JOIN actual USING (region, patch, role)
                WHERE expected.n IS DISTINCT FROM actual.n""",
        )[0]

    audit = manifest['audit']
    checks = {
        'nonempty': rows > 0,
        'counts_match': rows == audit['accepted_rows'] and games == audit['accepted_games'],
        'complete_games': rows == games * PLAYERS_PER_GAME,
        'unique_keys': duplicate_keys == 0,
        'metric_ranges': invalid == 0,
        'mart_denominators': bad_denominators == 0,
        'mart_covers_participants': missing_mart_rows == 0,
        'small_sample_suppression': bad_rates == 0,
        'row_reconciliation': audit['selected_rows'] == rows + audit['quarantined_rows'],
    }
    if not all(checks.values()):
        raise QualityError('Quality checks failed: ' + ', '.join(k for k, v in checks.items() if not v))
    return {
        'passed': True,
        'checks': checks,
        'null_kill_participation': null_kp,
        'audit': audit,
        'dataset_id': manifest['dataset_id'],
    }


def validate(run_dir: str | Path) -> str:
    run = Path(run_dir).resolve()
    manifest = _json(run / 'manifest.json')
    with _stage(run.parents[2], manifest['batch_date'], 'validate'):
        report = _verify(run)
        _atomic_json(run / 'quality.json', report)
    return str(run)


def publish(run_dir: str | Path) -> dict[str, Any]:
    """Atomically register a validated backfill run in the SQLite publication registry."""
    run = Path(run_dir).resolve()
    manifest, work = _json(run / 'manifest.json'), run.parents[2]
    with _stage(work, manifest['batch_date'], 'publish'):
        quality = _json(run / 'quality.json')
        if not quality.get('passed') or quality['dataset_id'] != manifest['dataset_id']:
            raise QualityError('Validated quality report is required before publishing.')
        _verify(run)
        with _registry(work) as con:
            con.execute(
                'INSERT INTO publications VALUES (?, ?, ?, ?) ON CONFLICT(batch_date) DO UPDATE '
                'SET dataset_id=excluded.dataset_id, run_dir=excluded.run_dir, published_at=excluded.published_at',
                (manifest['batch_date'], manifest['dataset_id'], str(run.relative_to(work)), _now()),
            )
    return {
        'batch_date': manifest['batch_date'],
        'dataset_id': manifest['dataset_id'],
        'run_dir': str(run.relative_to(work)),
        'audit': manifest['audit'],
    }


def latest_published_run(work_dir: str | Path) -> Path:
    """Resolve the latest published backfill run directory from the registry."""
    work = Path(work_dir).resolve()
    info = status(work)
    latest = info.get('latest')
    if not latest:
        raise FileNotFoundError(f'No published backfill pipeline run found in {work}')
    return work / latest['run_dir']


def run_backfill_pipeline(
    export_path: str | Path,
    catalogue_path: str | Path,
    work_dir: str | Path,
    batch_date: str,
    *,
    refresh: bool = False,
) -> dict[str, Any]:
    return publish(validate(transform(extract(export_path, catalogue_path, work_dir, batch_date, refresh=refresh))))
