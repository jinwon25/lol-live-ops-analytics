"""Two-tier outcome-neutral probabilistic segmentation (v2) for the 97k EUN/KR backfill.

Addresses structural limitations found in Phase 3 (`src/segment.py`):
1. Removes outcome bias, duration confounding, and Season 15->16 scale drift using
   team-relative share features normalized within (region, patch, role).
2. Replaces spherical hard K-means with full-covariance Gaussian Mixture Models (GMM)
   providing soft membership probabilities and explicit hybrid match/player labeling.
3. Aligns match-level states (Tier 1) and multi-game player profiles (Tier 2, >=5 games)
   onto the same 4 intuitive archetypes with actionable coaching diagnostics.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.mixture import GaussianMixture

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.analyze_backfill import DEFAULT_OUT_DIR, DEFAULT_WORK_DIR, latest_published_run  # noqa: E402
from src.segment import FEATURES as V1_FEATURES  # noqa: E402
from src.segment import RNG, role_internal_z  # noqa: E402

DEFAULT_SERVICE_REF_PATH = ROOT / 'service/data/style_reference_v2.json'

SHARE_FEATURES = [
    'gold_share',
    'dmg_share',
    'dmg_taken_share',
    'vision_share',
    'kill_participation',
]
Z_SHARE_COLUMNS = [f'z_{col}' for col in SHARE_FEATURES]

Z_CLIP_BOUND = 3.5
DEFAULT_N_CLUSTERS = 4
BENCHMARK_K_RANGE = range(3, 7)
BENCHMARK_SAMPLE_SIZE = 10000
MATCH_GMM_FIT_SAMPLE_SIZE = 100000
GMM_N_INIT = 3
PLAYER_GMM_N_INIT = 5
KMEANS_N_INIT = 10
HYBRID_CONFIDENCE_THRESHOLD = 0.65
MIN_PLAYER_GAMES = 5
SPLIT_HALF_MIN_GAMES = 6

# Diagnostic trigger thresholds for actionable improvement points.
TRIGGER_HIGH_GOLD_Z = 0.5
TRIGGER_DMG_CONVERSION_DEFICIT = -0.02
TRIGGER_EXCESS_DEATH_SHARE = 0.25
TRIGGER_LOW_KP_Z = -1.0
TRIGGER_LOW_VISION_Z = -0.8

ARCHETYPE_SPECS: dict[str, dict[str, str]] = {
    '팀 캐리형': {
        'code': 'carry_engine',
        'summary': '골드와 딜을 가장 많이 책임지며 팀을 이끄는 타입',
        'strength': '먹은 골드를 팀 내 가장 높은 딜로 잘 바꾸고 교전을 이끕니다.',
        'watchout': '내가 한 번 끊기면 팀 딜이 크게 비는데, 시야 기여는 평균보다 낮은 편입니다.',
        'primary_action': '한타 전에 미니맵에서 나를 노릴 상대 챔피언 위치부터 확인하고 들어가세요.',
    },
    '앞선 교전형': {
        'code': 'frontline_brawler',
        'summary': '앞에서 먼저 싸움을 열고 피해를 대신 받아 주는 타입',
        'strength': '팀 대신 맞아가며 싸움 각을 여는 적극성이 좋습니다.',
        'watchout': '4개 유형 중 팀 내 데스 비중이 가장 높고 시야는 가장 낮아, 혼자 먼저 들어가 끊기기 쉽습니다.',
        'primary_action': '싸움을 걸기 직전 미니맵에서 가장 가까운 아군 2명이 바로 합류할 수 있는지 먼저 보세요.',
    },
    '시야 운영형': {
        'code': 'vision_control',
        'summary': '시야를 넓게 잡고 불필요한 데스를 줄이며 안정적으로 굴리는 타입',
        'strength': '와드와 위치 선정 덕분에 억울하게 끊기는 데스가 적습니다.',
        'watchout': '안전하게 플레이하다 중요한 용·전령 싸움에 한 발 늦게 합류할 수 있습니다.',
        'primary_action': '드래곤·전령 나오기 45초 전에 시야를 먼저 잡고, 아군과 같이 첫 싸움에 붙어 보세요.',
    },
    '팀 보조형': {
        'code': 'low_econ_support',
        'summary': '자원 욕심은 적고 뒤에서 조용히 팀을 돕는 타입',
        'strength': '아군에게 자원을 양보하고 무리한 싸움을 피해 후반까지 버티는 편입니다.',
        'watchout': '초반 파밍과 싸움 참여가 같이 줄어들어 팀에서 존재감이 약해지는 판이 잦습니다.',
        'primary_action': '첫 10분 미니언 손실을 줄이고, 아군 정글·오브젝트 첫 싸움에 먼저 합류해 보세요.',
    },
}


def prepare_team_share_frame(participants: pd.DataFrame) -> pd.DataFrame:
    """Compute team-relative shares, post-hoc diagnostics, and (region, patch, role) z-scores."""
    frame = participants.copy()
    share_pairs = [
        ('gold_earned', 'gold_share'),
        ('dmg_to_champ', 'dmg_share'),
        ('dmg_taken', 'dmg_taken_share'),
        ('vision_score', 'vision_share'),
    ]
    team_keys = ['region', 'game_id', 'team_side']
    for raw_col, share_col in share_pairs:
        team_total = frame.groupby(team_keys, sort=False)[raw_col].transform('sum')
        frame[share_col] = np.where(team_total > 0, frame[raw_col] / team_total, np.nan)

    team_deaths = frame.groupby(team_keys, sort=False)['deaths'].transform('sum')
    frame['death_share'] = np.where(team_deaths > 0, frame['deaths'] / team_deaths, np.nan)
    frame['dmg_gold_gap'] = frame['dmg_share'] - frame['gold_share']
    frame['season'] = frame['patch'].astype(str).str.split('.').str[0]

    valid = frame.dropna(subset=SHARE_FEATURES).copy().reset_index(drop=True)
    group_keys = ['region', 'patch', 'role']
    for feature in SHARE_FEATURES:
        grouped = valid.groupby(group_keys, sort=False)[feature]
        mean = grouped.transform('mean')
        std = grouped.transform('std').replace(0, np.nan)
        valid[f'z_{feature}'] = ((valid[feature] - mean) / std).fillna(0.0).clip(-Z_CLIP_BOUND, Z_CLIP_BOUND)
    return valid


def assign_style_labels(centers_df: pd.DataFrame) -> dict[int, str]:
    """Deterministically map 4 cluster centroids onto the 4 intuitive archetype names."""
    if len(centers_df) != DEFAULT_N_CLUSTERS:
        return {int(cid): f'cluster_{cid}' for cid in centers_df.index}

    remaining = list(centers_df.index)
    assigned: dict[int, str] = {}

    carry_id = max(
        remaining, key=lambda cid: float(centers_df.loc[cid, 'z_gold_share'] + centers_df.loc[cid, 'z_dmg_share'])
    )
    assigned[int(carry_id)] = '팀 캐리형'
    remaining.remove(carry_id)

    low_econ_id = min(
        remaining, key=lambda cid: float(centers_df.loc[cid, 'z_gold_share'] + centers_df.loc[cid, 'z_dmg_share'])
    )
    assigned[int(low_econ_id)] = '팀 보조형'
    remaining.remove(low_econ_id)

    vision_id = max(
        remaining,
        key=lambda cid: float(centers_df.loc[cid, 'z_vision_share'] - centers_df.loc[cid, 'z_dmg_taken_share']),
    )
    assigned[int(vision_id)] = '시야 운영형'
    remaining.remove(vision_id)

    assigned[int(remaining[0])] = '앞선 교전형'
    return assigned


def _season_tvd(seasons: pd.Series, labels: np.ndarray) -> float:
    """Compute Total Variation Distance (in percentage points) between Season 15 and Season 16 distributions."""
    mask = seasons.isin(['15', '16'])
    if not mask.any():
        return float('nan')
    table = pd.crosstab(seasons[mask], labels[mask], normalize='index') * 100.0
    if '15' not in table.index or '16' not in table.index:
        return float('nan')
    return round(float(0.5 * (table.loc['15'] - table.loc['16']).abs().sum()), 2)


def _win_rate_spread_pp(win: pd.Series, labels: np.ndarray) -> tuple[float, float]:
    rates = win.groupby(labels).mean() * 100.0
    return round(float(rates.max() - rates.min()), 2), round(float(rates.std(ddof=0)), 2)


def _max_duration_corr(frame: pd.DataFrame, cols: list[str]) -> float:
    corrs = [abs(float(frame[col].corr(frame['duration_sec']))) for col in cols]
    return round(max(corrs), 4)


def run_v1_vs_v2_benchmark(
    participants: pd.DataFrame,
    prepared: pd.DataFrame,
    *,
    seed: int = RNG,
) -> pd.DataFrame:
    """Quantitatively compare Phase 3 v1 features against v2 team-share K-means and GMM models."""
    rows: list[dict[str, Any]] = []
    rng = np.random.default_rng(seed)

    # Baseline v1: Phase 3 absolute process 4 features + global role-z + KMeans K=4.
    v1_valid = participants.dropna(subset=V1_FEATURES).copy().reset_index(drop=True)
    v1_valid['season'] = v1_valid['patch'].astype(str).str.split('.').str[0]
    v1_z = role_internal_z(v1_valid, V1_FEATURES)
    v1_x = v1_z[[f'z_{f}' for f in V1_FEATURES]].to_numpy(dtype=float)
    v1_sample_idx = rng.choice(len(v1_valid), size=min(BENCHMARK_SAMPLE_SIZE, len(v1_valid)), replace=False)
    v1_km = KMeans(n_clusters=DEFAULT_N_CLUSTERS, n_init=KMEANS_N_INIT, random_state=seed).fit(v1_x[v1_sample_idx])
    v1_labels = v1_km.predict(v1_x)
    v1_wr_range, v1_wr_std = _win_rate_spread_pp(v1_valid['win'], v1_labels)
    rows.append(
        {
            'model_family': 'v1_phase3_abs4_kmeans',
            'n_clusters': DEFAULT_N_CLUSTERS,
            'feature_set': 'gpm,dpm_champ,vision_score,kp (role-z)',
            'silhouette_sample': round(float(silhouette_score(v1_x[v1_sample_idx], v1_labels[v1_sample_idx])), 4),
            'bic_sample': np.nan,
            'win_rate_range_pp': v1_wr_range,
            'win_rate_std_pp': v1_wr_std,
            'max_feature_duration_abs_corr': _max_duration_corr(v1_valid, V1_FEATURES),
            'season15_16_tvd_pp': _season_tvd(v1_valid['season'], v1_labels),
            'mean_max_prob': 1.0,
            'hybrid_share_pct': 0.0,
        }
    )

    # Candidate v2 models on team-share 5 features normalized within (region, patch, role).
    v2_x = prepared[Z_SHARE_COLUMNS].to_numpy(dtype=float)
    v2_sample_idx = rng.choice(len(prepared), size=min(BENCHMARK_SAMPLE_SIZE, len(prepared)), replace=False)
    v2_xs = v2_x[v2_sample_idx]
    v2_max_dur_corr = _max_duration_corr(prepared, SHARE_FEATURES)

    for k in BENCHMARK_K_RANGE:
        if k >= len(v2_xs):
            continue
        km = KMeans(n_clusters=k, n_init=KMEANS_N_INIT, random_state=seed).fit(v2_xs)
        km_labels = km.predict(v2_x)
        km_wr_range, km_wr_std = _win_rate_spread_pp(prepared['win'], km_labels)
        rows.append(
            {
                'model_family': 'v2_team_share5_kmeans',
                'n_clusters': k,
                'feature_set': 'gold,dmg,dmg_taken,vision share + kp (region*patch*role-z)',
                'silhouette_sample': round(float(silhouette_score(v2_xs, km_labels[v2_sample_idx])), 4),
                'bic_sample': np.nan,
                'win_rate_range_pp': km_wr_range,
                'win_rate_std_pp': km_wr_std,
                'max_feature_duration_abs_corr': v2_max_dur_corr,
                'season15_16_tvd_pp': _season_tvd(prepared['season'], km_labels),
                'mean_max_prob': 1.0,
                'hybrid_share_pct': 0.0,
            }
        )

        gmm = GaussianMixture(n_components=k, covariance_type='full', n_init=GMM_N_INIT, random_state=seed).fit(v2_xs)
        gmm_labels = gmm.predict(v2_x)
        gmm_probs = gmm.predict_proba(v2_xs).max(axis=1)
        gmm_wr_range, gmm_wr_std = _win_rate_spread_pp(prepared['win'], gmm_labels)
        rows.append(
            {
                'model_family': 'v2_team_share5_gmm_full',
                'n_clusters': k,
                'feature_set': 'gold,dmg,dmg_taken,vision share + kp (region*patch*role-z)',
                'silhouette_sample': round(float(silhouette_score(v2_xs, gmm_labels[v2_sample_idx])), 4),
                'bic_sample': round(float(gmm.bic(v2_xs)), 1),
                'win_rate_range_pp': gmm_wr_range,
                'win_rate_std_pp': gmm_wr_std,
                'max_feature_duration_abs_corr': v2_max_dur_corr,
                'season15_16_tvd_pp': _season_tvd(prepared['season'], gmm_labels),
                'mean_max_prob': round(float(gmm_probs.mean()), 4),
                'hybrid_share_pct': round(float((gmm_probs < HYBRID_CONFIDENCE_THRESHOLD).mean() * 100.0), 2),
            }
        )
    return pd.DataFrame(rows)


def _compute_coaching_triggers(frame: pd.DataFrame, group_col: str) -> pd.DataFrame:
    """Measure prevalence of concrete improvement triggers within each style group."""
    working = frame.copy()
    working['trigger_conversion_deficit'] = (working['z_gold_share'] >= TRIGGER_HIGH_GOLD_Z) & (
        working['dmg_gold_gap'] <= TRIGGER_DMG_CONVERSION_DEFICIT
    )
    working['trigger_excess_death_share'] = working['death_share'] >= TRIGGER_EXCESS_DEATH_SHARE
    working['trigger_combat_isolation'] = working['z_kill_participation'] <= TRIGGER_LOW_KP_Z
    working['trigger_vision_blindspot'] = working['z_vision_share'] <= TRIGGER_LOW_VISION_Z

    rows = []
    for style, group in working.groupby(group_col, sort=False):
        spec = ARCHETYPE_SPECS.get(str(style), {})
        rows.append(
            {
                'style': str(style),
                'n_rows': int(len(group)),
                'conversion_deficit_pct': round(float(group['trigger_conversion_deficit'].mean() * 100.0), 2),
                'excess_death_share_pct': round(float(group['trigger_excess_death_share'].mean() * 100.0), 2),
                'combat_isolation_pct': round(float(group['trigger_combat_isolation'].mean() * 100.0), 2),
                'vision_blindspot_pct': round(float(group['trigger_vision_blindspot'].mean() * 100.0), 2),
                'mean_dmg_gold_gap_pp': round(float(group['dmg_gold_gap'].mean() * 100.0), 2),
                'mean_death_share_pct': round(float(group['death_share'].mean() * 100.0), 2),
                'primary_watchout': spec.get('watchout', ''),
                'primary_action': spec.get('primary_action', ''),
            }
        )
    return pd.DataFrame(rows).sort_values('n_rows', ascending=False).reset_index(drop=True)


def fit_two_tier_gmm(
    prepared: pd.DataFrame,
    *,
    n_clusters: int = DEFAULT_N_CLUSTERS,
    min_player_games: int = MIN_PLAYER_GAMES,
    seed: int = RNG,
) -> dict[str, Any]:
    """Fit aligned Tier-1 (match-level) and Tier-2 (multi-game player-level) Soft GMM models."""
    rng = np.random.default_rng(seed)
    x_match = prepared[Z_SHARE_COLUMNS].to_numpy(dtype=float)
    fit_size = min(MATCH_GMM_FIT_SAMPLE_SIZE, len(prepared))
    fit_idx = rng.choice(len(prepared), size=fit_size, replace=False)

    match_gmm = GaussianMixture(
        n_components=n_clusters, covariance_type='full', n_init=GMM_N_INIT, random_state=seed
    ).fit(x_match[fit_idx])
    match_probs = match_gmm.predict_proba(x_match)
    match_labels = match_probs.argmax(axis=1)
    match_max_p = match_probs.max(axis=1)

    match_centers = pd.DataFrame(match_gmm.means_, columns=Z_SHARE_COLUMNS)
    match_label_map = assign_style_labels(match_centers)

    scored = prepared.copy()
    scored['cluster_id'] = match_labels
    scored['style'] = scored['cluster_id'].map(match_label_map)
    scored['max_prob'] = match_max_p
    scored['is_hybrid'] = scored['max_prob'] < HYBRID_CONFIDENCE_THRESHOLD

    total_rows = len(scored)
    eun_total = max(1, int((scored['region'] == 'EUN').sum()))
    kr_total = max(1, int((scored['region'] == 'KR').sum()))

    match_profile_rows = []
    for cid in range(n_clusters):
        sub = scored[scored['cluster_id'] == cid]
        eun_sub = sub[sub['region'] == 'EUN']
        kr_sub = sub[sub['region'] == 'KR']
        style_name = match_label_map[cid]
        spec = ARCHETYPE_SPECS.get(style_name, {})
        match_profile_rows.append(
            {
                'cluster_id': cid,
                'style': style_name,
                'code': spec.get('code', f'cluster_{cid}'),
                'n_rows': int(len(sub)),
                'share_pct': round(len(sub) * 100.0 / total_rows, 2),
                'eun_share_pct': round(len(eun_sub) * 100.0 / eun_total, 2),
                'kr_share_pct': round(len(kr_sub) * 100.0 / kr_total, 2),
                'win_rate_pct': round(float(sub['win'].mean() * 100.0), 2),
                'mean_duration_sec': round(float(sub['duration_sec'].mean()), 1),
                'mean_max_prob': round(float(sub['max_prob'].mean()), 4),
                'hybrid_share_pct': round(float(sub['is_hybrid'].mean() * 100.0), 2),
                'mean_gold_share_pct': round(float(sub['gold_share'].mean() * 100.0), 2),
                'mean_dmg_share_pct': round(float(sub['dmg_share'].mean() * 100.0), 2),
                'mean_dmg_taken_share_pct': round(float(sub['dmg_taken_share'].mean() * 100.0), 2),
                'mean_vision_share_pct': round(float(sub['vision_share'].mean() * 100.0), 2),
                'mean_kp_pct': round(float(sub['kill_participation'].mean() * 100.0), 2),
                'mean_dmg_gold_gap_pp': round(float(sub['dmg_gold_gap'].mean() * 100.0), 2),
                'mean_death_share_pct': round(float(sub['death_share'].mean() * 100.0), 2),
                'mean_deaths': round(float(sub['deaths'].mean()), 2),
                **{
                    f'{col}_centroid': round(float(match_gmm.means_[cid, idx]), 4)
                    for idx, col in enumerate(Z_SHARE_COLUMNS)
                },
            }
        )
    match_profiles = pd.DataFrame(match_profile_rows).sort_values('share_pct', ascending=False).reset_index(drop=True)

    role_matrix = (
        scored.groupby(['region', 'role', 'style'], sort=False)
        .agg(
            n_rows=('win', 'size'),
            win_rate_pct=('win', lambda s: round(float(s.mean() * 100.0), 2)),
            hybrid_share_pct=('is_hybrid', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_gold_share_pct=('gold_share', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_dmg_share_pct=('dmg_share', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_dmg_taken_share_pct=('dmg_taken_share', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_vision_share_pct=('vision_share', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_kp_pct=('kill_participation', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_dmg_gold_gap_pp=('dmg_gold_gap', lambda s: round(float(s.mean() * 100.0), 2)),
            mean_death_share_pct=('death_share', lambda s: round(float(s.mean() * 100.0), 2)),
        )
        .reset_index()
    )
    rr_totals = role_matrix.groupby(['region', 'role'])['n_rows'].transform('sum')
    role_matrix['share_pct'] = (role_matrix['n_rows'] * 100.0 / rr_totals).round(2)
    role_matrix = role_matrix.sort_values(['region', 'role', 'share_pct'], ascending=[True, True, False]).reset_index(
        drop=True
    )

    season_stability = (
        scored.groupby(['season', 'region', 'style'], sort=False)
        .agg(n_rows=('win', 'size'), win_rate_pct=('win', lambda s: round(float(s.mean() * 100.0), 2)))
        .reset_index()
    )
    sr_totals = season_stability.groupby(['season', 'region'])['n_rows'].transform('sum')
    season_stability['share_pct'] = (season_stability['n_rows'] * 100.0 / sr_totals).round(2)
    season_stability = season_stability.sort_values(['season', 'region', 'style']).reset_index(drop=True)

    coaching_triggers = _compute_coaching_triggers(scored, 'style')

    # Tier 2: Multi-game player-level profiles (>= min_player_games).
    ordered = scored.sort_values(['region', 'puuid_hash', 'start_utc', 'game_id'])
    ordered['player_games'] = ordered.groupby(['region', 'puuid_hash'])['game_id'].transform('size')
    multi = ordered[ordered['player_games'] >= min_player_games].copy()

    player_profiles = pd.DataFrame()
    split_half_summary: dict[str, Any] = {'eligible_players': 0}

    if len(multi) >= n_clusters:
        players = (
            multi.groupby(['region', 'puuid_hash'], sort=False)
            .agg(
                games=('game_id', 'size'),
                win_rate_pct=('win', lambda s: float(s.mean() * 100.0)),
                mean_deaths=('deaths', 'mean'),
                mean_death_share=('death_share', 'mean'),
                mean_dmg_gold_gap=('dmg_gold_gap', 'mean'),
                mean_match_style_entropy=(
                    'style',
                    lambda s: float(s.value_counts(normalize=True).iloc[0] * 100.0),
                ),
                **{col: (col, 'mean') for col in Z_SHARE_COLUMNS},
                **{f'{col}_std': (col, lambda s: float(s.std(ddof=0))) for col in Z_SHARE_COLUMNS},
            )
            .reset_index()
        )
        if len(players) >= n_clusters:
            x_player = players[Z_SHARE_COLUMNS].to_numpy(dtype=float)
            player_gmm = GaussianMixture(
                n_components=n_clusters, covariance_type='full', n_init=PLAYER_GMM_N_INIT, random_state=seed
            ).fit(x_player)
            p_probs = player_gmm.predict_proba(x_player)
            players['cluster_id'] = p_probs.argmax(axis=1)
            players['max_prob'] = p_probs.max(axis=1)
            players['is_hybrid'] = players['max_prob'] < HYBRID_CONFIDENCE_THRESHOLD

            player_centers = pd.DataFrame(player_gmm.means_, columns=Z_SHARE_COLUMNS)
            player_label_map = assign_style_labels(player_centers)
            players['style'] = players['cluster_id'].map(player_label_map)

            # Split-half test-retest stability on players with >= SPLIT_HALF_MIN_GAMES.
            p_split = ordered[ordered['player_games'] >= SPLIT_HALF_MIN_GAMES].copy()
            if not p_split.empty:
                p_split['rank_in_player'] = p_split.groupby(['region', 'puuid_hash']).cumcount()
                p_split['half'] = np.where(p_split['rank_in_player'] < (p_split['player_games'] // 2), 0, 1)
                halves = p_split.groupby(['region', 'puuid_hash', 'half'])[Z_SHARE_COLUMNS].mean().unstack('half')
                h0 = halves.xs(0, level='half', axis=1)[Z_SHARE_COLUMNS].to_numpy(dtype=float)
                h1 = halves.xs(1, level='half', axis=1)[Z_SHARE_COLUMNS].to_numpy(dtype=float)
                p0 = player_gmm.predict_proba(h0)
                p1 = player_gmm.predict_proba(h1)
                c0, c1 = p0.argmax(axis=1), p1.argmax(axis=1)
                confident_mask = (p0.max(axis=1) >= HYBRID_CONFIDENCE_THRESHOLD) & (
                    p1.max(axis=1) >= HYBRID_CONFIDENCE_THRESHOLD
                )
                split_half_summary = {
                    'eligible_players': int(len(halves)),
                    'all_agreement_pct': round(float((c0 == c1).mean() * 100.0), 2),
                    'confident_players': int(confident_mask.sum()),
                    'confident_agreement_pct': round(
                        float((c0[confident_mask] == c1[confident_mask]).mean() * 100.0), 2
                    )
                    if confident_mask.any()
                    else None,
                }

            p_total = len(players)
            p_eun = max(1, int((players['region'] == 'EUN').sum()))
            p_kr = max(1, int((players['region'] == 'KR').sum()))
            p_rows = []
            for cid in range(n_clusters):
                sub = players[players['cluster_id'] == cid]
                style_name = player_label_map[cid]
                spec = ARCHETYPE_SPECS.get(style_name, {})
                p_rows.append(
                    {
                        'cluster_id': cid,
                        'style': style_name,
                        'code': spec.get('code', f'cluster_{cid}'),
                        'n_players': int(len(sub)),
                        'share_pct': round(len(sub) * 100.0 / p_total, 2),
                        'eun_share_pct': round(int((sub['region'] == 'EUN').sum()) * 100.0 / p_eun, 2),
                        'kr_share_pct': round(int((sub['region'] == 'KR').sum()) * 100.0 / p_kr, 2),
                        'mean_games': round(float(sub['games'].mean()), 2),
                        'win_rate_pct': round(float(sub['win_rate_pct'].mean()), 2),
                        'mean_max_prob': round(float(sub['max_prob'].mean()), 4),
                        'hybrid_share_pct': round(float(sub['is_hybrid'].mean() * 100.0), 2),
                        'mean_dmg_gold_gap_pp': round(float(sub['mean_dmg_gold_gap'].mean() * 100.0), 2),
                        'mean_death_share_pct': round(float(sub['mean_death_share'].mean() * 100.0), 2),
                        'mean_deaths': round(float(sub['mean_deaths'].mean()), 2),
                        'mean_z_volatility': round(
                            float(sub[[f'{col}_std' for col in Z_SHARE_COLUMNS]].mean().mean()), 4
                        ),
                        **{
                            f'{col}_centroid': round(float(player_gmm.means_[cid, idx]), 4)
                            for idx, col in enumerate(Z_SHARE_COLUMNS)
                        },
                    }
                )
            player_profiles = pd.DataFrame(p_rows).sort_values('share_pct', ascending=False).reset_index(drop=True)
            service_reference = _build_service_reference_payload(scored, player_gmm, player_label_map)
        else:
            service_reference = None
    else:
        service_reference = None

    return {
        'match_profiles': match_profiles,
        'player_profiles': player_profiles,
        'role_matrix': role_matrix,
        'season_stability': season_stability,
        'coaching_triggers': coaching_triggers,
        'split_half_summary': split_half_summary,
        'tier1_hybrid_pct': round(float(scored['is_hybrid'].mean() * 100.0), 2),
        'tier2_players': int(player_profiles['n_players'].sum()) if not player_profiles.empty else 0,
        'service_reference': service_reference,
    }


def _build_service_reference_payload(
    prepared: pd.DataFrame,
    player_gmm: GaussianMixture,
    player_label_map: dict[int, str],
) -> dict[str, Any]:
    """Serialize PII-free KR role baselines and Tier-2 GMM parameters for lightweight service inference."""
    kr = prepared[prepared['region'] == 'KR']
    baseline_source = kr if not kr.empty else prepared
    latest_season = str(baseline_source['season'].max())
    season_rows = baseline_source[baseline_source['season'] == latest_season]
    if season_rows['role'].nunique() == 5 and len(season_rows) >= 500:
        baseline_frame = season_rows
        baseline_scope = f'KR 시즌 {latest_season} 백필 표본 ({baseline_frame["game_id"].nunique():,}경기)'
    else:
        baseline_frame = baseline_source
        baseline_scope = f'백필 전체 참고 표본 ({baseline_frame["game_id"].nunique():,}경기)'

    role_baselines: dict[str, dict[str, dict[str, float]]] = {}
    for role, group in baseline_frame.groupby('role', sort=True):
        role_baselines[str(role)] = {
            feature: {
                'mean': round(float(group[feature].mean()), 6),
                'std': round(float(group[feature].std(ddof=1)), 6),
            }
            for feature in SHARE_FEATURES
        }

    ordered_cids = sorted(player_label_map.keys())
    components = []
    for cid in ordered_cids:
        style_name = player_label_map[cid]
        spec = ARCHETYPE_SPECS.get(style_name, {})
        components.append(
            {
                'cluster_id': int(cid),
                'style': style_name,
                'code': spec.get('code', f'cluster_{cid}'),
                'weight': round(float(player_gmm.weights_[cid]), 6),
                'mean': [round(float(val), 6) for val in player_gmm.means_[cid]],
                'covariance': [[round(float(val), 6) for val in row] for row in player_gmm.covariances_[cid]],
            }
        )

    return {
        'version': 'segment-v2-kr',
        'features': list(SHARE_FEATURES),
        'z_clip_bound': Z_CLIP_BOUND,
        'hybrid_confidence_threshold': HYBRID_CONFIDENCE_THRESHOLD,
        'minimum_games': 3,
        'recommended_games': MIN_PLAYER_GAMES,
        'baseline_scope': baseline_scope,
        'training_players': int(
            prepared.groupby(['region', 'puuid_hash'])['game_id'].nunique().ge(MIN_PLAYER_GAMES).sum()
        ),
        'role_baselines': role_baselines,
        'components': components,
        'caveat': '경기 당시 티어가 없는 KR 백필 참고 분포 기준이며, 동티어 실력 점수나 승패 원인이 아닙니다.',
    }


def export_service_reference(
    run_dir: Path,
    output_path: Path = DEFAULT_SERVICE_REF_PATH,
    *,
    min_player_games: int = MIN_PLAYER_GAMES,
    seed: int = RNG,
) -> dict[str, Any]:
    """Fit Tier-2 player GMM on published backfill data and export lightweight JSON parameters."""
    participants = pd.read_parquet(run_dir / 'participants.parquet')
    prepared = prepare_team_share_frame(participants)
    ordered = prepared.sort_values(['region', 'puuid_hash', 'start_utc', 'game_id'])
    ordered['player_games'] = ordered.groupby(['region', 'puuid_hash'])['game_id'].transform('size')
    multi = ordered[ordered['player_games'] >= min_player_games]
    players = multi.groupby(['region', 'puuid_hash'], sort=False)[Z_SHARE_COLUMNS].mean().reset_index()
    x_player = players[Z_SHARE_COLUMNS].to_numpy(dtype=float)
    player_gmm = GaussianMixture(
        n_components=DEFAULT_N_CLUSTERS,
        covariance_type='full',
        n_init=PLAYER_GMM_N_INIT,
        random_state=seed,
    ).fit(x_player)
    centers = pd.DataFrame(player_gmm.means_, columns=Z_SHARE_COLUMNS)
    label_map = assign_style_labels(centers)
    payload = _build_service_reference_payload(prepared, player_gmm, label_map)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return payload


def build_coaching_feedback(
    style_probabilities: dict[str, float],
    *,
    dmg_gold_gap: float | None = None,
    death_share: float | None = None,
    z_kill_participation: float | None = None,
    z_vision_share: float | None = None,
    z_gold_share: float | None = None,
    confidence_threshold: float = HYBRID_CONFIDENCE_THRESHOLD,
) -> dict[str, Any]:
    """Translate soft GMM probabilities and diagnostic gaps into an intuitive user coaching card."""
    if not style_probabilities:
        raise ValueError('style_probabilities must contain at least one style score.')
    ranked = sorted(style_probabilities.items(), key=lambda item: item[1], reverse=True)
    primary_style, primary_prob = ranked[0]
    secondary_style, secondary_prob = ranked[1] if len(ranked) > 1 else (None, 0.0)
    is_hybrid = primary_prob < confidence_threshold and secondary_style is not None

    headline = (
        f'{primary_style} ({primary_prob * 100:.0f}%) + {secondary_style} ({secondary_prob * 100:.0f}%) 혼합'
        if is_hybrid
        else f'{primary_style} ({primary_prob * 100:.0f}%)'
    )
    spec = ARCHETYPE_SPECS.get(primary_style, {})

    improvements: list[str] = []
    if (
        z_gold_share is not None
        and dmg_gold_gap is not None
        and z_gold_share >= TRIGGER_HIGH_GOLD_Z
        and dmg_gold_gap <= TRIGGER_DMG_CONVERSION_DEFICIT
    ):
        improvements.append(
            f'팀에서 골드는 많이 먹었지만 딜 비중이 {abs(dmg_gold_gap) * 100:.1f}%p 덜 나왔습니다. 모은 골드를 중반 싸움에서 딜로 쓰는 타이밍을 돌아보세요.'
        )
    if death_share is not None and death_share >= TRIGGER_EXCESS_DEATH_SHARE:
        improvements.append(
            f'팀 전체 데스의 {death_share * 100:.1f}%가 집중됐습니다. 첫 데스 직전에 아군이 가까이 있었는지와 시야를 확인해 보세요.'
        )
    if z_kill_participation is not None and z_kill_participation <= TRIGGER_LOW_KP_Z:
        improvements.append(
            '같은 포지션 평균보다 싸움 참여율이 낮습니다. 첫 용·전령 30초 전에 합류하는 동선을 잡아 보세요.'
        )
    if z_vision_share is not None and z_vision_share <= TRIGGER_LOW_VISION_Z:
        improvements.append(
            '팀 안에서 시야 기여가 낮은 편입니다. 오브젝트 전에 강가나 삼거리에 와드 1개 먼저 박는 습관을 들여 보세요.'
        )
    if not improvements and spec.get('primary_action'):
        improvements.append(spec['primary_action'])

    return {
        'headline': headline,
        'is_hybrid': is_hybrid,
        'primary_style': primary_style,
        'primary_prob': round(primary_prob, 4),
        'secondary_style': secondary_style,
        'secondary_prob': round(secondary_prob, 4),
        'summary': spec.get('summary', ''),
        'strength': spec.get('strength', ''),
        'watchout': spec.get('watchout', ''),
        'improvements': improvements,
        'caveat': '경기 당시 티어가 없는 백필 참고 분포 기준이며, 내 티어 안에서의 실력 점수가 아닙니다.',
    }


def run_segment_v2(
    run_dir: Path,
    out_dir: Path,
    *,
    min_player_games: int = MIN_PLAYER_GAMES,
    seed: int = RNG,
    service_ref_path: Path | None = None,
) -> dict[str, Any]:
    """Execute v1-vs-v2 benchmark and two-tier GMM segmentation, writing PII-free CSVs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    participants = pd.read_parquet(run_dir / 'participants.parquet')
    prepared = prepare_team_share_frame(participants)
    benchmark = run_v1_vs_v2_benchmark(participants, prepared, seed=seed)
    two_tier = fit_two_tier_gmm(prepared, min_player_games=min_player_games, seed=seed)

    outputs = {
        'backfill_seg_v2_benchmark.csv': benchmark,
        'backfill_seg_v2_match_profiles.csv': two_tier['match_profiles'],
        'backfill_seg_v2_player_profiles.csv': two_tier['player_profiles'],
        'backfill_seg_v2_role_matrix.csv': two_tier['role_matrix'],
        'backfill_seg_v2_season_stability.csv': two_tier['season_stability'],
        'backfill_seg_v2_coaching_triggers.csv': two_tier['coaching_triggers'],
    }
    for filename, frame in outputs.items():
        frame.to_csv(out_dir / filename, index=False, encoding='utf-8-sig')

    if service_ref_path is not None and two_tier.get('service_reference') is not None:
        service_ref_path.parent.mkdir(parents=True, exist_ok=True)
        service_ref_path.write_text(
            json.dumps(two_tier['service_reference'], ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )

    return {
        'run_dir': str(run_dir),
        'valid_rows': int(len(prepared)),
        'dropped_rows': int(len(participants) - len(prepared)),
        'tier1_hybrid_pct': two_tier['tier1_hybrid_pct'],
        'tier2_players': two_tier['tier2_players'],
        'split_half_summary': two_tier['split_half_summary'],
        'exported_files': sorted(outputs.keys()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-dir', type=Path, default=DEFAULT_WORK_DIR)
    parser.add_argument('--out-dir', type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument('--service-ref', type=Path, default=DEFAULT_SERVICE_REF_PATH)
    parser.add_argument('--export-reference-only', action='store_true')
    parser.add_argument('--min-player-games', type=int, default=MIN_PLAYER_GAMES)
    args = parser.parse_args()

    run_dir = latest_published_run(args.work_dir)
    if args.export_reference_only:
        payload = export_service_reference(run_dir, args.service_ref, min_player_games=args.min_player_games)
        print(
            json.dumps(
                {
                    'version': payload['version'],
                    'baseline_scope': payload['baseline_scope'],
                    'training_players': payload['training_players'],
                    'output': str(args.service_ref),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    summary = run_segment_v2(
        run_dir,
        args.out_dir,
        min_player_games=args.min_player_games,
        service_ref_path=args.service_ref,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
