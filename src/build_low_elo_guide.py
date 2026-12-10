"""Build the Iron-Gold specialized champion tier guide and role strategy playbook (v2).

Combines transparent, PII-free evidence sources published in this repository with established
LoL analytics and coaching frameworks:
1. 96,997-match EUN/KR backfill champion gap mart (`outputs/backfill_champion_region_gap.csv`, S16 22 patches)
2. 96,997-match KR v2 Soft GMM role matrix & coaching triggers (`outputs/backfill_seg_v2_*.csv`)
3. 47-patch KR vs EUN match tempo (`outputs/backfill_patch_region_tempo.csv`) + Zenodo gold-flow (`service/data/public_flow.json`)
4. Riot Data Dragon official static catalogue (`service/data/catalogue.json`, `info.difficulty`, `tags`, `info.attack/magic`)
   and current KR SILVER II seed meta (`service/data/current_meta.json`, live pick & ban rates)

External design references:
- Riot Games Champion Balance Framework (Average Play = Iron-Gold; ABR ban frustration scaling)
- Riot Blaustoise / Phreak Champion Mastery Curves (flat vs steep mastery curves in low elo)
- Lolalytics PBI (`(WR - AvgWR) * Pick / (100 - Ban)`) & Depth/Breadth anti-OTP filtering
- Coach Curtis / Broken By Concept (2-3 champion pool architecture, cognitive load, one-habit practice)
- Mobalytics GPI (Survivability, Income/Combat, Vision, Fighting pillars)

Important analytical boundary:
The 96,997-match backfill does not record match-time tier (`solo_tier = UNKNOWN`).
Therefore, outputs are explicitly labeled as an Iron-Gold champion-pool & strategy reference guide
(multi-patch KR stability + official execution floor + live SILVER II draft availability/presence),
never as pure match-time Iron-Gold tier win rates.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS_DIR = ROOT / 'outputs'
SERVICE_DATA_DIR = ROOT / 'service' / 'data'

ROLES: tuple[str, ...] = ('TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT')
ROLE_LABELS: dict[str, str] = {
    'TOP': '탑',
    'JUNGLE': '정글',
    'MID': '미드',
    'BOT': '원딜',
    'SUPPORT': '서포터',
}

# Eligibility & scoring constants (5-axis transparent model v2)
MIN_SEASON_PATCHES_FOR_WINDOW = 6
ROLLING_BACKFILL_WINDOW_PATCHES = 22
MIN_KR_GAMES_S16 = 200
MIN_PATCHES_S16 = 4
MIN_LIVE_GAMES_FOR_BAN_SIGNAL = 30
EB_PRIOR_GAMES = 200.0
LIVE_BLEND_PRIOR_GAMES = 400.0
LIVE_BLEND_MAX_WEIGHT = 0.50
NEUTRAL_DIFFICULTY = 5.0

WEIGHT_WIN_STABILITY = 0.35
WEIGHT_PATCH_CONSISTENCY = 0.22
WEIGHT_ACCESSIBILITY = 0.20
WEIGHT_DRAFT_AVAILABILITY = 0.13
WEIGHT_META_PRESENCE = 0.10

# Alternative weight profiles for sensitivity / rank-stability audit
SENSITIVITY_PROFILES: dict[str, dict[str, float]] = {
    'default_balanced': {
        'win': WEIGHT_WIN_STABILITY,
        'consistency': WEIGHT_PATCH_CONSISTENCY,
        'accessibility': WEIGHT_ACCESSIBILITY,
        'availability': WEIGHT_DRAFT_AVAILABILITY,
        'presence': WEIGHT_META_PRESENCE,
    },
    'win_heavy_50': {
        'win': 0.50,
        'consistency': 0.20,
        'accessibility': 0.12,
        'availability': 0.08,
        'presence': 0.10,
    },
    'accessibility_heavy_30': {
        'win': 0.30,
        'consistency': 0.20,
        'accessibility': 0.30,
        'availability': 0.12,
        'presence': 0.08,
    },
    'draft_safe_25': {
        'win': 0.32,
        'consistency': 0.18,
        'accessibility': 0.17,
        'availability': 0.25,
        'presence': 0.08,
    },
}

# Draft & trap thresholds
HIGH_BAN_THRESHOLD_PCT = 15.0
EXTREME_BAN_THRESHOLD_PCT = 25.0
BAN_SCALE_CAP_PCT = 45.0
TRAP_MIN_PICK_RATE_PCT = 3.0
TRAP_HIGH_DIFFICULTY = 7
TRAP_MIN_KR_PREF_PP = 1.0

# Role-specific strategy blueprints anchored to KR 97k v2 role paradoxes, KR tempo,
# Coach Curtis / Broken By Concept fundamentals, and Mobalytics GPI pillars.
ROLE_PLAYBOOK_TEMPLATES: dict[str, dict[str, Any]] = {
    'TOP': {
        'core_identity': '라인전을 버텨낸 뒤 한타 앞라인으로 합류해 사이드 이득을 팀 승리로 연결하는 포지션입니다.',
        'winning_rule': 'KR 96,997경기 집계에서 앞선 교전형(53.1%)과 팀 캐리형(53.1%) 승률이 높고 싸움을 피하는 시야 운영형(41.2%)은 11.9%p 낮습니다.',
        'failure_trap': '팀 전체 데스의 25% 이상을 혼자 내주거나 사이드에 고립돼 오브젝트 한타에 늦게 합류하는 경우가 가장 치명적입니다.',
        'deliberate_practice_habit': '10판 습관: 3분 30초 첫 바위게 타이밍에 강가 와드를 박고 전령·용 30초 전에 웨이브를 먼저 민 뒤 합류하기',
        'pool_advice': '주력 AD 브루저나 탱커 1개에 상대 AD 조합을 받아칠 AP 앞라인 1개(말파이트·모데카이저 등)를 더해 2–3챔프로 좁혀 보세요.',
        'phases': [
            {
                'phase': '0–10분 (초반 라인전)',
                'goal': '무리한 솔로 킬보다 CS와 경험치를 챙기면서 첫 귀환 타이밍을 안전하게 잡습니다.',
                'check': '상대 정글이 첫 바위게에 오는 3분 30초 직전에 강가 와드를 깔았는지 확인합니다.',
            },
            {
                'phase': '10–15분 (전령·포탑 방패)',
                'goal': '라인을 먼저 밀어 넣고 14분 포탑 방패가 사라지기 전에 유충·전령 싸움에 먼저 붙습니다.',
                'check': '전령이나 두 번째 용이 나오기 30초 전에 텔레포트나 걸어서 합류할 각을 미리 봅니다.',
            },
            {
                'phase': '15분+ (사이드·한타 합류)',
                'goal': '사이드 2차 포탑을 압박한 뒤 아군 2명 이상이 바로 붙을 수 있는 거리에서만 싸움을 엽니다.',
                'check': '먼저 들어가기 직전에 미니맵으로 아군 딜러 위치와 상대 CC기가 빠졌는지 확인합니다.',
            },
        ],
        'replay_question': '첫 데스나 첫 오브젝트 싸움 30초 전에 미니언을 밀고 먼저 합류할 수 있었는지 확인해 보세요.',
        'preferred_styles': ['앞선 교전형', '팀 캐리형'],
        'avoid_style': '시야 운영형',
    },
    'JUNGLE': {
        'core_identity': '경기 시간이 짧은 KR 솔로랭크(중앙값 28–29분)에서 초반 교전과 첫 오브젝트 흐름을 잡는 포지션입니다.',
        'winning_rule': '팀 캐리형(52.8%)·앞선 교전형(52.2%)·팀 보조형(52.1%)이 고르게 높은 반면 싸움을 피하는 시야 운영형은 39.4%로 13.4%p 낮습니다.',
        'failure_trap': '아군 라인이 밀리고 있는데 혼자 카정이나 오브젝트를 치다 끊기거나 반대로 정글 캠프만 돌다 초반 15분 싸움에 늦는 경우가 많습니다.',
        'deliberate_practice_habit': '10판 습관: 갱킹이나 오브젝트에 들어가기 10초 전에 옆 라이너 2명의 체력과 미니언 위치를 미니맵으로 먼저 확인하기',
        'pool_advice': '밴률이 높고 승률이 낮은 리 신(밴 39.2%·승률 49.0%) 대신 밴 부담이 적고 익히기 쉬운 이니시 브루저 2개와 AP·탱커 1개로 좁혀 보세요.',
        'phases': [
            {
                'phase': '0–10분 (초반 동선·첫 오브젝트)',
                'goal': '첫 바위게·유충·드래곤 가운데 아군 라인이 밀고 있는 쪽 오브젝트 하나를 확실히 챙깁니다.',
                'check': '갱킹이나 오브젝트에 들어가기 직전에 옆 라이너의 체력과 미니언 위치를 먼저 확인합니다.',
            },
            {
                'phase': '10–15분 (전령·스노우볼)',
                'goal': '전령으로 첫 포탑 방패를 뜯거나 미드·바텀 시야를 잡아 11분 무렵 2,000G 이상 격차를 만듭니다.',
                'check': '오브젝트가 나오기 30초 전부터 강타를 아껴 두고 제어 와드 1개를 늘 챙깁니다.',
            },
            {
                'phase': '15분+ (한타 개시·바론 운영)',
                'goal': '앞라인에서 피해를 받아주며(팀 피해 감당 약 27%) 아군과 함께 먼저 싸움을 열고 시야를 끊어줍니다.',
                'check': '오브젝트 45초 전에 강가 시야를 먼저 잡고 아군 2명 이상이 모였을 때 들어갑니다.',
            },
        ],
        'replay_question': '첫 드래곤과 전령 30초 전에 옆 라인 주도권을 확인하고 동선을 짰는지 돌아보세요.',
        'preferred_styles': ['앞선 교전형', '팀 캐리형'],
        'avoid_style': '시야 운영형',
    },
    'MID': {
        'core_identity': '맵 한가운데 주도권을 바탕으로 정글 합류와 중반 화력을 함께 챙기는 포지션입니다.',
        'winning_rule': '네 유형 사이의 승률 차이가 3.8%p로 가장 작고 무리한 솔로 플레이를 줄인 팀 보조형(51.7%)과 팀 캐리형(50.0%)이 안정적입니다.',
        'failure_trap': 'KR에서 인기가 높지만 손이 많이 가는 근접·암살 픽(요네 47.5%·사일러스 48.8%·아칼리 49.2%)으로 초반에 무리하다 성장 격차가 벌어지는 경우가 잦습니다.',
        'deliberate_practice_habit': '10판 습관: 미니언을 먼저 민 뒤에만 강가 시야나 정글 합류로 움직이고 시야 없는 부시에는 혼자 들어가지 않기',
        'pool_advice': '라인 정리가 편한 메이지 1개를 주력 선픽으로 두고 근접이나 로밍을 받아칠 카드 1–2개를 보태면 챔피언 숙련 부담이 확 줄어듭니다.',
        'phases': [
            {
                'phase': '0–10분 (미드 주도권·생존)',
                'goal': '미니언을 빠르게 정리해 1차 포탑을 지키면서 정글 바위게·유충 싸움에 한 발 먼저 합류합니다.',
                'check': '한쪽 강가에 와드를 박아 두고 시야가 밝은 쪽으로 붙어서 라인전을 합니다.',
            },
            {
                'phase': '10–15분 (강가 합류·로밍)',
                'goal': '미드 웨이브를 먼저 밀어 둔 뒤 바텀·탑 교전이나 오브젝트 싸움에 붙어 인원수 우위를 만듭니다.',
                'check': '로밍을 떠나기 전에 대포 미니언을 놓치지 않는지와 상대 미드 위치 핑을 찍었는지 살핍니다.',
            },
            {
                'phase': '15분+ (사이드 관리·한타 화력)',
                'goal': '사이드 파밍으로 성장을 이어가며(팀 골드 대비 딜 비중 +3–6%p) 주요 한타에 먼저 자리 잡습니다.',
                'check': '한타 전에 상대 핵심 CC기 사거리 밖을 유지하면서 앞라인부터 스킬을 넣습니다.',
            },
        ],
        'replay_question': '초반 정글 싸움이나 10–15분 강가 교전에서 미니언을 먼저 밀고 움직였는지 확인해 보세요.',
        'preferred_styles': ['팀 캐리형', '팀 보조형'],
        'avoid_style': '시야 운영형',
    },
    'BOT': {
        'core_identity': '꾸준히 CS를 먹고 한타에서 끝까지 살아남아 팀에서 가장 큰 피해를 넣는 포지션입니다.',
        'winning_rule': 'KR 원딜은 팀 캐리형 승률이 58.0%(딜−골드 격차 +5.8%p)로 압도적이며 존재감이 약해지는 팀 보조형(46.9%)보다 11.1%p 높습니다.',
        'failure_trap': 'KR 픽률 1위 이즈리얼(픽률 11.2%·승률 46.4%)처럼 논타겟 적중 부담이 크거나 한타 시작과 동시에 먼저 끊겨 딜을 못 넣는 경우가 많습니다.',
        'deliberate_practice_habit': '10판 습관: 15분 전 불필요한 데스를 1번 이하로 줄이고 한타 전에 나를 노리는 상대 1명 위치를 미니맵으로 먼저 확인하기',
        'pool_advice': '밴 부담이 적고 한타 기여가 안정적인 원딜 2개(애쉬·미스 포츈 등)를 주력으로 두고 후반 캐리형 1개(징크스·진 등)를 상황에 맞게 꺼내 보세요.',
        'phases': [
            {
                'phase': '0–10분 (막타·라인전 생존)',
                'goal': '무리한 2:2 올인보다 10분 CS를 안정적으로 챙겨 첫 코어 아이템 타이밍을 앞당깁니다.',
                'check': '선 2레벨 타이밍(두 번째 웨이브 근거리 3마리)과 3분 30초 정글 갱킹을 미리 대비합니다.',
            },
            {
                'phase': '10–15분 (미드 스왑·첫 드래곤)',
                'goal': '바텀 1차 포탑을 밀거나 밀린 뒤에는 미드로 올라가 오브젝트 합류 거리를 줄입니다.',
                'check': '드래곤 싸움에서는 상대 암살자나 브루저가 맵에 보일 때까지 무리하게 앞으로 나가지 않습니다.',
            },
            {
                'phase': '15분+ (한타 생존·오브젝트 딜)',
                'goal': '끝까지 살아남아 가까운 상대부터 안전하게 때리며 팀 피해 비중 30% 이상을 채웁니다.',
                'check': '사이드에서 혼자 파밍하다 끊겨 바론이나 용 주도권을 넘겨주지 않았는지 돌아봅니다.',
            },
        ],
        'replay_question': '초반 15분 동안 억울한 데스 없이 CS를 챙겼고 한타에서 나를 노리는 상대 위치부터 봤는지 확인해 보세요.',
        'preferred_styles': ['팀 캐리형', '앞선 교전형'],
        'avoid_style': '팀 보조형',
    },
    'SUPPORT': {
        'core_identity': '골드를 아군 딜러에게 양보하고 시야(팀 시야 43% 이상)와 확실한 CC·보호로 한타를 돕는 포지션입니다.',
        'winning_rule': 'KR 서포터는 팀 보조형 승률이 54.0%로 가장 높고 팀 골드와 딜을 지나치게 가져간 팀 캐리형(40.4%)보다 13.6%p 높습니다.',
        'failure_trap': '시야가 없는 곳에 혼자 깊숙이 와드를 박다 끊기거나 라인 미니언과 킬을 딜러와 나눠 먹어 후반 화력이 떨어지는 경우가 많습니다.',
        'deliberate_practice_habit': '10판 습관: 드래곤·전령이 나오기 45초 전에 아군 1명과 같이 움직여 강가 시야 2곳을 먼저 잡기',
        'pool_advice': 'KR 실버에서는 모르가나(밴 31.8%)와 블리츠크랭크(밴 29.0%)가 자주 밴됩니다. 밴 부담이 적은 수비·이니시 서포터(브라움·레오나 등) 1개를 주력으로 넣어 두세요.',
        'phases': [
            {
                'phase': '0–10분 (선 2레벨·바텀 구도)',
                'goal': '원딜과 호흡을 맞춰 선 2레벨을 함께 노리고 첫 귀환 때 제어 와드와 렌즈를 준비합니다.',
                'check': '원딜이 집에 갈 때 남는 시간으로 미드나 강가에 짧은 시야를 깔고 함께 복귀합니다.',
            },
            {
                'phase': '10–15분 (오브젝트 45초 전 시야)',
                'goal': '드래곤이나 전령이 나오기 45초 전에 강가와 상대 정글 입구 2곳에 먼저 시야를 잡습니다.',
                'check': '어두운 부시에 혼자 들어가지 말고 아군 정글과 같이 움직이며 와드를 박습니다.',
            },
            {
                'phase': '15분+ (딜러 보호·확정 CC)',
                'goal': '팀 골드 비중을 약 14% 선으로 낮게 유지하면서 아군 핵심 딜러를 지키거나 확실한 이니시를 엽니다.',
                'check': '한타에서 잘 큰 아군 딜러 옆을 지켰는지와 상대 진입을 끊을 스킬을 아껴 뒀는지 확인합니다.',
            },
        ],
        'replay_question': '드래곤과 전령 45초 전에 아군과 함께 강가 시야를 먼저 잡고 들어갔는지 돌아보세요.',
        'preferred_styles': ['팀 보조형', '시야 운영형'],
        'avoid_style': '팀 캐리형',
    },
}


def wilson_interval(wins: int, games: int, z: float = 1.96) -> tuple[float, float]:
    """Return 95% Wilson score interval in percentage (0-100)."""
    if games <= 0:
        return (0.0, 0.0)
    p = wins / games
    denom = 1.0 + (z * z) / games
    center = (p + (z * z) / (2.0 * games)) / denom
    spread = z * math.sqrt((p * (1.0 - p)) / games + (z * z) / (4.0 * games * games)) / denom
    return (round(max(0.0, (center - spread) * 100.0), 2), round(min(100.0, (center + spread) * 100.0), 2))


def empirical_bayes_wr(wins: int, games: int, prior_games: float = EB_PRIOR_GAMES) -> float:
    """Return Empirical Bayes win rate shrunk toward 50% prior (in percentage)."""
    if games <= 0:
        return 50.0
    return round(((wins + 0.5 * prior_games) / (games + prior_games)) * 100.0, 2)


def spearman_rank_corr(xs: list[float], ys: list[float]) -> float:
    """Compute Spearman rank correlation in pure Python (handles ties via average rank)."""
    n = len(xs)
    if n < 2 or len(ys) != n:
        return 0.0

    def _ranks(vals: list[float]) -> list[float]:
        indexed = sorted(enumerate(vals), key=lambda pair: pair[1])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
                j += 1
            avg_rank = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                ranks[indexed[k][0]] = avg_rank
            i = j + 1
        return ranks

    rx = _ranks(xs)
    ry = _ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    den_x = math.sqrt(sum((a - mx) ** 2 for a in rx))
    den_y = math.sqrt(sum((b - my) ** 2 for b in ry))
    if den_x == 0.0 or den_y == 0.0:
        return 0.0
    return round(num / (den_x * den_y), 4)


def infer_damage_profile(champ_meta: dict[str, Any]) -> str:
    """Infer primary damage/utility profile (AP / AD / 혼합·탱크) from Data Dragon info & tags."""
    info = champ_meta.get('info', {})
    tags = set(champ_meta.get('tags', []))
    attack = int(info.get('attack', 0))
    magic = int(info.get('magic', 0))
    defense = int(info.get('defense', 0))
    if attack == 0 and magic == 0:
        if 'Marksman' in tags:
            return 'AD'
        if 'Mage' in tags or 'Support' in tags:
            return 'AP'
        return '혼합·탱크'
    if 'Tank' in tags and defense >= 8 and magic >= attack:
        return 'AP·탱크'
    if magic >= attack + 2:
        return 'AP'
    if attack >= magic + 2:
        return 'AD'
    return '혼합·탱크'


def infer_compatible_styles(role: str, tags: list[str]) -> list[str]:
    """Map Riot champion tags + role to compatible v2 Soft GMM player styles."""
    tag_set = set(tags)
    styles: list[str] = []
    if role == 'SUPPORT':
        if 'Tank' in tag_set or 'Fighter' in tag_set:
            styles.extend(['앞선 교전형', '팀 보조형'])
        elif 'Support' in tag_set:
            styles.extend(['팀 보조형', '시야 운영형'])
        else:
            styles.extend(['시야 운영형', '팀 보조형'])
    elif role == 'BOT':
        styles.append('팀 캐리형')
        if 'Support' in tag_set or 'Mage' in tag_set:
            styles.append('시야 운영형')
        else:
            styles.append('앞선 교전형')
    elif role == 'TOP':
        if 'Tank' in tag_set or 'Fighter' in tag_set:
            styles.extend(['앞선 교전형', '팀 캐리형'])
        else:
            styles.extend(['팀 캐리형', '앞선 교전형'])
    elif role == 'JUNGLE':
        if 'Tank' in tag_set or 'Fighter' in tag_set:
            styles.extend(['앞선 교전형', '팀 캐리형'])
        elif 'Assassin' in tag_set or 'Marksman' in tag_set:
            styles.extend(['팀 캐리형', '앞선 교전형'])
        else:
            styles.extend(['팀 보조형', '앞선 교전형'])
    else:  # MID
        if 'Mage' in tag_set or 'Marksman' in tag_set:
            styles.extend(['팀 캐리형', '시야 운영형'])
        elif 'Assassin' in tag_set or 'Fighter' in tag_set:
            styles.extend(['앞선 교전형', '팀 캐리형'])
        else:
            styles.extend(['팀 보조형', '팀 캐리형'])
    return list(dict.fromkeys(styles))


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def _normalize_minmax(values: list[float]) -> list[float]:
    if not values:
        return []
    lo, hi = min(values), max(values)
    if math.isclose(lo, hi):
        return [50.0 for _ in values]
    return [((v - lo) / (hi - lo)) * 100.0 for v in values]


def _difficulty_tier_label(diff: float, imputed: bool) -> str:
    if imputed:
        return '보통 (공식 난이도 미기재·중립 적용)'
    if diff <= 3:
        return '입문 쉬움 (1–3 · 완만한 숙련 곡선)'
    if diff <= 6:
        return '보통 (4–6)'
    return '숙련 필요 (7–10 · 가파른 숙련 곡선)'


def _draft_slot_label(ban_rate: float | None, tier: str) -> str:
    if ban_rate is not None and ban_rate >= EXTREME_BAN_THRESHOLD_PCT:
        return '고밴 주의 (대체 픽 필수)'
    if ban_rate is not None and ban_rate >= HIGH_BAN_THRESHOLD_PCT:
        return '밴 경계 (서브 픽 병행)'
    if tier == 'S':
        return '주력 선픽 추천 (밴 부담 적음)'
    if tier == 'A':
        return '대안·조합 보완 추천'
    return '상황 선택'


def _compute_composite(item: dict[str, Any], weights: dict[str, float]) -> float:
    return round(
        weights['win'] * item['win_stability_score']
        + weights['consistency'] * item['patch_consistency_score']
        + weights['accessibility'] * item['accessibility_score']
        + weights['availability'] * item['draft_availability_score']
        + weights['presence'] * item['meta_presence_score'],
        2,
    )


def _build_reason_summary(item: dict[str, Any]) -> str:
    sentences: list[str] = []
    if item['wilson_lb_pct'] >= 49.0:
        sentences.append(
            f"KR 시즌 16 {item['patches_observed']}개 패치 평균 승률이 {item['kr_win_rate_pct']:.1f}%(보수 기준 {item['wilson_lb_pct']:.1f}%)로 꾸준히 높습니다."
        )
    else:
        sentences.append(
            f"KR 시즌 16 {item['patches_observed']}개 패치 평균 승률은 {item['kr_win_rate_pct']:.1f}%입니다."
        )
    if item['difficulty_imputed']:
        sentences.append('공식 난이도 표기가 없어 보통 수준으로 반영했습니다.')
    elif item['difficulty'] <= 3:
        sentences.append(f"조작 난이도가 {int(item['difficulty'])}/10으로 낮아 금방 손에 익습니다.")
    elif item['difficulty'] >= 7:
        sentences.append(f"조작 난이도가 {int(item['difficulty'])}/10으로 높아 충분한 연습이 필요합니다.")
    ban_rate = item['live_silver_ban_rate_pct']
    if ban_rate is not None and ban_rate >= HIGH_BAN_THRESHOLD_PCT:
        sentences.append(f"실버 구간 밴률이 {ban_rate:.1f}%로 높은 편이라 대체 픽을 함께 준비하는 게 좋습니다.")
    elif ban_rate is not None and ban_rate <= 5.0 and item['tier'] in ('S', 'A'):
        sentences.append(f"실버 밴률이 {ban_rate:.1f}%로 낮아 주력 선픽으로 꺼내기 좋습니다.")
    if item['kr_trap_watch']:
        sentences.append(
            f"KR 서버에서 자주 나오지만(픽률 {item['kr_pick_rate_pct']:.1f}%) 난이도에 비해 승률이 낮아 주의가 필요합니다."
        )
    return ' '.join(sentences)


def _build_pool_blueprint(role_items: list[dict[str, Any]]) -> dict[str, Any]:
    """Construct Coach Curtis / Broken By Concept 2-3 champion pool blueprint for a role."""
    # Strict low-elo guardrail: S/A tier, non-trap, and flat/moderate mastery curve (difficulty <= 6)
    eligible_pool = [
        x for x in role_items if x['tier'] in ('S', 'A') and not x['kr_trap_watch'] and x['difficulty'] <= 6.0
    ]
    if not eligible_pool:
        eligible_pool = [x for x in role_items if x['difficulty'] <= 6.0][:3] or role_items[:3]

    # Slot 1: Primary Main — low-ban (<15%) + sustained multi-patch stability (>=12 patches preferred)
    low_ban_stable = [
        x
        for x in eligible_pool
        if (x['live_silver_ban_rate_pct'] is None or x['live_silver_ban_rate_pct'] < HIGH_BAN_THRESHOLD_PCT)
        and x['patches_observed'] >= 12
    ]
    low_ban_stable.sort(key=lambda x: (-x['suitability_score'], -x['wilson_lb_pct']))
    low_ban = [
        x
        for x in eligible_pool
        if (x['live_silver_ban_rate_pct'] is None or x['live_silver_ban_rate_pct'] < HIGH_BAN_THRESHOLD_PCT)
    ]
    primary = low_ban_stable[0] if low_ban_stable else (low_ban[0] if low_ban else eligible_pool[0])

    # Slot 2: Safe Backup / Damage Flex — prefer different damage profile from primary & low ban
    remaining = [x for x in eligible_pool if x['champion_id'] != primary['champion_id']]
    diff_dmg_low_ban = [
        x
        for x in remaining
        if x['damage_profile'] != primary['damage_profile']
        and (x['live_silver_ban_rate_pct'] is None or x['live_silver_ban_rate_pct'] < HIGH_BAN_THRESHOLD_PCT)
    ]
    diff_dmg_low_ban.sort(key=lambda x: (-x['suitability_score'], -x['wilson_lb_pct']))
    low_ban_rem = [
        x
        for x in remaining
        if (x['live_silver_ban_rate_pct'] is None or x['live_silver_ban_rate_pct'] < HIGH_BAN_THRESHOLD_PCT)
    ]
    low_ban_rem.sort(key=lambda x: (-x['suitability_score'], -x['wilson_lb_pct']))
    backup = (
        diff_dmg_low_ban[0]
        if diff_dmg_low_ban
        else (low_ban_rem[0] if low_ban_rem else (remaining[0] if remaining else primary))
    )

    # Slot 3: High-Impact / Situational 3rd pick (highest remaining S/A suitability)
    chosen_ids = {primary['champion_id'], backup['champion_id']}
    third_pool = sorted(
        [x for x in eligible_pool if x['champion_id'] not in chosen_ids],
        key=lambda x: (0 if x['tier'] == 'S' else 1, -x['suitability_score'], -x['wilson_lb_pct']),
    )
    third = third_pool[0] if third_pool else None

    def _slot_summary(item: dict[str, Any], slot_label: str, rationale: str) -> dict[str, Any]:
        return {
            'slot': slot_label,
            'champion_id': item['champion_id'],
            'champion_ko': item['champion_ko'],
            'tier': item['tier'],
            'suitability_score': item['suitability_score'],
            'kr_win_rate_pct': item['kr_win_rate_pct'],
            'difficulty': item['difficulty'],
            'damage_profile': item['damage_profile'],
            'live_silver_ban_rate_pct': item['live_silver_ban_rate_pct'],
            'rationale': rationale,
        }

    primary_ban = primary['live_silver_ban_rate_pct']
    primary_rationale = (
        f"저밴({primary_ban:.1f}%)·안정 승률({primary['kr_win_rate_pct']:.1f}%)로 밴 부담 없이 반복 숙달 가능"
        if primary_ban is not None
        else f"최신 패치 밴률 집계 중 · 안정 승률({primary['kr_win_rate_pct']:.1f}%) 기반으로 반복 숙달 추천"
    )
    slots = [
        _slot_summary(
            primary,
            '1순위 주력 선픽 (70–80%)',
            primary_rationale,
        ),
        _slot_summary(
            backup,
            '2순위 대안·조합 보완',
            f"{primary['champion_ko']}({primary['damage_profile']}) 밴·상대 선점 시 {backup['damage_profile']} 축 보완 및 안정 대응",
        ),
    ]
    if third is not None:
        third_ban = third['live_silver_ban_rate_pct']
        third_note = (
            f"실버 밴률 {third_ban:.1f}%로 자주 막히지만 풀렸을 때 승률 {third['kr_win_rate_pct']:.1f}%의 고효율 카드"
            if third_ban is not None and third_ban >= HIGH_BAN_THRESHOLD_PCT
            else f"팀 조합·상대 픽에 따라 꺼내는 S16 승률 {third['kr_win_rate_pct']:.1f}%의 3번째 안정 카드"
        )
        slots.append(_slot_summary(third, '3순위 상황·고효율 카드', third_note))

    return {
        'principle': '2–3챔피언 고정 풀 (Coach Curtis · Broken By Concept 인지 부하 최소화 원칙)',
        'slots': slots,
    }


def _parse_patch(patch: str) -> tuple[int, int]:
    parts = patch.split('.')
    return (int(parts[0]), int(parts[1])) if len(parts) >= 2 else (0, 0)


def _select_backfill_window(gap_rows: list[dict[str, str]]) -> tuple[list[str], str]:
    """Dynamically choose the latest full-enough season or a rolling 22-patch window.

    Avoids hardcoding a single season (e.g. 16.x) so future season backfills automatically advance.
    """
    all_patches = sorted({r['patch'] for r in gap_rows}, key=_parse_patch)
    if not all_patches:
        return ([], 'unknown')
    latest_major = _parse_patch(all_patches[-1])[0]
    latest_season_patches = [p for p in all_patches if _parse_patch(p)[0] == latest_major]
    if len(latest_season_patches) >= MIN_SEASON_PATCHES_FOR_WINDOW:
        return (latest_season_patches, f'시즌 {latest_major} ({latest_season_patches[0]}–{latest_season_patches[-1]})')
    rolling = all_patches[-ROLLING_BACKFILL_WINDOW_PATCHES:]
    return (rolling, f'최근 {len(rolling)}개 패치 ({rolling[0]}–{rolling[-1]})')


def _major_minor(version: str) -> str:
    return '.'.join(str(version).split('.')[:2])


def build_low_elo_guide(
    *,
    outputs_dir: Path = OUTPUTS_DIR,
    service_data_dir: Path = SERVICE_DATA_DIR,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute the Iron-Gold v2 tier list, weight sensitivity audit, and 5-role strategy cards."""
    cat_raw = json.loads((service_data_dir / 'catalogue.json').read_text(encoding='utf-8'))
    catalogue_by_id = {c['id']: c for c in cat_raw['champions']}
    catalogue_patch = _major_minor(cat_raw['version'])

    meta_raw = json.loads((service_data_dir / 'current_meta.json').read_text(encoding='utf-8'))
    live_meta_patch = str(meta_raw.get('scope', {}).get('patch', ''))
    live_meta_games = int(meta_raw.get('games', 0))
    live_meta_aligned = live_meta_patch == catalogue_patch
    live_ban_reliable = live_meta_aligned and live_meta_games >= MIN_LIVE_GAMES_FOR_BAN_SIGNAL
    live_meta_status = (
        'aligned' if live_ban_reliable else ('patch_transition' if not live_meta_aligned else 'warming_up')
    )

    live_meta_map: dict[tuple[str, str], dict[str, Any]] = {
        (item['role'], item['champion_id']): item for item in meta_raw.get('items', [])
    }
    # Global champion-level live ban rate (bans are game-level, independent of role)
    live_ban_by_champ: dict[str, float] = {}
    if live_ban_reliable:
        for item in meta_raw.get('items', []):
            br = item.get('ban_rate')
            if br is not None:
                cid = item['champion_id']
                live_ban_by_champ[cid] = max(live_ban_by_champ.get(cid, 0.0), float(br))

    flow_raw = json.loads((service_data_dir / 'public_flow.json').read_text(encoding='utf-8'))
    gap_rows = _load_csv(outputs_dir / 'backfill_champion_region_gap.csv')
    role_matrix_rows = _load_csv(outputs_dir / 'backfill_seg_v2_role_matrix.csv')
    trigger_rows = _load_csv(outputs_dir / 'backfill_seg_v2_coaching_triggers.csv')
    tempo_rows = _load_csv(outputs_dir / 'backfill_patch_region_tempo.csv')

    # 1. Dynamically select the latest eligible season or rolling multi-patch window
    window_patches, window_label = _select_backfill_window(gap_rows)
    window_patch_set = set(window_patches)
    s16_rows = [r for r in gap_rows if r['patch'] in window_patch_set]
    s16_patches = window_patches
    recent_patches = set(s16_patches[-6:]) if len(s16_patches) >= 6 else set(s16_patches)

    grouped: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {
            'kr_games': 0,
            'kr_wins': 0,
            'eun_games': 0,
            'eun_wins': 0,
            'patches': [],
            'kr_wrs': [],
            'kr_prs': [],
            'pr_diffs': [],
            'recent_kr_games': 0,
            'recent_kr_wins': 0,
            'champion_ko': '',
        }
    )

    for row in s16_rows:
        key = (row['role'], row['champion_name'])
        bucket = grouped[key]
        kg = int(row['kr_games'])
        kw = int(row['kr_wins'])
        bucket['kr_games'] += kg
        bucket['kr_wins'] += kw
        bucket['eun_games'] += int(row['eun_games'])
        bucket['eun_wins'] += int(row['eun_wins'])
        bucket['patches'].append(row['patch'])
        bucket['kr_wrs'].append(float(row['kr_win_rate_pct']))
        bucket['kr_prs'].append(float(row['kr_pick_rate_pct']))
        bucket['pr_diffs'].append(float(row['pick_rate_diff_kr_minus_eun_pp']))
        if row['patch'] in recent_patches:
            bucket['recent_kr_games'] += kg
            bucket['recent_kr_wins'] += kw
        bucket['champion_ko'] = row['champion_ko']

    all_candidates: list[dict[str, Any]] = []
    tiers_by_role: dict[str, list[dict[str, Any]]] = {}
    caution_by_role: dict[str, list[dict[str, Any]]] = {}
    sensitivity_rows: list[dict[str, Any]] = []

    for role in ROLES:
        role_items: list[dict[str, Any]] = []
        for (item_role, champ_id), agg in grouped.items():
            if item_role != role:
                continue
            kr_g = agg['kr_games']
            n_patches = len(agg['patches'])
            if kr_g < MIN_KR_GAMES_S16 or n_patches < MIN_PATCHES_S16:
                continue
            champ_meta = catalogue_by_id.get(champ_id, {})
            raw_diff = champ_meta.get('info', {}).get('difficulty')
            diff_imputed = raw_diff is None or raw_diff == 0
            difficulty = float(NEUTRAL_DIFFICULTY if diff_imputed else raw_diff)
            tags = list(champ_meta.get('tags', []))
            champ_ko = champ_meta.get('name') or agg['champion_ko'] or champ_id
            damage_profile = infer_damage_profile(champ_meta)

            kr_wr = round((agg['kr_wins'] / kr_g) * 100.0, 2)
            eb_wr = empirical_bayes_wr(agg['kr_wins'], kr_g)
            w_lb, w_ub = wilson_interval(agg['kr_wins'], kr_g)
            wr_std = round(statistics.pstdev(agg['kr_wrs']) if n_patches > 1 else 0.0, 2)
            pos_patch_share = sum(1 for w in agg['kr_wrs'] if w >= 50.0) / n_patches
            patch_cov = min(n_patches / max(len(s16_patches), 1), 1.0)
            low_vol = max(0.0, 1.0 - min(wr_std / 12.0, 1.0))

            recent_g = agg['recent_kr_games']
            recent_wr = round((agg['recent_kr_wins'] / recent_g) * 100.0, 2) if recent_g >= 60 else None
            recent_delta_pp = round(recent_wr - kr_wr, 2) if recent_wr is not None else 0.0
            # Momentum component centered at 0.5, bounded in [0, 1] over ±5%p shift
            momentum_unit = max(0.0, min(1.0, 0.5 + (recent_delta_pp / 10.0)))

            patch_consistency_score = round(
                (0.35 * patch_cov + 0.35 * pos_patch_share + 0.20 * low_vol + 0.10 * momentum_unit) * 100.0,
                2,
            )
            accessibility_score = round(((10.0 - difficulty) / 9.0) * 100.0, 2)

            mean_pr = round(statistics.mean(agg['kr_prs']), 2)
            mean_kr_pref = round(statistics.mean(agg['pr_diffs']), 2)

            live_entry = live_meta_map.get((role, champ_id)) if live_meta_aligned else None
            live_games = int(live_entry['games']) if live_entry else 0
            live_pick_rate = float(live_entry['pick_rate']) if live_entry else 0.0
            live_ban_rate = (
                (
                    float(live_entry['ban_rate'])
                    if live_entry and live_entry.get('ban_rate') is not None
                    else live_ban_by_champ.get(champ_id)
                )
                if live_ban_reliable
                else None
            )
            live_win_rate = live_entry.get('win_rate') if live_entry else None
            live_signal = live_entry.get('signal', 'no_sample') if live_entry else 'no_sample'
            live_interval = live_entry.get('interval') if live_entry else None
            live_patch_delta = live_entry.get('patch_delta') if live_entry else None

            # Empirical Bayes live blending: as current-patch Iron-Gold samples grow (>=30 games),
            # smoothly increase current-patch influence (up to 50%) on win stability and momentum.
            live_blend_weight = 0.0
            effective_w_lb = w_lb
            effective_eb_wr = eb_wr
            if live_win_rate is not None and live_games >= MIN_LIVE_GAMES_FOR_BAN_SIGNAL:
                live_blend_weight = round(
                    min(LIVE_BLEND_MAX_WEIGHT, live_games / (live_games + LIVE_BLEND_PRIOR_GAMES)),
                    4,
                )
                effective_eb_wr = round(
                    (1.0 - live_blend_weight) * eb_wr + live_blend_weight * float(live_win_rate),
                    2,
                )
                if isinstance(live_interval, list) and len(live_interval) == 2:
                    effective_w_lb = round(
                        (1.0 - live_blend_weight) * w_lb + live_blend_weight * float(live_interval[0]),
                        2,
                    )
                live_delta_pp = round(float(live_win_rate) - kr_wr, 2)
                blended_delta_pp = round(
                    (1.0 - live_blend_weight) * recent_delta_pp + live_blend_weight * live_delta_pp,
                    2,
                )
                momentum_unit = max(0.0, min(1.0, 0.5 + (blended_delta_pp / 10.0)))
                patch_consistency_score = round(
                    (0.35 * patch_cov + 0.35 * pos_patch_share + 0.20 * low_vol + 0.10 * momentum_unit) * 100.0,
                    2,
                )

            # Draft availability (Lolalytics PBI 100-BanRate & Coach Curtis blind-pick resilience).
            # Falls back to neutral 90.0 during patch transition before >=30 live games accumulate.
            if live_ban_rate is None:
                draft_availability_score = 90.0
            else:
                draft_availability_score = round(max(0.0, 1.0 - (live_ban_rate / BAN_SCALE_CAP_PCT)) * 100.0, 2)

            live_presence_unit = min(live_pick_rate / 6.0, 1.0) if live_ban_reliable else min(live_games / 10.0, 1.0)
            meta_presence_score = round(
                (0.60 * min(mean_pr / 6.0, 1.0) + 0.40 * live_presence_unit) * 100.0,
                2,
            )
            kr_trap_watch = (mean_pr >= TRAP_MIN_PICK_RATE_PCT) and (
                kr_wr < 50.0 or (difficulty >= TRAP_HIGH_DIFFICULTY and mean_kr_pref >= TRAP_MIN_KR_PREF_PP)
            )

            role_items.append(
                {
                    'role': role,
                    'role_ko': ROLE_LABELS[role],
                    'champion_id': champ_id,
                    'champion_ko': champ_ko,
                    'tags': tags,
                    'damage_profile': damage_profile,
                    'compatible_styles': infer_compatible_styles(role, tags),
                    'difficulty': difficulty,
                    'difficulty_imputed': diff_imputed,
                    'difficulty_label': _difficulty_tier_label(difficulty, diff_imputed),
                    'kr_games': kr_g,
                    'kr_wins': agg['kr_wins'],
                    'patches_observed': n_patches,
                    'kr_win_rate_pct': kr_wr,
                    'eb_win_rate_pct': effective_eb_wr,
                    'wilson_lb_pct': w_lb,
                    'effective_wilson_lb_pct': effective_w_lb,
                    'wilson_ub_pct': w_ub,
                    'wr_std_pct': wr_std,
                    'positive_patch_share_pct': round(pos_patch_share * 100.0, 1),
                    'kr_pick_rate_pct': mean_pr,
                    'kr_pref_pp': mean_kr_pref,
                    'recent6_kr_games': recent_g,
                    'recent6_kr_win_rate_pct': recent_wr,
                    'recent6_delta_pp': recent_delta_pp if recent_wr is not None else None,
                    'live_silver_games': live_games,
                    'live_silver_pick_rate_pct': live_pick_rate,
                    'live_silver_ban_rate_pct': live_ban_rate,
                    'live_silver_win_rate_pct': live_win_rate,
                    'live_silver_signal': live_signal,
                    'live_blend_weight': live_blend_weight,
                    'live_patch_delta_wr_pp': live_patch_delta.get('win_rate_pp')
                    if isinstance(live_patch_delta, dict)
                    else None,
                    'live_top_items': live_entry.get('top_items', []) if live_entry else [],
                    'live_top_keystones': live_entry.get('top_keystones', []) if live_entry else [],
                    'live_top_spells': live_entry.get('top_spells', []) if live_entry else [],
                    'live_matchups': live_entry.get('matchups', {}) if live_entry else {},
                    'live_by_tier': live_entry.get('by_tier', {}) if live_entry else {},
                    'patch_consistency_score': patch_consistency_score,
                    'accessibility_score': accessibility_score,
                    'draft_availability_score': draft_availability_score,
                    'meta_presence_score': meta_presence_score,
                    'kr_trap_watch': kr_trap_watch,
                }
            )

        # Within-role normalization for Empirical Bayes blended Wilson lower bound
        wlb_norm = _normalize_minmax([item['effective_wilson_lb_pct'] for item in role_items])
        default_weights = SENSITIVITY_PROFILES['default_balanced']
        for item, win_norm in zip(role_items, wlb_norm, strict=True):
            item['win_stability_score'] = round(win_norm, 2)
            item['suitability_score'] = _compute_composite(item, default_weights)

        # Weight sensitivity audit across 4 alternative profiles (Spearman rho & Top-5 overlap)
        base_scores = [item['suitability_score'] for item in role_items]
        base_top5 = {
            x['champion_id']
            for x in sorted(role_items, key=lambda x: (-x['suitability_score'], -x['wilson_lb_pct']))[:5]
        }
        for profile_name, profile_weights in SENSITIVITY_PROFILES.items():
            if profile_name == 'default_balanced':
                continue
            alt_scores = [_compute_composite(item, profile_weights) for item in role_items]
            rho = spearman_rank_corr(base_scores, alt_scores)
            alt_top5 = {
                x['champion_id']
                for x, _ in sorted(
                    zip(role_items, alt_scores, strict=True),
                    key=lambda pair: (-pair[1], -pair[0]['wilson_lb_pct']),
                )[:5]
            }
            sensitivity_rows.append(
                {
                    'role': role,
                    'role_ko': ROLE_LABELS[role],
                    'profile': profile_name,
                    'n_champions': len(role_items),
                    'spearman_rho': rho,
                    'top5_overlap_count': len(base_top5 & alt_top5),
                    'top5_overlap_pct': round((len(base_top5 & alt_top5) / 5.0) * 100.0, 1),
                }
            )

        role_items.sort(key=lambda x: (-x['suitability_score'], -x['wilson_lb_pct'], x['champion_id']))
        n_role = len(role_items)
        s_cutoff = max(3, math.ceil(n_role * 0.20))
        a_cutoff = max(s_cutoff + 4, math.ceil(n_role * 0.50))

        for pre_rank, item in enumerate(role_items, 1):
            if (
                pre_rank <= s_cutoff
                and item['wilson_lb_pct'] >= 48.5
                and item['difficulty'] <= 6.0
                and not item['kr_trap_watch']
            ):
                tier = 'S'
            elif pre_rank <= a_cutoff and item['kr_win_rate_pct'] >= 50.0:
                tier = 'A'
            elif item['kr_win_rate_pct'] >= 49.0:
                tier = 'B'
            else:
                tier = 'C'
            item['tier'] = tier
            item['draft_slot_role'] = _draft_slot_label(item['live_silver_ban_rate_pct'], tier)
            item['reason'] = _build_reason_summary(item)

        tier_order = {'S': 0, 'A': 1, 'B': 2, 'C': 3}
        role_items.sort(
            key=lambda x: (tier_order[x['tier']], -x['suitability_score'], -x['wilson_lb_pct'], x['champion_id'])
        )
        for rank_idx, item in enumerate(role_items, 1):
            item['rank_in_role'] = rank_idx

        tiers_by_role[role] = role_items
        caution_items = [x for x in role_items if x['kr_trap_watch']]
        caution_items.sort(key=lambda x: (-x['kr_pick_rate_pct'], x['kr_win_rate_pct']))
        caution_by_role[role] = caution_items[:5]
        all_candidates.extend(role_items)

    # 2. Compute KR 47-patch & latest-window tempo summary
    s16_tempo = [r for r in tempo_rows if r['patch'] in window_patch_set] or tempo_rows
    kr_tempo_summary = {
        'patches_total': len(tempo_rows),
        's16_patches': len(s16_tempo),
        'all_patches_kr_median_duration_sec': round(
            statistics.mean(float(r['kr_median_duration_sec']) for r in tempo_rows), 1
        ),
        's16_kr_median_duration_sec': round(statistics.mean(float(r['kr_median_duration_sec']) for r in s16_tempo), 1),
        'median_duration_diff_eun_minus_kr_sec': round(
            statistics.median(float(r['duration_diff_eun_minus_kr_sec']) for r in tempo_rows), 1
        ),
        'kr_mean_kills': round(statistics.mean(float(r['kr_mean_kills']) for r in tempo_rows), 2),
        'kr_mean_dragons': round(statistics.mean(float(r['kr_mean_dragons']) for r in tempo_rows), 2),
        'kr_mean_towers': round(statistics.mean(float(r['kr_mean_towers']) for r in tempo_rows), 2),
        'kr_mean_barons': round(statistics.mean(float(r['kr_mean_barons']) for r in tempo_rows), 2),
        'kr_mean_vision_all': round(statistics.mean(float(r['kr_mean_vision']) for r in tempo_rows), 2),
        'kr_mean_vision_s16': round(statistics.mean(float(r['kr_mean_vision']) for r in s16_tempo), 2),
    }

    gold_flow_checkpoints = []
    for phase_entry in flow_raw.get('phases', []):
        buckets = {b['id']: b for b in phase_entry.get('buckets', [])}
        if 'large_lead' in buckets and 'large_deficit' in buckets:
            gold_flow_checkpoints.append(
                {
                    'phase_pct': phase_entry['phase'],
                    'median_elapsed_minutes': phase_entry['median_elapsed_minutes'],
                    'large_lead_win_pct': buckets['large_lead']['blue_win_pct'],
                    'large_deficit_win_pct': buckets['large_deficit']['blue_win_pct'],
                    'win_gap_pp': round(
                        buckets['large_lead']['blue_win_pct'] - buckets['large_deficit']['blue_win_pct'], 1
                    ),
                }
            )

    # 3. Build 5-role Strategy Cards from KR v2 role matrix + coaching triggers + live ban priority
    kr_role_styles: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in role_matrix_rows:
        if row['region'] != 'KR':
            continue
        kr_role_styles[row['role']].append(
            {
                'style': row['style'],
                'n_rows': int(row['n_rows']),
                'share_pct': float(row['share_pct']),
                'win_rate_pct': float(row['win_rate_pct']),
                'hybrid_share_pct': float(row['hybrid_share_pct']),
                'mean_gold_share_pct': float(row['mean_gold_share_pct']),
                'mean_dmg_share_pct': float(row['mean_dmg_share_pct']),
                'mean_dmg_taken_share_pct': float(row['mean_dmg_taken_share_pct']),
                'mean_vision_share_pct': float(row['mean_vision_share_pct']),
                'mean_kp_pct': float(row['mean_kp_pct']),
                'mean_dmg_gold_gap_pp': float(row['mean_dmg_gold_gap_pp']),
                'mean_death_share_pct': float(row['mean_death_share_pct']),
            }
        )

    triggers_by_style = {
        row['style']: {
            'conversion_deficit_pct': float(row['conversion_deficit_pct']),
            'excess_death_share_pct': float(row['excess_death_share_pct']),
            'combat_isolation_pct': float(row['combat_isolation_pct']),
            'vision_blindspot_pct': float(row['vision_blindspot_pct']),
            'primary_watchout': row['primary_watchout'],
            'primary_action': row['primary_action'],
        }
        for row in trigger_rows
    }

    playbooks: dict[str, dict[str, Any]] = {}
    playbook_csv_rows: list[dict[str, Any]] = []

    for role in ROLES:
        styles_sorted = sorted(kr_role_styles[role], key=lambda s: -s['win_rate_pct'])
        best_style = styles_sorted[0]
        worst_style = styles_sorted[-1]
        wr_spread_pp = round(best_style['win_rate_pct'] - worst_style['win_rate_pct'], 2)
        template = ROLE_PLAYBOOK_TEMPLATES[role]

        recommended_pool = [
            {
                'champion_id': x['champion_id'],
                'champion_ko': x['champion_ko'],
                'tier': x['tier'],
                'suitability_score': x['suitability_score'],
                'kr_win_rate_pct': x['kr_win_rate_pct'],
                'wilson_lb_pct': x['wilson_lb_pct'],
                'difficulty': x['difficulty'],
                'damage_profile': x['damage_profile'],
                'live_silver_ban_rate_pct': x['live_silver_ban_rate_pct'],
                'draft_slot_role': x['draft_slot_role'],
                'compatible_styles': x['compatible_styles'],
            }
            for x in tiers_by_role[role]
            if x['tier'] in ('S', 'A')
        ][:5]

        caution_pool = [
            {
                'champion_id': x['champion_id'],
                'champion_ko': x['champion_ko'],
                'kr_pick_rate_pct': x['kr_pick_rate_pct'],
                'kr_win_rate_pct': x['kr_win_rate_pct'],
                'kr_pref_pp': x['kr_pref_pp'],
                'difficulty': x['difficulty'],
                'live_silver_ban_rate_pct': x['live_silver_ban_rate_pct'],
            }
            for x in caution_by_role[role][:3]
        ]

        # Priority ban watch from live KR SILVER II ban rates intersected with role S16 pool
        ban_candidates = [
            x
            for x in tiers_by_role[role]
            if x['live_silver_ban_rate_pct'] is not None and x['live_silver_ban_rate_pct'] >= HIGH_BAN_THRESHOLD_PCT
        ]
        ban_candidates.sort(key=lambda x: (-(x['live_silver_ban_rate_pct'] or 0.0), -x['kr_win_rate_pct']))
        priority_ban_watch = [
            {
                'champion_id': x['champion_id'],
                'champion_ko': x['champion_ko'],
                'live_silver_ban_rate_pct': x['live_silver_ban_rate_pct'],
                'kr_win_rate_pct': x['kr_win_rate_pct'],
                'kr_pick_rate_pct': x['kr_pick_rate_pct'],
                'ban_context': (
                    '실버 시드 고밴 + S16 승률 50%+ 동시 충족 (우선 밴 후보)'
                    if x['kr_win_rate_pct'] >= 50.0
                    else '실버 시드 고밴이나 S16 전체 승률은 50% 미만 (체감 피로도형 밴)'
                ),
            }
            for x in ban_candidates[:3]
        ]

        # Mobalytics GPI-aligned 4 quantitative pillars backed by KR winning-style means
        gpi_targets = [
            {
                'pillar': '생존력 (Survivability)',
                'target': f"팀 내 데스 비중 ≤ {best_style['mean_death_share_pct']:.1f}%",
                'basis': f"KR {ROLE_LABELS[role]} 최고 승률 유형({best_style['style']}) 평균 데스 비중 기준",
            },
            {
                'pillar': '자원·딜 전환 (Income & Combat)',
                'target': f"팀 골드 {best_style['mean_gold_share_pct']:.1f}% → 딜 {best_style['mean_dmg_share_pct']:.1f}% (격차 {best_style['mean_dmg_gold_gap_pp']:+.1f}%p)",
                'basis': f"KR {ROLE_LABELS[role]} {best_style['style']} 평균 자원 전환 효율",
            },
            {
                'pillar': '시야 기여 (Vision)',
                'target': f"팀 내 시야 비중 ≥ {best_style['mean_vision_share_pct']:.1f}%",
                'basis': f"KR S16 평균 시야 상승(33.64) 및 {best_style['style']} 평균 시야 점유율 기준",
            },
            {
                'pillar': '교전 참여 (Fighting)',
                'target': f"킬 관여율(KP) ≈ {best_style['mean_kp_pct']:.1f}%",
                'basis': f"KR {ROLE_LABELS[role]} {best_style['style']} 평균 교전 참여율",
            },
        ]

        pool_blueprint = _build_pool_blueprint(tiers_by_role[role])

        playbooks[role] = {
            'role': role,
            'role_ko': ROLE_LABELS[role],
            'core_identity': template['core_identity'],
            'winning_rule': template['winning_rule'],
            'failure_trap': template['failure_trap'],
            'deliberate_practice_habit': template['deliberate_practice_habit'],
            'pool_advice': template['pool_advice'],
            'replay_question': template['replay_question'],
            'best_style': best_style['style'],
            'best_style_win_rate_pct': best_style['win_rate_pct'],
            'worst_style': worst_style['style'],
            'worst_style_win_rate_pct': worst_style['win_rate_pct'],
            'style_win_rate_gap_pp': wr_spread_pp,
            'winning_benchmarks': {
                'gold_share_pct': best_style['mean_gold_share_pct'],
                'dmg_share_pct': best_style['mean_dmg_share_pct'],
                'dmg_taken_share_pct': best_style['mean_dmg_taken_share_pct'],
                'vision_share_pct': best_style['mean_vision_share_pct'],
                'kp_pct': best_style['mean_kp_pct'],
                'dmg_gold_gap_pp': best_style['mean_dmg_gold_gap_pp'],
                'death_share_pct': best_style['mean_death_share_pct'],
            },
            'gpi_target_benchmarks': gpi_targets,
            'recommended_pool_blueprint': pool_blueprint,
            'priority_ban_watch': priority_ban_watch,
            'style_breakdown': styles_sorted,
            'primary_trigger': triggers_by_style.get(best_style['style'], {}),
            'phases': template['phases'],
            'recommended_champions': recommended_pool,
            'caution_champions': caution_pool,
        }

        primary_slot_name = pool_blueprint['slots'][0]['champion_ko'] if pool_blueprint['slots'] else ''
        backup_slot_name = pool_blueprint['slots'][1]['champion_ko'] if len(pool_blueprint['slots']) > 1 else ''
        playbook_csv_rows.append(
            {
                'role': role,
                'role_ko': ROLE_LABELS[role],
                'best_style': best_style['style'],
                'best_style_win_rate_pct': best_style['win_rate_pct'],
                'worst_style': worst_style['style'],
                'worst_style_win_rate_pct': worst_style['win_rate_pct'],
                'style_win_rate_gap_pp': wr_spread_pp,
                'best_gold_share_pct': best_style['mean_gold_share_pct'],
                'best_dmg_share_pct': best_style['mean_dmg_share_pct'],
                'best_vision_share_pct': best_style['mean_vision_share_pct'],
                'best_kp_pct': best_style['mean_kp_pct'],
                'best_death_share_pct': best_style['mean_death_share_pct'],
                'primary_main_pick': primary_slot_name,
                'backup_flex_pick': backup_slot_name,
                'top_recommended_champions': ', '.join(c['champion_ko'] for c in recommended_pool[:3]),
                'top_caution_champions': ', '.join(c['champion_ko'] for c in caution_pool[:3]),
                'top_ban_watch': ', '.join(
                    f"{b['champion_ko']}({b['live_silver_ban_rate_pct']:.1f}%)" for b in priority_ban_watch[:2]
                ),
                'deliberate_practice_habit': template['deliberate_practice_habit'],
                'replay_question': template['replay_question'],
            }
        )

    mean_rho = round(statistics.mean(r['spearman_rho'] for r in sensitivity_rows), 4)
    min_rho = round(min(r['spearman_rho'] for r in sensitivity_rows), 4)
    mean_top5_overlap = round(statistics.mean(r['top5_overlap_pct'] for r in sensitivity_rows), 1)

    seed_tiers_list = meta_raw.get('scope', {}).get('seed_tiers') or ['SILVER']
    seed_tiers_label = '/'.join(str(t) for t in seed_tiers_list)
    seed_div_label = str(meta_raw.get('scope', {}).get('seed_division', ''))
    live_eligible_pairs = sum(1 for item in meta_raw.get('items', []) if item.get('win_rate') is not None)

    payload: dict[str, Any] = {
        'schema_version': 2,
        'version': 'low-elo-guide-v2',
        'generated_at': datetime.now(UTC).isoformat(),
        'target_audience': 'KR 솔로랭크 아이언·브론즈·실버·골드(아브실골)',
        'sources': {
            'backfill_scope': f'KR {window_label} ({len(s16_patches)}개 패치) · 96,997경기 마트 기반',
            'catalogue_version': cat_raw['version'],
            'catalogue_patch': catalogue_patch,
            'live_meta_patch': live_meta_patch,
            'live_meta_games': live_meta_games,
            'live_meta_eligible_pairs': live_eligible_pairs,
            'live_meta_collected_at': meta_raw.get('collected_at'),
            'live_meta_aligned': live_meta_aligned,
            'live_meta_status': live_meta_status,
            'live_meta_seed': f'{seed_tiers_label} {seed_div_label}'.strip(),
            'live_meta_tier_breakdown': meta_raw.get('tier_breakdown', {}),
            'live_meta_previous_patch': meta_raw.get('previous_patch'),
            'gold_flow_matches': flow_raw['audit']['included_matches'],
        },
        'methodology': {
            'eligibility': {
                'backfill_window': window_label,
                'min_kr_games': MIN_KR_GAMES_S16,
                'min_patches_observed': MIN_PATCHES_S16,
                'min_live_games_for_ban_signal': MIN_LIVE_GAMES_FOR_BAN_SIGNAL,
            },
            'weights': {
                'win_stability_wilson_lb': WEIGHT_WIN_STABILITY,
                'patch_consistency_and_momentum': WEIGHT_PATCH_CONSISTENCY,
                'execution_accessibility_mastery_floor': WEIGHT_ACCESSIBILITY,
                'draft_availability_ban_resilience': WEIGHT_DRAFT_AVAILABILITY,
                'meta_presence_breadth': WEIGHT_META_PRESENCE,
            },
            'tier_rules': {
                'S': '역할 적합도 상위 20% + Wilson 95% 하한 ≥ 48.5% + 공식 난이도 ≤ 6 + KR 주의 픽 제외',
                'A': '역할 적합도 상위 50% + S16 KR 승률 ≥ 50.0%',
                'B': 'S16 KR 승률 ≥ 49.0%',
                'C': 'S16 KR 승률 < 49.0% 또는 하위 구간',
            },
            'sensitivity_audit': {
                'profiles_tested': list(SENSITIVITY_PROFILES.keys()),
                'mean_spearman_rho': mean_rho,
                'min_spearman_rho': min_rho,
                'mean_top5_overlap_pct': mean_top5_overlap,
                'by_role_profile': sensitivity_rows,
            },
            'references': [
                'Riot Games Champion Balance Framework (Average Play = Iron–Gold · ABR 밴 체감 보정)',
                'Riot Blaustoise / Phreak Champion Mastery Curves (완만한 숙련 곡선 vs 가파른 숙련 곡선)',
                'Lolalytics PBI((WR - AvgWR) × Pick / (100 - Ban)) · Breadth/Depth 대중성 분리',
                'Coach Curtis / Broken By Concept (2–3챔피언 고정 풀 · 인지 부하 절감 · 10판 단일 습관 루틴)',
                'Mobalytics GPI (Survivability · Income/Combat · Vision · Fighting 4대 지표 정합)',
                '본 저장소 96,997경기 KR 백필 마트 및 2-Tier Soft GMM(v2) 역할 역설 분석',
            ],
        },
        'tempo_and_flow': {
            'kr_tempo': kr_tempo_summary,
            'gold_flow_checkpoints': gold_flow_checkpoints,
        },
        'summary': {
            'eligible_role_champions': len(all_candidates),
            'tier_counts': {t: sum(1 for x in all_candidates if x['tier'] == t) for t in ('S', 'A', 'B', 'C')},
            'caution_watch_count': sum(1 for x in all_candidates if x['kr_trap_watch']),
            'sensitivity_mean_spearman_rho': mean_rho,
        },
        'tiers_by_role': tiers_by_role,
        'caution_by_role': caution_by_role,
        'playbooks': playbooks,
        'bot_duos': list(meta_raw.get('bot_duos', []))[:12] if live_meta_aligned else [],
        'caveats': [
            f'96,997경기 백필 마트에는 경기 당시 티어(solo_tier)가 기록되어 있지 않습니다. 이 티어리스트는 KR 시즌 16 다패치 안정성·Riot 공식 난이도·최신 KR {seed_tiers_label} 실시간 표본(Empirical Bayes 동적 블렌딩·밴 내성)을 결합한 아브실골 챔피언 풀 참고 가이드입니다.',
            (
                f'최신 패치({live_meta_patch}) KR {seed_tiers_label} 시드·BFS 실시간 메타(current_meta.json)는 {live_meta_games}경기(30경기 이상 {live_eligible_pairs}개 조합) 표본이며, 30경기 미만 챔피언은 승률을 계산하지 않습니다.'
                if live_ban_reliable
                else f'현재 카탈로그 패치({catalogue_patch}) 기준 {seed_tiers_label} 실시간 표본이 전환·수집 중({live_meta_patch} · {live_meta_games}경기)이어서, 30경기 이상 누적 전까지 밴 가용성은 중립값(90점)으로 처리합니다.'
            ),
            '포지션별 GPI 목표치·승리 공식과 Zenodo 골드 흐름(61,615경기)은 관측 상관관계이며 인과효과를 보장하지 않습니다. 실제 실력 개선 여부는 리플레이와 행동 노트 실행 기록으로 확인합니다.',
        ],
    }

    return payload, all_candidates, playbook_csv_rows, sensitivity_rows


