"""Extended Phase 2/3 analytics on the published 97k EUN/KR backfill Parquet mart.

Consumes only the validated Parquet/CSV publication produced by `pipeline/backfill.py`
and writes aggregate-only (PII-free) CSV summaries to `outputs/backfill_*.csv`.
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from contextlib import closing
from itertools import permutations
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.run_meta import DEFAULT_FDR_ALPHA, apply_fdr_postprocessing  # noqa: E402
from src.segment import FEATURES, REFERENCE_METRICS, RNG, role_internal_z  # noqa: E402

DEFAULT_WORK_DIR = ROOT / '.local/pipeline/backfill'
DEFAULT_OUT_DIR = ROOT / 'outputs'
HISTORIC_CENTROIDS_PATH = ROOT / 'outputs/segment_centroids.csv'
MINIMUM_PICKS_FOR_RATES = 30
SILHOUETTE_SAMPLE_SIZE = 5000
KMEANS_N_CLUSTERS = 4
KMEANS_N_INIT = 10
K_SEARCH_RANGE = range(2, 7)
TOP_N_CONCENTRATION = (3, 5)
CONSISTENCY_MIN_GAMES_THRESHOLDS = (2, 5)
Z_COLUMNS = [f'z_{feature}' for feature in FEATURES]


def _patch_sort_key(patch: object) -> tuple[int, int]:
    major, minor = str(patch).split('.')[:2]
    return int(major), int(minor)


def _gini(counts: np.ndarray) -> float:
    values = np.sort(np.asarray(counts, dtype=float))
    total = values.sum()
    n_items = len(values)
    if n_items == 0 or total <= 0:
        return 0.0
    index = np.arange(1, n_items + 1, dtype=float)
    return float((2.0 * np.sum(index * values)) / (n_items * total) - (n_items + 1.0) / n_items)


def _two_proportion_z(success_a: pd.Series, total_a: pd.Series, success_b: pd.Series, total_b: pd.Series) -> pd.Series:
    """Compute pooled two-proportion z-statistic for (B - A)."""
    pa = success_a / total_a
    pb = success_b / total_b
    pooled = (success_a + success_b) / (total_a + total_b)
    se = np.sqrt(pooled * (1.0 - pooled) * (1.0 / total_a + 1.0 / total_b))
    with np.errstate(divide='ignore', invalid='ignore'):
        z_stat = np.where(se > 0, (pb - pa) / se, np.nan)
    return pd.Series(z_stat, index=success_a.index, dtype=float)


def build_patch_region_tempo(patch_health: pd.DataFrame) -> pd.DataFrame:
    """Pivot patch health into EUN vs KR game tempo and objective comparison rows."""
    eun = patch_health[patch_health['region'] == 'EUN'].set_index('patch')
    kr = patch_health[patch_health['region'] == 'KR'].set_index('patch')
    patches = sorted(set(eun.index) & set(kr.index), key=_patch_sort_key)

    rows = []
    for patch in patches:
        e_row, k_row = eun.loc[patch], kr.loc[patch]
        rows.append(
            {
                'patch': patch,
                'eun_games': int(e_row['games']),
                'kr_games': int(k_row['games']),
                'eun_median_duration_sec': float(e_row['median_duration_sec']),
                'kr_median_duration_sec': float(k_row['median_duration_sec']),
                'duration_diff_eun_minus_kr_sec': float(e_row['median_duration_sec'] - k_row['median_duration_sec']),
                'eun_mean_kills': round(float(e_row['mean_total_kills_per_game']), 2),
                'kr_mean_kills': round(float(k_row['mean_total_kills_per_game']), 2),
                'kills_diff_kr_minus_eun': round(
                    float(k_row['mean_total_kills_per_game'] - e_row['mean_total_kills_per_game']), 2
                ),
                'eun_mean_dragons': round(float(e_row['mean_dragons_per_game']), 3),
                'kr_mean_dragons': round(float(k_row['mean_dragons_per_game']), 3),
                'dragons_diff_kr_minus_eun': round(
                    float(k_row['mean_dragons_per_game'] - e_row['mean_dragons_per_game']), 3
                ),
                'eun_mean_barons': round(float(e_row['mean_barons_per_game']), 3),
                'kr_mean_barons': round(float(k_row['mean_barons_per_game']), 3),
                'barons_diff_kr_minus_eun': round(
                    float(k_row['mean_barons_per_game'] - e_row['mean_barons_per_game']), 3
                ),
                'eun_mean_towers': round(float(e_row['mean_towers_per_game']), 3),
                'kr_mean_towers': round(float(k_row['mean_towers_per_game']), 3),
                'towers_diff_kr_minus_eun': round(
                    float(k_row['mean_towers_per_game'] - e_row['mean_towers_per_game']), 3
                ),
                'eun_mean_heralds': round(float(e_row['mean_heralds_per_game']), 3),
                'kr_mean_heralds': round(float(k_row['mean_heralds_per_game']), 3),
                'eun_mean_gpm': round(float(e_row['mean_gpm']), 2),
                'kr_mean_gpm': round(float(k_row['mean_gpm']), 2),
                'eun_mean_dpm_champ': round(float(e_row['mean_dpm_champ']), 2),
                'kr_mean_dpm_champ': round(float(k_row['mean_dpm_champ']), 2),
                'eun_mean_vision': round(float(e_row['mean_vision_score']), 2),
                'kr_mean_vision': round(float(k_row['mean_vision_score']), 2),
            }
        )
    return pd.DataFrame(rows)


def build_diversity_by_role(champion_patch: pd.DataFrame) -> pd.DataFrame:
    """Compute HHI, Gini, and top-k pick concentration per (region, patch, role)."""
    rows = []
    grouped = champion_patch.groupby(['region', 'patch', 'role'], sort=False)
    for (region, patch, role), group in grouped:
        counts = group['games'].to_numpy(dtype=float)
        total = counts.sum()
        shares = counts / total
        sorted_shares = np.sort(shares)[::-1]
        rows.append(
            {
                'region': region,
                'patch': patch,
                'role': role,
                'role_participants': int(total),
                'unique_champions': int(len(counts)),
                'hhi': round(float(np.sum(shares**2)), 6),
                'effective_champions': round(float(1.0 / np.sum(shares**2)), 2),
                'gini': round(_gini(counts), 6),
                'top3_share_pct': round(float(sorted_shares[: TOP_N_CONCENTRATION[0]].sum() * 100.0), 2),
                'top5_share_pct': round(float(sorted_shares[: TOP_N_CONCENTRATION[1]].sum() * 100.0), 2),
            }
        )
    result = pd.DataFrame(rows)
    if result.empty:
        return result
    result['_sort'] = result['patch'].map(_patch_sort_key)
    return result.sort_values(['region', '_sort', 'role']).drop(columns=['_sort']).reset_index(drop=True)


def build_champion_region_gap(
    champion_patch: pd.DataFrame,
    *,
    minimum_picks: int = MINIMUM_PICKS_FOR_RATES,
    fdr_alpha: float = DEFAULT_FDR_ALPHA,
) -> pd.DataFrame:
    """Compare pick rates and win rates across regions for paired (patch, role, champion) cells."""
    keys = ['patch', 'role', 'champion_id']
    eun = champion_patch[champion_patch['region'] == 'EUN'].copy()
    kr = champion_patch[champion_patch['region'] == 'KR'].copy()
    merged = eun.merge(kr, on=keys, suffixes=('_eun', '_kr'))
    eligible = merged[(merged['games_eun'] >= minimum_picks) & (merged['games_kr'] >= minimum_picks)].copy()
    if eligible.empty:
        return pd.DataFrame()

    out = pd.DataFrame(
        {
            'patch': eligible['patch'],
            'role': eligible['role'],
            'champion_id': eligible['champion_id'].astype(int),
            'champion_name': eligible['champion_name_eun'],
            'champion_ko': eligible['champion_ko_eun'].fillna(eligible['champion_ko_kr']),
            'eun_games': eligible['games_eun'].astype(int),
            'eun_wins': eligible['wins_eun'].astype(int),
            'eun_role_participants': eligible['role_participants_eun'].astype(int),
            'eun_pick_rate_pct': eligible['pick_rate_pct_eun'].round(3),
            'eun_win_rate_pct': eligible['win_rate_pct_eun'].round(2),
            'kr_games': eligible['games_kr'].astype(int),
            'kr_wins': eligible['wins_kr'].astype(int),
            'kr_role_participants': eligible['role_participants_kr'].astype(int),
            'kr_pick_rate_pct': eligible['pick_rate_pct_kr'].round(3),
            'kr_win_rate_pct': eligible['win_rate_pct_kr'].round(2),
        }
    )
    out['pick_rate_diff_kr_minus_eun_pp'] = (out['kr_pick_rate_pct'] - out['eun_pick_rate_pct']).round(3)
    out['win_rate_diff_kr_minus_eun_pp'] = (out['kr_win_rate_pct'] - out['eun_win_rate_pct']).round(2)
    out['pr_z_stat'] = _two_proportion_z(
        out['eun_games'], out['eun_role_participants'], out['kr_games'], out['kr_role_participants']
    ).round(4)
    out['wr_z_stat'] = _two_proportion_z(out['eun_wins'], out['eun_games'], out['kr_wins'], out['kr_games']).round(4)

    out = apply_fdr_postprocessing(out, alpha=fdr_alpha)
    out['_sort'] = out['patch'].map(_patch_sort_key)
    return (
        out.sort_values(['_sort', 'role', 'pr_z_stat'], ascending=[True, True, False])
        .drop(columns=['_sort'])
        .reset_index(drop=True)
    )


def build_repeat_player_sensitivity(participants: pd.DataFrame, *, seed: int = RNG) -> pd.DataFrame:
    """Compare full participant rows against a 1-game-per-(region, puuid_hash) subsample."""
    dedup = (
        participants.sample(frac=1.0, random_state=seed)
        .drop_duplicates(subset=['region', 'puuid_hash'], keep='first')
        .copy()
    )

    rows = []
    for region in sorted(participants['region'].unique()):
        full_reg = participants[participants['region'] == region]
        sub_reg = dedup[dedup['region'] == region]
        for role in sorted(full_reg['role'].unique()):
            f_role = full_reg[full_reg['role'] == role]
            s_role = sub_reg[sub_reg['role'] == role]
            f_pick = f_role['champion_name'].value_counts(normalize=True) * 100.0
            s_pick = s_role['champion_name'].value_counts(normalize=True) * 100.0
            common_champs = f_pick.index.union(s_pick.index)
            pick_diffs = (
                f_pick.reindex(common_champs, fill_value=0.0) - s_pick.reindex(common_champs, fill_value=0.0)
            ).abs()

            f_wr = f_role.groupby('champion_name')['win'].agg(['count', 'mean'])
            s_wr = s_role.groupby('champion_name')['win'].agg(['count', 'mean'])
            eligible = f_wr.index[f_wr['count'] >= MINIMUM_PICKS_FOR_RATES].intersection(
                s_wr.index[s_wr['count'] >= MINIMUM_PICKS_FOR_RATES]
            )
            wr_diffs = (
                ((f_wr.loc[eligible, 'mean'] - s_wr.loc[eligible, 'mean']) * 100.0).abs()
                if len(eligible)
                else pd.Series(dtype=float)
            )
            rows.append(
                {
                    'region': region,
                    'role': role,
                    'full_rows': int(len(f_role)),
                    'dedup_rows': int(len(s_role)),
                    'retention_pct': round(len(s_role) * 100.0 / len(f_role), 2),
                    'gpm_diff_full_minus_dedup': round(float(f_role['gpm'].mean() - s_role['gpm'].mean()), 3),
                    'dpm_diff_full_minus_dedup': round(
                        float(f_role['dpm_champ'].mean() - s_role['dpm_champ'].mean()), 3
                    ),
                    'vision_diff_full_minus_dedup': round(
                        float(f_role['vision_score'].mean() - s_role['vision_score'].mean()), 3
                    ),
                    'kp_diff_full_minus_dedup_pp': round(
                        float((f_role['kill_participation'].mean() - s_role['kill_participation'].mean()) * 100.0), 3
                    ),
                    'deaths_diff_full_minus_dedup': round(float(f_role['deaths'].mean() - s_role['deaths'].mean()), 3),
                    'duration_median_diff_sec': round(
                        float(f_role['duration_sec'].median() - s_role['duration_sec'].median()), 1
                    ),
                    'champ_pick_median_abs_diff_pp': round(float(pick_diffs.median()), 4),
                    'champ_pick_max_abs_diff_pp': round(float(pick_diffs.max()), 4),
                    'champ_wr_eligible_count': int(len(eligible)),
                    'champ_wr_median_abs_diff_pp': round(float(wr_diffs.median()), 3) if len(wr_diffs) else np.nan,
                    'champ_wr_max_abs_diff_pp': round(float(wr_diffs.max()), 3) if len(wr_diffs) else np.nan,
                }
            )
    return pd.DataFrame(rows)


def _match_centroids_to_historic(
    new_centers: np.ndarray,
    historic_centroids: pd.DataFrame | None,
) -> tuple[dict[int, str], dict[int, float], dict[int, float]]:
    """Assign persona labels by matching K=4 centroids to Phase 3 reference centroids."""
    default_labels = {idx: f'cluster_{idx}' for idx in range(len(new_centers))}
    if historic_centroids is None or len(historic_centroids) != len(new_centers):
        return default_labels, {}, {}

    ref_cols = [f'{col}_centroid' for col in Z_COLUMNS]
    if not all(col in historic_centroids.columns for col in ref_cols) or 'persona' not in historic_centroids.columns:
        return default_labels, {}, {}

    ref_matrix = historic_centroids[ref_cols].to_numpy(dtype=float)
    ref_personas = historic_centroids['persona'].tolist()

    best_perm = min(
        permutations(range(len(new_centers))),
        key=lambda perm: sum(float(np.linalg.norm(new_centers[i] - ref_matrix[perm[i]])) for i in range(len(perm))),
    )
    labels: dict[int, str] = {}
    l2_distances: dict[int, float] = {}
    cos_sims: dict[int, float] = {}
    for new_idx, ref_idx in enumerate(best_perm):
        vec_a, vec_b = new_centers[new_idx], ref_matrix[ref_idx]
        labels[new_idx] = str(ref_personas[ref_idx])
        l2_distances[new_idx] = round(float(np.linalg.norm(vec_a - vec_b)), 4)
        denom = float(np.linalg.norm(vec_a) * np.linalg.norm(vec_b))
        cos_sims[new_idx] = round(float(np.dot(vec_a, vec_b) / denom), 4) if denom > 0 else math.nan
    return labels, l2_distances, cos_sims


def run_behavioral_segmentation(
    participants: pd.DataFrame,
    historic_centroids: pd.DataFrame | None = None,
    *,
    seed: int = RNG,
    n_clusters: int = KMEANS_N_CLUSTERS,
) -> dict[str, Any]:
    """Extend Phase 3 role-internal z-score K-means segmentation to the backfill dataset."""
    valid = participants.dropna(subset=FEATURES + REFERENCE_METRICS).copy().reset_index(drop=True)
    z_frame = role_internal_z(valid, FEATURES)
    matrix = z_frame[Z_COLUMNS].to_numpy(dtype=float)

    sample_size = min(SILHOUETTE_SAMPLE_SIZE, len(valid))
    rng = np.random.default_rng(seed)
    sample_idx = rng.choice(len(valid), size=sample_size, replace=False)
    sample_matrix = matrix[sample_idx]

    silhouette_by_k: dict[int, float] = {}
    for candidate_k in K_SEARCH_RANGE:
        if candidate_k >= sample_size:
            continue
        km_probe = KMeans(n_clusters=candidate_k, n_init=KMEANS_N_INIT, random_state=seed)
        probe_labels = km_probe.fit_predict(sample_matrix)
        silhouette_by_k[candidate_k] = round(float(silhouette_score(sample_matrix, probe_labels)), 4)

    model = KMeans(n_clusters=n_clusters, n_init=KMEANS_N_INIT, random_state=seed)
    valid['cluster_id'] = model.fit_predict(matrix)
    for col in Z_COLUMNS:
        valid[col] = z_frame[col]

    persona_map, l2_map, cos_map = _match_centroids_to_historic(model.cluster_centers_, historic_centroids)
    valid['persona'] = valid['cluster_id'].map(persona_map)

    summary_rows = []
    total_rows = len(valid)
    for cid in range(n_clusters):
        sub = valid[valid['cluster_id'] == cid]
        eun_sub = sub[sub['region'] == 'EUN']
        kr_sub = sub[sub['region'] == 'KR']
        eun_total = max(1, int((valid['region'] == 'EUN').sum()))
        kr_total = max(1, int((valid['region'] == 'KR').sum()))
        center = model.cluster_centers_[cid]
        summary_rows.append(
            {
                'cluster_id': cid,
                'persona': persona_map[cid],
                'n_rows': int(len(sub)),
                'share_pct': round(len(sub) * 100.0 / total_rows, 2),
                'eun_share_pct': round(len(eun_sub) * 100.0 / eun_total, 2),
                'kr_share_pct': round(len(kr_sub) * 100.0 / kr_total, 2),
                'win_rate_pct': round(float(sub['win'].mean() * 100.0), 2),
                'eun_win_rate_pct': round(float(eun_sub['win'].mean() * 100.0), 2) if len(eun_sub) else np.nan,
                'kr_win_rate_pct': round(float(kr_sub['win'].mean() * 100.0), 2) if len(kr_sub) else np.nan,
                'mean_gpm': round(float(sub['gpm'].mean()), 2),
                'mean_dpm_champ': round(float(sub['dpm_champ'].mean()), 2),
                'mean_vision_score': round(float(sub['vision_score'].mean()), 2),
                'mean_kill_participation': round(float(sub['kill_participation'].mean()), 4),
                'mean_kda': round(float(sub['kda'].mean()), 2),
                'mean_deaths': round(float(sub['deaths'].mean()), 2),
                'z_gpm_centroid': round(float(center[0]), 4),
                'z_dpm_champ_centroid': round(float(center[1]), 4),
                'z_vision_score_centroid': round(float(center[2]), 4),
                'z_kill_participation_centroid': round(float(center[3]), 4),
                'phase3_l2_distance': l2_map.get(cid, np.nan),
                'phase3_cosine_similarity': cos_map.get(cid, np.nan),
            }
        )
    segment_summary = pd.DataFrame(summary_rows).sort_values('win_rate_pct', ascending=False).reset_index(drop=True)

    region_patch = (
        valid.groupby(['region', 'patch', 'cluster_id', 'persona'], sort=False)
        .agg(n_rows=('win', 'size'), win_rate_pct=('win', lambda s: round(float(s.mean() * 100.0), 2)))
        .reset_index()
    )
    rp_totals = region_patch.groupby(['region', 'patch'])['n_rows'].transform('sum')
    region_patch['share_pct'] = (region_patch['n_rows'] * 100.0 / rp_totals).round(2)
    region_patch['_sort'] = region_patch['patch'].map(_patch_sort_key)
    region_patch = (
        region_patch.sort_values(['region', '_sort', 'cluster_id']).drop(columns=['_sort']).reset_index(drop=True)
    )

    role_profile = (
        valid.groupby(['region', 'role', 'cluster_id', 'persona'], sort=False)
        .agg(
            n_rows=('win', 'size'),
            win_rate_pct=('win', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_gpm=('gpm', lambda s: round(float(s.mean()), 1)),
            mean_dpm_champ=('dpm_champ', lambda s: round(float(s.mean()), 1)),
            mean_vision_score=('vision_score', lambda s: round(float(s.mean()), 2)),
            mean_kill_participation=('kill_participation', lambda s: round(float(s.mean()), 4)),
            mean_kda=('kda', lambda s: round(float(s.mean()), 2)),
            mean_deaths=('deaths', lambda s: round(float(s.mean()), 2)),
        )
        .reset_index()
    )
    rr_totals = role_profile.groupby(['region', 'role'])['n_rows'].transform('sum')
    role_profile['share_pct'] = (role_profile['n_rows'] * 100.0 / rr_totals).round(2)
    role_profile = role_profile.sort_values(
        ['region', 'role', 'win_rate_pct'], ascending=[True, True, False]
    ).reset_index(drop=True)

    consistency = _build_player_consistency(valid)
    return {
        'silhouette_by_k': silhouette_by_k,
        'valid_rows': int(len(valid)),
        'dropped_null_kp_rows': int(len(participants) - len(valid)),
        'segment_summary': segment_summary,
        'segment_region_patch': region_patch,
        'role_behavior_profile': role_profile,
        'player_consistency': consistency,
    }


def _build_player_consistency(segmented: pd.DataFrame) -> pd.DataFrame:
    """Measure within-player cluster persistence across consecutive observed matches."""
    ordered = segmented[['region', 'puuid_hash', 'start_utc', 'game_id', 'role', 'cluster_id']].sort_values(
        ['region', 'puuid_hash', 'start_utc', 'game_id']
    )
    game_counts = ordered.groupby(['region', 'puuid_hash'])['game_id'].transform('size')
    ordered['player_games'] = game_counts

    prev_region = ordered['region'].shift(1)
    prev_player = ordered['puuid_hash'].shift(1)
    prev_cluster = ordered['cluster_id'].shift(1)
    prev_role = ordered['role'].shift(1)
    same_player = (ordered['region'] == prev_region) & (ordered['puuid_hash'] == prev_player)

    transitions = ordered[same_player].copy()
    transitions['same_cluster'] = transitions['cluster_id'] == prev_cluster[same_player]
    transitions['same_role'] = transitions['role'] == prev_role[same_player]

    rows = []
    for region in sorted(ordered['region'].unique()):
        reg_all = ordered[ordered['region'] == region]
        reg_tr = transitions[transitions['region'] == region]
        for min_games in CONSISTENCY_MIN_GAMES_THRESHOLDS:
            sub_all = reg_all[reg_all['player_games'] >= min_games]
            sub_tr = reg_tr[reg_tr['player_games'] >= min_games]
            if sub_all.empty or sub_tr.empty:
                continue
            per_player = (
                sub_all.groupby('puuid_hash')['cluster_id']
                .value_counts()
                .groupby(level=0)
                .agg(max_count='max', total='sum')
            )
            dominant_share = float((per_player['max_count'] / per_player['total']).mean() * 100.0)
            same_role_tr = sub_tr[sub_tr['same_role']]
            diff_role_tr = sub_tr[~sub_tr['same_role']]
            rows.append(
                {
                    'region': region,
                    'min_games_threshold': min_games,
                    'players': int(len(per_player)),
                    'participations': int(len(sub_all)),
                    'consecutive_pairs': int(len(sub_tr)),
                    'dominant_cluster_share_pct': round(dominant_share, 2),
                    'adjacent_same_cluster_pct': round(float(sub_tr['same_cluster'].mean() * 100.0), 2),
                    'adjacent_same_role_same_cluster_pct': round(float(same_role_tr['same_cluster'].mean() * 100.0), 2)
                    if len(same_role_tr)
                    else np.nan,
                    'adjacent_diff_role_same_cluster_pct': round(float(diff_role_tr['same_cluster'].mean() * 100.0), 2)
                    if len(diff_role_tr)
                    else np.nan,
                    'same_role_pair_share_pct': round(float(sub_tr['same_role'].mean() * 100.0), 2),
                }
            )
    return pd.DataFrame(rows)


def run_analysis(
    run_dir: Path,
    out_dir: Path,
    *,
    historic_centroids_path: Path | None = HISTORIC_CENTROIDS_PATH,
) -> dict[str, Any]:
    """Run all extended Phase 2/3 backfill analyses and export CSV summaries."""
    out_dir.mkdir(parents=True, exist_ok=True)
    participants = pd.read_parquet(run_dir / 'participants.parquet')
    champion_patch = pd.read_parquet(run_dir / 'champion_patch.parquet')
    patch_health = pd.read_csv(run_dir / 'patch_health.csv', dtype={'patch': str, 'region': str})
    historic_centroids = (
        pd.read_csv(historic_centroids_path)
        if historic_centroids_path is not None and historic_centroids_path.is_file()
        else None
    )

    tempo = build_patch_region_tempo(patch_health)
    diversity = build_diversity_by_role(champion_patch)
    region_gap = build_champion_region_gap(champion_patch)
    sensitivity = build_repeat_player_sensitivity(participants)
    seg = run_behavioral_segmentation(participants, historic_centroids)

    outputs = {
        'backfill_patch_region_tempo.csv': tempo,
        'backfill_diversity_by_role.csv': diversity,
        'backfill_champion_region_gap.csv': region_gap,
        'backfill_repeat_sensitivity.csv': sensitivity,
        'backfill_segment_summary.csv': seg['segment_summary'],
        'backfill_segment_region_patch.csv': seg['segment_region_patch'],
        'backfill_role_behavior_profile.csv': seg['role_behavior_profile'],
        'backfill_player_consistency.csv': seg['player_consistency'],
    }
    for filename, frame in outputs.items():
        frame.to_csv(out_dir / filename, index=False, encoding='utf-8-sig')

    pr_sig = int(region_gap['pr_fdr_significant'].sum()) if not region_gap.empty else 0
    wr_sig = int(region_gap['wr_fdr_significant'].sum()) if not region_gap.empty else 0
    return {
        'run_dir': str(run_dir),
        'participants_rows': int(len(participants)),
        'paired_patches': int(len(tempo)),
        'paired_champion_positions': int(len(region_gap)),
        'fdr_significant_pick_rate_gaps': pr_sig,
        'fdr_significant_win_rate_gaps': wr_sig,
        'silhouette_by_k': seg['silhouette_by_k'],
        'dropped_null_kp_rows': seg['dropped_null_kp_rows'],
        'exported_files': sorted(outputs.keys()),
    }


def latest_published_run(work_dir: Path) -> Path:
    """Resolve the latest published backfill run directory from the SQLite registry."""
    work = work_dir.resolve()
    registry = work / 'registry.sqlite'
    if not registry.is_file():
        raise FileNotFoundError(f'No backfill pipeline registry found in {work}')
    with closing(sqlite3.connect(registry)) as con:
        row = con.execute('SELECT run_dir FROM publications ORDER BY batch_date DESC LIMIT 1').fetchone()
    if row is None:
        raise FileNotFoundError(f'No published backfill pipeline run found in {work}')
    return work / str(row[0])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-dir', type=Path, default=DEFAULT_WORK_DIR)
    parser.add_argument('--out-dir', type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    run_dir = latest_published_run(args.work_dir)
    summary = run_analysis(run_dir, args.out_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
