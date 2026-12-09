"""Lightweight runtime player-style classifier and coaching card builder (segment v2).

Consumes only normalized recent matches from RiotGateway and the PII-free KR reference
parameters in `service/data/style_reference_v2.json` without loading pandas or scikit-learn.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REFERENCE_PATH = ROOT / 'service/data/style_reference_v2.json'

# Diagnostic trigger thresholds aligned with src/segment_v2.py
TRIGGER_HIGH_GOLD_Z = 0.5
TRIGGER_DMG_CONVERSION_DEFICIT = -0.02
TRIGGER_EXCESS_DEATH_SHARE = 0.25
TRIGGER_LOW_KP_Z = -1.0
TRIGGER_LOW_VISION_Z = -0.8
MAX_IMPROVEMENT_ITEMS = 2

STYLE_COPY: dict[str, dict[str, str]] = {
    '팀 캐리형': {
        'summary': '골드와 딜을 가장 많이 책임지며 팀을 이끄는 스타일입니다.',
        'strength': '먹은 골드를 팀 내 가장 높은 딜로 잘 바꾸고 교전을 이끕니다.',
        'watchout': '내가 한 번 끊기면 팀 화력이 크게 비는데 시야 기여는 평균보다 낮은 편입니다.',
        'action': '한타 전에 미니맵에서 나를 노릴 상대 챔피언 위치부터 확인하고 들어가세요.',
    },
    '앞선 교전형': {
        'summary': '앞에서 먼저 싸움을 열고 피해를 대신 받아 주는 스타일입니다.',
        'strength': '팀 대신 맞아가며 싸움 각을 여는 적극성이 좋습니다.',
        'watchout': '네 유형 가운데 팀 내 데스 비중이 가장 높고 시야는 가장 낮아 혼자 먼저 들어가 끊기기 쉽습니다.',
        'action': '싸움을 걸기 직전 미니맵에서 가장 가까운 아군 2명이 바로 합류할 수 있는지 먼저 보세요.',
    },
    '시야 운영형': {
        'summary': '시야를 넓게 잡고 억울한 데스를 줄이며 안정적으로 굴리는 스타일입니다.',
        'strength': '와드와 위치 선정 덕분에 억울하게 끊기는 데스가 적습니다.',
        'watchout': '안전하게 플레이하다 중요한 용·전령 싸움에 한 발 늦게 합류하는 경우가 생깁니다.',
        'action': '드래곤·전령 나오기 45초 전에 시야를 먼저 잡고 아군과 같이 첫 싸움에 붙어 보세요.',
    },
    '팀 보조형': {
        'summary': '자원 욕심은 적고 뒤에서 차분하게 팀을 돕는 스타일입니다.',
        'strength': '아군에게 자원을 양보하고 무리한 싸움을 피해 후반까지 버티는 편입니다.',
        'watchout': '초반 파밍과 싸움 참여가 같이 줄어들어 팀에서 존재감이 약해지는 판이 잦습니다.',
        'action': '첫 10분 미니언 손실을 줄이고 아군 정글·오브젝트 첫 싸움에 먼저 합류해 보세요.',
    },
}

ROLE_LABELS: dict[str, str] = {
    'TOP': '탑',
    'JUNGLE': '정글',
    'MID': '미드',
    'BOT': '원딜',
    'SUPPORT': '서포터',
}

# Position-specific interpretation notes derived from KR 96,997-match role paradoxes.
ROLE_STYLE_CONTEXT: dict[tuple[str, str], dict[str, str]] = {
    ('SUPPORT', '팀 보조형'): {
        'note': '서포터 포지션에서는 팀 자원을 아군에게 양보하는 건강한 흐름입니다.',
        'action': '첫 드래곤 45초 전 강가 시야를 먼저 잡고 아군과 함께 싸움에 합류해 보세요.',
    },
    ('SUPPORT', '팀 캐리형'): {
        'note': '서포터가 팀 골드와 딜 비중을 크게 가져간 판이 많습니다. 아군 딜러 성장과 시야 우선순위를 함께 돌아보세요.',
        'action': '중반 라인 미니언과 킬을 딜러에게 넘기면서 오브젝트 시야 장악을 먼저 챙겨 보세요.',
    },
    ('BOT', '팀 보조형'): {
        'note': '원딜은 팀 딜 비중이 중요한 포지션입니다. 초반 CS와 중반 한타 딜 포지션을 우선 점검해 보세요.',
        'action': '원딜로 첫 10분 미니언 막타를 챙긴 뒤 첫 드래곤 싸움에서 끝까지 살아 딜을 넣어 보세요.',
    },
    ('JUNGLE', '시야 운영형'): {
        'note': '안정적인 시야와 생존은 강점이지만 정글은 첫 오브젝트나 교전을 여는 타이밍이 늦어지지 않도록 점검해 보세요.',
        'action': '첫 드래곤·전령 30초 전 아군 라인 주도권을 확인하고 먼저 합류 각을 열어 보세요.',
    },
    ('TOP', '시야 운영형'): {
        'note': '무리하지 않고 안정적으로 버티는 편이지만 탑은 한타 앞선 합류 타이밍을 놓치지 않는 게 중요합니다.',
        'action': '사이드 라인을 민 뒤 용·전령 30초 전 텔레포트나 도보 합류 각을 먼저 확인해 보세요.',
    },
}


@lru_cache(maxsize=2)
def load_style_reference(path: Path = DEFAULT_REFERENCE_PATH) -> dict[str, Any]:
    """Load and cache the lightweight KR GMM reference JSON."""
    return json.loads(path.read_text(encoding='utf-8'))


def _positive_ratio(numerator: Any, denominator: Any) -> float | None:
    if (
        isinstance(numerator, (int, float))
        and not isinstance(numerator, bool)
        and isinstance(denominator, (int, float))
        and not isinstance(denominator, bool)
        and math.isfinite(numerator)
        and math.isfinite(denominator)
        and numerator >= 0
        and denominator > 0
    ):
        return float(numerator) / float(denominator)
    return None


def _extract_match_shares(item: dict[str, Any]) -> dict[str, float] | None:
    """Extract team-relative share features and post-hoc diagnostics from a normalized match."""
    role = item.get('role')
    if role not in ROLE_LABELS:
        return None
    gold_share = _positive_ratio(item.get('gold'), item.get('team_gold'))
    dmg_share = _positive_ratio(item.get('damage'), item.get('team_damage'))
    dmg_taken_share = _positive_ratio(item.get('damage_taken'), item.get('team_damage_taken'))
    vision_share = _positive_ratio(item.get('vision'), item.get('team_vision'))
    kills = item.get('kills')
    assists = item.get('assists')
    if (
        not isinstance(kills, (int, float))
        or isinstance(kills, bool)
        or not isinstance(assists, (int, float))
        or isinstance(assists, bool)
    ):
        return None
    kp = _positive_ratio(kills + assists, item.get('team_kills'))
    if None in (gold_share, dmg_share, dmg_taken_share, vision_share, kp):
        return None
    assert (
        gold_share is not None
        and dmg_share is not None
        and dmg_taken_share is not None
        and vision_share is not None
        and kp is not None
    )
    death_share = _positive_ratio(item.get('deaths'), item.get('team_deaths'))
    return {
        'gold_share': gold_share,
        'dmg_share': dmg_share,
        'dmg_taken_share': dmg_taken_share,
        'vision_share': vision_share,
        'kill_participation': kp,
        'dmg_gold_gap': dmg_share - gold_share,
        'death_share': death_share if death_share is not None else float('nan'),
    }


def _gmm_posterior(vector: np.ndarray, components: list[dict[str, Any]]) -> dict[str, float]:
    """Compute full-covariance multivariate Gaussian mixture posterior probabilities."""
    dim = len(vector)
    log_probs: list[float] = []
    names: list[str] = []
    log_two_pi = math.log(2.0 * math.pi)
    for comp in components:
        mean = np.asarray(comp['mean'], dtype=float)
        cov = np.asarray(comp['covariance'], dtype=float)
        weight = max(float(comp['weight']), 1e-12)
        sign, logdet = np.linalg.slogdet(cov)
        if sign <= 0:
            raise ValueError(f'Non-positive-definite covariance matrix for {comp["style"]}')
        diff = vector - mean
        mahalanobis = float(diff @ np.linalg.solve(cov, diff))
        log_density = -0.5 * (dim * log_two_pi + logdet + mahalanobis)
        log_probs.append(math.log(weight) + log_density)
        names.append(str(comp['style']))

    max_log = max(log_probs)
    exp_vals = [math.exp(val - max_log) for val in log_probs]
    total = sum(exp_vals)
    return {name: val / total for name, val in zip(names, exp_vals, strict=True)}


def summarize_recent_style(
    items: list[dict[str, Any]],
    *,
    reference_path: Path = DEFAULT_REFERENCE_PATH,
) -> dict[str, Any]:
    """Classify recent KR solo matches into intuitive v2 archetypes with improvement suggestions."""
    if not reference_path.is_file():
        return {
            'available': False,
            'games_analyzed': 0,
            'minimum_games': 3,
            'reason': '참고 분포 파일을 확인할 수 없어 플레이 유형 안내를 생략했습니다.',
        }

    ref = load_style_reference(reference_path)
    min_games = int(ref.get('minimum_games', 3))
    clip_bound = float(ref.get('z_clip_bound', 3.5))
    threshold = float(ref.get('hybrid_confidence_threshold', 0.65))
    features: list[str] = list(ref['features'])
    role_baselines: dict[str, dict[str, dict[str, float]]] = ref['role_baselines']

    z_rows: list[list[float]] = []
    dmg_gold_gaps: list[float] = []
    death_shares: list[float] = []
    roles_seen: Counter[str] = Counter()

    for item in items:
        shares = _extract_match_shares(item)
        if shares is None:
            continue
        role = str(item['role'])
        baseline = role_baselines.get(role)
        if not baseline:
            continue
        z_vec: list[float] = []
        for feature in features:
            mean = float(baseline[feature]['mean'])
            std = float(baseline[feature]['std'])
            z_val = (shares[feature] - mean) / std if std > 0 else 0.0
            z_vec.append(max(-clip_bound, min(clip_bound, z_val)))
        z_rows.append(z_vec)
        dmg_gold_gaps.append(shares['dmg_gold_gap'])
        if math.isfinite(shares['death_share']):
            death_shares.append(shares['death_share'])
        roles_seen[role] += 1

    games_analyzed = len(z_rows)
    if games_analyzed < min_games:
        return {
            'available': False,
            'games_analyzed': games_analyzed,
            'minimum_games': min_games,
            'reason': f'팀 기록이 확인된 최근 {min_games}경기 이상이 모이면 평소 플레이 유형과 보완점을 안내합니다.',
        }

    mean_z = np.mean(np.asarray(z_rows, dtype=float), axis=0)
    z_by_feature = {feature: float(mean_z[idx]) for idx, feature in enumerate(features)}
    probs = _gmm_posterior(mean_z, ref['components'])
    ranked = sorted(probs.items(), key=lambda pair: pair[1], reverse=True)
    primary_style, primary_prob = ranked[0]
    secondary_style, secondary_prob = ranked[1] if len(ranked) > 1 else (None, 0.0)
    is_hybrid = primary_prob < threshold and secondary_style is not None

    headline = (
        f'{primary_style} ({primary_prob * 100:.0f}%) + {secondary_style} ({secondary_prob * 100:.0f}%) 혼합'
        if is_hybrid
        else f'{primary_style} ({primary_prob * 100:.0f}%)'
    )
    copy = STYLE_COPY.get(primary_style, {})
    primary_role = roles_seen.most_common(1)[0][0]
    role_ctx = ROLE_STYLE_CONTEXT.get((primary_role, primary_style))

    mean_dmg_gold_gap = float(np.mean(dmg_gold_gaps))
    mean_death_share = float(np.mean(death_shares)) if death_shares else None

    improvements: list[str] = []
    if z_by_feature['gold_share'] >= TRIGGER_HIGH_GOLD_Z and mean_dmg_gold_gap <= TRIGGER_DMG_CONVERSION_DEFICIT:
        improvements.append(
            f'팀에서 골드는 많이 먹었지만 딜 비중이 {abs(mean_dmg_gold_gap) * 100:.1f}%p 덜 나왔습니다. 모은 골드를 중반 싸움에서 딜로 쓰는 타이밍을 돌아보세요.'
        )
    if mean_death_share is not None and mean_death_share >= TRIGGER_EXCESS_DEATH_SHARE:
        improvements.append(
            f'팀 전체 데스의 {mean_death_share * 100:.1f}%가 집중됐습니다. 첫 데스 직전에 아군이 가까이 있었는지와 시야를 확인해 보세요.'
        )
    if z_by_feature['kill_participation'] <= TRIGGER_LOW_KP_Z:
        improvements.append(
            '같은 포지션 평균보다 싸움 참여율이 낮습니다. 첫 용·전령 30초 전에 합류하는 동선을 잡아 보세요.'
        )
    if z_by_feature['vision_share'] <= TRIGGER_LOW_VISION_Z:
        improvements.append(
            '팀 안에서 시야 기여가 낮은 편입니다. 오브젝트 전에 강가나 삼거리에 와드 1개 먼저 박는 습관을 들여 보세요.'
        )
    improvements = improvements[:MAX_IMPROVEMENT_ITEMS]

    recommended_action = (role_ctx['action'] if role_ctx else None) or copy.get('action', '')
    if not improvements and recommended_action:
        improvements.append(recommended_action)

    return {
        'available': True,
        'version': ref['version'],
        'games_analyzed': games_analyzed,
        'primary_role': primary_role,
        'primary_role_label': ROLE_LABELS[primary_role],
        'headline': headline,
        'is_hybrid': is_hybrid,
        'primary_style': primary_style,
        'primary_prob': round(primary_prob, 4),
        'secondary_style': secondary_style,
        'secondary_prob': round(secondary_prob, 4),
        'probabilities': [
            {'style': style_name, 'prob': round(prob, 4), 'pct': int(round(prob * 100))} for style_name, prob in ranked
        ],
        'summary': copy.get('summary', ''),
        'strength': copy.get('strength', ''),
        'watchout': copy.get('watchout', ''),
        'role_context': role_ctx['note'] if role_ctx else None,
        'improvements': improvements,
        'recommended_action': recommended_action,
        'diagnostics': {
            'dmg_gold_gap_pp': round(mean_dmg_gold_gap * 100.0, 1),
            'death_share_pct': round(mean_death_share * 100.0, 1) if mean_death_share is not None else None,
        },
        'baseline_scope': ref['baseline_scope'],
        'caveat': ref['caveat'],
    }