def write_outputs(
    payload: dict[str, Any],
    candidates: list[dict[str, Any]],
    playbook_rows: list[dict[str, Any]],
    sensitivity_rows: list[dict[str, Any]],
    *,
    outputs_dir: Path = OUTPUTS_DIR,
    service_data_dir: Path = SERVICE_DATA_DIR,
) -> tuple[Path, Path, Path, Path]:
    """Write deterministic CSV marts (tier candidates, strategy playbook, sensitivity audit) and service JSON."""
    cand_csv = outputs_dir / 'backfill_low_elo_tier_candidates.csv'
    cand_fields = [
        'role',
        'role_ko',
        'rank_in_role',
        'tier',
        'champion_id',
        'champion_ko',
        'damage_profile',
        'draft_slot_role',
        'suitability_score',
        'kr_games',
        'kr_wins',
        'patches_observed',
        'kr_win_rate_pct',
        'eb_win_rate_pct',
        'wilson_lb_pct',
        'wilson_ub_pct',
        'wr_std_pct',
        'positive_patch_share_pct',
        'recent6_delta_pp',
        'kr_pick_rate_pct',
        'kr_pref_pp',
        'difficulty',
        'difficulty_imputed',
        'live_silver_games',
        'live_silver_pick_rate_pct',
        'live_silver_ban_rate_pct',
        'live_silver_win_rate_pct',
        'win_stability_score',
        'patch_consistency_score',
        'accessibility_score',
        'draft_availability_score',
        'meta_presence_score',
        'kr_trap_watch',
        'compatible_styles',
    ]
    with cand_csv.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=cand_fields)
        writer.writeheader()
        for row in candidates:
            flat = {k: row[k] for k in cand_fields if k != 'compatible_styles'}
            flat['compatible_styles'] = '|'.join(row['compatible_styles'])
            writer.writerow(flat)

    pb_csv = outputs_dir / 'backfill_low_elo_strategy_playbook.csv'
    pb_fields = list(playbook_rows[0].keys()) if playbook_rows else []
    with pb_csv.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=pb_fields)
        writer.writeheader()
        writer.writerows(playbook_rows)

    sens_csv = outputs_dir / 'backfill_low_elo_sensitivity.csv'
    sens_fields = list(sensitivity_rows[0].keys()) if sensitivity_rows else []
    with sens_csv.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=sens_fields)
        writer.writeheader()
        writer.writerows(sensitivity_rows)

    guide_json = service_data_dir / 'low_elo_guide.json'
    guide_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return cand_csv, pb_csv, sens_csv, guide_json


def main() -> None:
    payload, candidates, playbook_rows, sensitivity_rows = build_low_elo_guide()
    cand_csv, pb_csv, sens_csv, guide_json = write_outputs(payload, candidates, playbook_rows, sensitivity_rows)
    print(f'Wrote {len(candidates)} tier candidates -> {cand_csv}')
    print(f'Wrote {len(playbook_rows)} role playbooks -> {pb_csv}')
    print(f'Wrote {len(sensitivity_rows)} sensitivity checks -> {sens_csv}')
    print(f'Wrote runtime guide JSON -> {guide_json}')
    print('Summary:', payload['summary'])
    sens = payload['methodology']['sensitivity_audit']
    print(
        f"Sensitivity: mean Spearman rho={sens['mean_spearman_rho']} "
        f"(min={sens['min_spearman_rho']}), mean Top-5 overlap={sens['mean_top5_overlap_pct']}%"
    )
    for role in ROLES:
        s_picks = []
        for x in payload['tiers_by_role'][role]:
            if x['tier'] != 'S':
                continue
            ban_text = f"{x['live_silver_ban_rate_pct']:.0f}%" if x['live_silver_ban_rate_pct'] is not None else 'N/A'
            s_picks.append(f"{x['champion_ko']}({x['suitability_score']}, WR {x['kr_win_rate_pct']}%, ban {ban_text})")
        pool = [
            f"{s['champion_ko']}({s['damage_profile']})"
            for s in payload['playbooks'][role]['recommended_pool_blueprint']['slots']
        ]
        bans = [
            f"{b['champion_ko']}({b['live_silver_ban_rate_pct']:.1f}%)"
            for b in payload['playbooks'][role]['priority_ban_watch']
        ]
        print(f'  {role:7s} S({len(s_picks)}): {", ".join(s_picks)}')
        print(f'          3-Pool: {" / ".join(pool)} | BanWatch: {", ".join(bans) or "-"}')


if __name__ == '__main__':
    main()
