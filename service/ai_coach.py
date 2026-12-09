"""Grounded Iron-Gold AI coaching services built on the unified LocalLLMClient.

Three progressive capabilities sharing one local LLM gateway + 97,000-match KR DB:
1. `generate_match_brief`: 3-line per-match briefing combining stats, 1v1 lane diff, and timeline.
2. `generate_climb_plan`: Recent 10-match climb prescription anchored to the 97,000-match KR DB.
3. `answer_coach_question`: RAG-grounded Q&A over our KR tier list, role playbooks, champion catalog,
   and optional active match context.

Design guardrails:
- Strict PII-free Pydantic inputs (`extra='forbid'`, never accepts PUUID / Riot ID).
- Never invents hidden MMR/ELO scores or unverified causal blame.
- Always works even when local LLM is offline via deterministic grounded fallback using the same contract.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from service.evidence import catalogue
from service.llm_client import LocalLLMClient, llm_client
from service.low_elo_guide import load_low_elo_guide

logger = logging.getLogger(__name__)

RoleCode = Literal['TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT']
ROLE_KO: dict[str, str] = {
    'TOP': '탑',
    'JUNGLE': '정글',
    'MID': '미드',
    'BOT': '원딜',
    'SUPPORT': '서포터',
}
ROLE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ('TOP', ('탑', '탑라이너', 'top')),
    ('JUNGLE', ('정글', '정글러', 'jungle', 'jg')),
    ('MID', ('미드', '미드라이너', 'mid')),
    ('BOT', ('원딜', '바텀', '원거리', 'adc', 'bot')),
    ('SUPPORT', ('서포터', '서폿', 'sup', 'support')),
)
_BANNED_PHRASES = ('숨은 mmr', '실제 mmr', 'op.gg', 'lol.ps', 'your.gg', '포우')


# ---------------------------------------------------------------------------
# Strict PII-free request models
# ---------------------------------------------------------------------------


class BriefLaneOpponent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    champion_name: str = Field(min_length=1, max_length=40)
    gold_diff: int | None = None
    cs_diff: int | None = None
    damage_diff: int | None = None


class BriefTimelineFacts(BaseModel):
    model_config = ConfigDict(extra='forbid')
    first_death_minute: float | None = Field(default=None, ge=0, le=120)
    first_death_attackers: int | None = Field(default=None, ge=0, le=5)
    first_death_ward_90s: int | None = Field(default=None, ge=0, le=20)
    turning_from_minute: float | None = Field(default=None, ge=0, le=120)
    turning_to_minute: float | None = Field(default=None, ge=0, le=120)
    turning_gold_swing: int | None = None
    turning_deaths: int | None = Field(default=None, ge=0, le=10)
    first_back_minute: float | None = Field(default=None, ge=0, le=120)
    first_back_gold: int | None = Field(default=None, ge=0, le=50000)
    unspent_from_minute: float | None = Field(default=None, ge=0, le=120)
    unspent_to_minute: float | None = Field(default=None, ge=0, le=120)
    unspent_peak_gold: int | None = Field(default=None, ge=0, le=50000)
    objectives_total: int | None = Field(default=None, ge=0, le=20)
    objectives_warded: int | None = Field(default=None, ge=0, le=20)
    gold_diff_10m: int | None = None
    gold_diff_14m: int | None = None


class MatchBriefInput(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    champion_id: str | None = Field(default=None, max_length=40)
    champion_name: str = Field(min_length=1, max_length=40)
    role: RoleCode
    win: bool | None = None
    duration_minutes: float = Field(ge=5, le=120)
    kills: int | None = Field(default=None, ge=0, le=100)
    deaths: int | None = Field(default=None, ge=0, le=100)
    assists: int | None = Field(default=None, ge=0, le=100)
    cs: int | None = Field(default=None, ge=0, le=1500)
    control_wards_bought: int | None = Field(default=None, ge=0, le=50)
    gpm: float | None = Field(default=None, ge=0, le=20000)
    dpm: float | None = Field(default=None, ge=0, le=100000)
    vision_per_minute: float | None = Field(default=None, ge=0, le=200)
    kill_participation: float | None = Field(default=None, ge=0, le=1)
    cs_per_minute: float | None = Field(default=None, ge=0, le=50)
    damage_share: float | None = Field(default=None, ge=0, le=1)
    death_share: float | None = Field(default=None, ge=0, le=1)
    lane_opponent: BriefLaneOpponent | None = None
    timeline: BriefTimelineFacts | None = None


class TopPlayedChamp(BaseModel):
    model_config = ConfigDict(extra='forbid')
    champion_id: str = Field(min_length=1, max_length=40)
    champion_name: str = Field(min_length=1, max_length=40)
    games: int = Field(ge=1, le=100)
    win_rate_pct: float | None = Field(default=None, ge=0, le=100)


class ClimbPlanInput(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    primary_role: RoleCode
    games: int = Field(ge=1, le=50)
    wins: int = Field(ge=0, le=50)
    losses: int = Field(ge=0, le=50)
    loss_streak: int = Field(default=0, ge=0, le=20)
    unique_champions: int = Field(ge=1, le=50)
    avg_kda_ratio: float | None = Field(default=None, ge=0, le=100)
    avg_deaths: float | None = Field(default=None, ge=0, le=50)
    avg_cs_per_min: float | None = Field(default=None, ge=0, le=30)
    avg_kp_pct: float | None = Field(default=None, ge=0, le=100)
    style_headline: str | None = Field(default=None, max_length=80)
    style_summary: str | None = Field(default=None, max_length=200)
    top_champions: list[TopPlayedChamp] = Field(default_factory=list, max_length=6)
    win_avg_deaths: float | None = Field(default=None, ge=0, le=50)
    loss_avg_deaths: float | None = Field(default=None, ge=0, le=50)


class AskCoachInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question: str = Field(min_length=2, max_length=300)
    champion_id: str | None = Field(default=None, max_length=40)
    role: RoleCode | None = None
    match_context: MatchBriefInput | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _clock(minute: float) -> str:
    sec = max(0, int(round(minute * 60)))
    return f'{sec // 60}:{sec % 60:02d}'


def _contains_banned(text: str) -> bool:
    low = text.lower()
    return any(term in low for term in _BANNED_PHRASES)


def _clean_sentence(text: Any, max_len: int = 240) -> str:
    if not isinstance(text, str):
        return ''
    cleaned = re.sub(r'\s+', ' ', text).strip()
    return cleaned[:max_len]


def _lookup_champ_in_guide(champion_id: str | None, preferred_role: str | None = None) -> dict[str, Any] | None:
    if not champion_id:
        return None
    guide = load_low_elo_guide()
    if not guide:
        return None
    matches: list[dict[str, Any]] = []
    for rows in guide.get('tiers_by_role', {}).values():
        for row in rows:
            if row.get('champion_id') == champion_id:
                matches.append(row)
    if not matches:
        return None
    if preferred_role:
        for row in matches:
            if row.get('role') == preferred_role:
                return row
    matches.sort(key=lambda r: float(r.get('suitability_score') or 0.0), reverse=True)
    return matches[0]


# ---------------------------------------------------------------------------
# 1. Per-Match 3-Line Briefing
# ---------------------------------------------------------------------------


def _deterministic_match_brief(req: MatchBriefInput) -> dict[str, Any]:
    role_ko = ROLE_KO[req.role]
    outcome = '승리한' if req.win is True else '패배한' if req.win is False else '완료한'
    opp = req.lane_opponent
    tl = req.timeline

    facts: list[str] = []
    bullets: list[str] = []
    next_action = f'[{role_ko}] 첫 15분 동안 무리한 교전을 줄이고 귀환 타이밍과 강가 시야를 먼저 챙겨 보세요.'

    # Priority 1: Early first death
    if tl and tl.first_death_minute is not None and tl.first_death_minute < 15:
        clock = _clock(tl.first_death_minute)
        ward_note = (
            f'직전 90초 동안 와드 {tl.first_death_ward_90s}개 설치'
            if (tl.first_death_ward_90s or 0) > 0
            else '직전 90초 동안 와드 없음'
        )
        foe_note = f'상대 {tl.first_death_attackers}명 합류' if (tl.first_death_attackers or 0) >= 2 else '상대 교전'
        bullets.append(
            f'{clock}에 첫 데스가 나왔습니다({foe_note} · {ward_note}). 리플레이에서 죽기 10초 전 시야와 아군 위치를 먼저 확인해 보세요.'
        )
        facts.append(f'첫 데스 {clock}')
        if (tl.first_death_ward_90s or 0) == 0:
            next_action = f'[{role_ko}] 초반 교전이나 라인 푸시 전에 강가 와드를 먼저 깔고 들어가기'

    # Priority 2: Unspent gold delay
    if tl and tl.unspent_peak_gold is not None and tl.unspent_peak_gold >= 1500 and tl.unspent_from_minute is not None:
        span = f'{_clock(tl.unspent_from_minute)}–{_clock(tl.unspent_to_minute or tl.unspent_from_minute)}'
        bullets.append(
            f'{span} 구간에 최대 {tl.unspent_peak_gold:,}G를 들고 집을 못 갔습니다. 골드가 모였을 때 웨이브를 밀고 바로 귀환하면 다음 싸움 체급이 달라집니다.'
        )
        facts.append(f'미사용 골드 {tl.unspent_peak_gold:,}G')
        if len(bullets) == 1:
            next_action = f'[{role_ko}] 1,500G 이상 모이면 웨이브를 정리하고 바로 귀환해 아이템 바꾸기'

    # Priority 3: Biggest gold drop turning point
    if tl and tl.turning_gold_swing is not None and tl.turning_from_minute is not None:
        span = f'{_clock(tl.turning_from_minute)}→{_clock(tl.turning_to_minute or tl.turning_from_minute)}'
        death_note = f' · 구간 내 데스 {tl.turning_deaths}회' if tl.turning_deaths else ''
        bullets.append(
            f'{span} 1분 사이에 맞라이너와 골드 격차가 {tl.turning_gold_swing:,}G 벌어졌습니다{death_note}. 이 장면의 싸움·오브젝트 선택이 경기 흐름을 갈랐습니다.'
        )
        facts.append(f'전환점 {span} ({tl.turning_gold_swing:,}G)')

    # Priority 4: 1v1 lane opponent or control wards / damage share
    if len(bullets) < 3 and opp is not None:
        parts = []
        if opp.gold_diff is not None:
            parts.append(f'골드 {opp.gold_diff:+,}G')
        if opp.cs_diff is not None:
            parts.append(f'CS {opp.cs_diff:+d}')
        if opp.damage_diff is not None:
            parts.append(f'딜량 {opp.damage_diff:+,}')
        if parts:
            bullets.append(f'맞라이너 {opp.champion_name} 상대로 종료 기준 {", ".join(parts)} 차이를 기록했습니다.')
            facts.append(f'vs {opp.champion_name}')

    if len(bullets) < 3 and req.control_wards_bought == 0 and req.duration_minutes >= 20:
        bullets.append(
            f'{round(req.duration_minutes)}분 경기 동안 제어 와드를 한 번도 사지 않았습니다. 오브젝트 1분 전에 제어 와드 1개만 챙겨도 시야 싸움이 훨씬 쉬워집니다.'
        )
        facts.append('제어 와드 0개')

    if len(bullets) < 3 and req.cs_per_minute is not None and req.damage_share is not None:
        bullets.append(
            f'분당 CS {req.cs_per_minute:.1f}개, 팀 내 피해 비중 {req.damage_share * 100:.1f}%로 경기를 마쳤습니다.'
        )
        facts.append(f'CS {req.cs_per_minute:.1f}/분 · 딜 {req.damage_share * 100:.1f}%')

    while len(bullets) < 3:
        if req.kills is not None and req.deaths is not None and req.assists is not None:
            bullets.append(
                f'{req.champion_name}({role_ko})로 {req.kills}/{req.deaths}/{req.assists}를 기록했습니다. 같은 챔피언 이전 경기와 CS·시야 추이를 함께 비교해 보세요.'
            )
            break
        bullets.append(f'{req.champion_name}({role_ko}) 경기의 초반 15분 흐름과 귀환 시점을 먼저 복기해 보세요.')

    # Headline
    if tl and tl.first_death_minute is not None and tl.first_death_minute < 10 and (tl.unspent_peak_gold or 0) >= 1500:
        headline = f'{req.champion_name} {outcome} 판은 초반 첫 데스와 귀환 지연이 겹쳐 성장 템포가 밀렸습니다.'
    elif tl and tl.turning_gold_swing is not None and tl.turning_gold_swing <= -700:
        headline = f'{req.champion_name} {outcome} 판은 {_clock(tl.turning_from_minute or 0)} 전후 1분 격차 하락이 핵심 분기점이었습니다.'
    elif req.win is True:
        headline = f'{req.champion_name} {outcome} 판에서 챙긴 이득을 다음 판에도 이어갈 핵심 장면을 정리했습니다.'
    else:
        headline = f'{req.champion_name} {outcome} 판에서 다음 판 승률을 올리기 위해 먼저 점검할 3가지입니다.'

    return {
        'headline': headline,
        'bullets': bullets[:3],
        'next_action': next_action,
        'grounded_facts': facts[:4],
        'mode': 'grounded_summary',
        'model': None,
        'provider': None,
    }


async def generate_match_brief(
    req: MatchBriefInput,
    client: LocalLLMClient | None = None,
) -> dict[str, Any]:
    """Generate a 3-bullet per-match coaching brief via local LLM with strict grounding fallback."""
    fallback = _deterministic_match_brief(req)
    active_client = client or llm_client

    champ_eval = _lookup_champ_in_guide(req.champion_id, req.role)
    context_payload: dict[str, Any] = {
        'match': req.model_dump(exclude_none=True),
        'role_ko': ROLE_KO[req.role],
    }
    if champ_eval:
        context_payload['kr_db_ref'] = {
            'tier': champ_eval.get('tier'),
            'kr_win_rate_pct': champ_eval.get('kr_win_rate_pct'),
            'difficulty': champ_eval.get('difficulty'),
        }

    system_prompt = (
        '너는 리그 오브 레전드 아이언~골드(아브실골) 솔로랭크 코치다. '
        '입력 JSON에 실제로 들어 있는 수치와 시각만 사용해 자연스러운 한국어로 복기 브리핑을 작성한다. '
        '절대 입력에 없는 수치·챔피언·시각·숨은 MMR 점수를 지어내지 마라. '
        '문장은 아브실골 유저가 바로 이해하는 쉬운 롤 용어(라인전, 귀환, 제어 와드, 오브젝트, 한타)로 완성된 문장(~합니다/~해 보세요)으로 쓴다. '
        '반드시 다음 키만 포함한 JSON 객체로만 답하라: '
        '{"headline": "핵심 1줄 요약(65자 이내)", "bullets": ["근거 포인트 1", "근거 포인트 2", "근거 포인트 3"], "next_action": "다음 판에 바로 실천할 행동 1가지(80자 이내)"}'
    )
    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': json.dumps(context_payload, ensure_ascii=False, separators=(',', ':'))},
    ]

    try:
        parsed, backend = await active_client.chat_json(messages, max_tokens=420, temperature=0.2)
        headline = _clean_sentence(parsed.get('headline'), 120)
        raw_bullets = parsed.get('bullets')
        bullets = (
            [_clean_sentence(b, 200) for b in raw_bullets if isinstance(b, str) and _clean_sentence(b)]
            if isinstance(raw_bullets, list)
            else []
        )
        next_action = _clean_sentence(parsed.get('next_action'), 140)
        blob = ' '.join([headline, *bullets, next_action])
        if not headline or len(bullets) < 2 or not next_action or _contains_banned(blob):
            raise ValueError('모델 브리핑 검증 실패')
        return {
            'headline': headline,
            'bullets': bullets[:3],
            'next_action': next_action,
            'grounded_facts': fallback['grounded_facts'],
            'mode': 'local_llm',
            'model': backend.model,
            'provider': backend.provider,
        }
    except Exception as error:
        logger.debug('Match brief using deterministic grounded fallback: %s', error)
        return fallback


# ---------------------------------------------------------------------------
# 2. Recent 10-Match Climb Prescription (Player + 97,000-Match KR DB)
# ---------------------------------------------------------------------------


def _deterministic_climb_plan(req: ClimbPlanInput, guide_role: dict[str, Any]) -> dict[str, Any]:
    role_ko = ROLE_KO[req.primary_role]
    pb = guide_role.get('playbook') or {}
    slots = (pb.get('recommended_pool_blueprint') or {}).get('slots') or []
    rec_names = [s.get('champion_ko') for s in slots[:3] if s.get('champion_ko')]
    caution_ids = {c.get('champion_id') for c in (guide_role.get('caution') or [])}
    played_caution = [c for c in req.top_champions if c.champion_id in caution_ids]

    # Diagnosis
    if req.loss_streak >= 3:
        diagnosis = f'최근 {req.loss_streak}연패 구간입니다. 연패 직후 무리한 교전을 멈추고 {role_ko} 기본 템포부터 되찾는 게 우선입니다.'
    elif (
        req.style_headline
        and pb.get('best_style')
        and pb.get('worst_style')
        and pb['worst_style'] in req.style_headline
    ):
        diagnosis = f'최근 {req.games}경기에서 {role_ko} 승률이 가장 낮은 {pb["worst_style"]}({pb.get("worst_style_win_rate_pct", 0):.1f}%) 성향이 강하게 나타납니다.'
    elif (
        req.win_avg_deaths is not None
        and req.loss_avg_deaths is not None
        and (req.loss_avg_deaths - req.win_avg_deaths) >= 1.5
    ):
        diagnosis = f'이긴 판 평균 데스({req.win_avg_deaths:.1f}회)와 진 판 평균 데스({req.loss_avg_deaths:.1f}회) 격차가 커서 초반 생존 관리가 승패를 가르고 있습니다.'
    else:
        win_pct = round((req.wins / max(1, req.wins + req.losses)) * 100)
        diagnosis = f'최근 {role_ko} {req.games}경기 승률 {win_pct}% 흐름에서 {pb.get("best_style") or "핵심 교전"} 비중을 높이면 승률을 더 끌어올릴 수 있습니다.'

    # Pool plan
    if played_caution and rec_names:
        caution_txt = ', '.join(f'{c.champion_name}({c.games}판)' for c in played_caution[:2])
        pool_plan = f'최근 자주 고른 {caution_txt}은 KR 아브실골 평균 승률이 낮아 부담이 큽니다. {" · ".join(rec_names)} 중심으로 주력 2~3챔프를 고정해 보세요.'
    elif req.unique_champions >= max(5, int(req.games * 0.65)) and rec_names:
        pool_plan = f'{req.games}경기 동안 {req.unique_champions}개 챔피언을 써서 숙련도가 분산되고 있습니다. {role_ko} 추천 풀({" · ".join(rec_names)}) 중 2~3개만 고정해 보세요.'
    elif rec_names:
        pool_plan = f'현재 챔프폭({req.games}판 {req.unique_champions}챔프)은 안정적입니다. 밴이나 조합에 따라 {" · ".join(rec_names)}을 보조 카드로 챙겨 두면 좋습니다.'
    else:
        pool_plan = f'현재 {role_ko} 주력 2~3개 챔피언을 꾸준히 유지하며 매치업 숙련도를 쌓아 보세요.'

    # Focus points (3 concrete points anchored to playbook)
    focus_points: list[str] = []
    if pb.get('winning_rule'):
        focus_points.append(pb['winning_rule'])
    phases = pb.get('phases') or []
    if phases:
        focus_points.append(f'{phases[0]["phase"]}: {phases[0]["goal"]}')
    if len(phases) >= 2:
        focus_points.append(f'{phases[1]["phase"]}: {phases[1]["goal"]}')
    while len(focus_points) < 3:
        focus_points.append(f'{role_ko} 초반 15분 동안 데스를 줄이고 오브젝트 30초 전 합류 타이밍을 챙겨 보세요.')

    raw_habit = str(pb.get('deliberate_practice_habit') or f'{role_ko} 첫 15분 불필요한 데스 1회 이하로 줄이기')
    habit = re.sub(r'^10판\s*(?:고정\s*)?습관:\s*', '', raw_habit).strip()

    return {
        'diagnosis': diagnosis,
        'pool_plan': pool_plan,
        'focus_points': focus_points[:3],
        'habit': habit,
        'recommended_champions': rec_names,
        'mode': 'grounded_summary',
        'model': None,
        'provider': None,
    }


async def generate_climb_plan(
    req: ClimbPlanInput,
    client: LocalLLMClient | None = None,
) -> dict[str, Any]:
    """Synthesize a personalized Iron-Gold climb plan from recent matches + 97,000-match KR DB."""
    guide = load_low_elo_guide() or {}
    guide_role = {
        'playbook': (guide.get('playbooks') or {}).get(req.primary_role),
        'caution': (guide.get('caution_by_role') or {}).get(req.primary_role, []),
        'top_tiers': ((guide.get('tiers_by_role') or {}).get(req.primary_role) or [])[:5],
    }
    fallback = _deterministic_climb_plan(req, guide_role)
    active_client = client or llm_client

    compact_db = {
        'role_ko': ROLE_KO[req.primary_role],
        'best_style': (guide_role['playbook'] or {}).get('best_style'),
        'best_style_wr': (guide_role['playbook'] or {}).get('best_style_win_rate_pct'),
        'worst_style': (guide_role['playbook'] or {}).get('worst_style'),
        'worst_style_wr': (guide_role['playbook'] or {}).get('worst_style_win_rate_pct'),
        'recommended_pool': fallback['recommended_champions'],
        'caution_champions': [c.get('champion_ko') for c in guide_role['caution'][:4]],
        'habit_ref': fallback['habit'],
    }
    system_prompt = (
        '너는 리그 오브 레전드 아이언~골드(아브실골) 전담 등반 코치다. '
        '플레이어의 최근 경기 요약과 KR 97,000경기 DB 요약을 연결해 바로 실행할 수 있는 한국어 등반 처방전을 만든다. '
        '입력에 없는 수치나 숨은 MMR 점수를 지어내지 말고, 쉬운 롤 용어로 자연스럽게 써라. '
        '반드시 다음 키만 포함한 JSON 객체로만 답하라: '
        '{"diagnosis": "가장 먼저 고칠 핵심 병목 1문장", "pool_plan": "챔프 풀 조정 제안 1~2문장", '
        '"focus_points": ["실행 포인트 1", "실행 포인트 2", "실행 포인트 3"], "habit": "다음 10판 고정 습관 1문장"}'
    )
    messages = [
        {'role': 'system', 'content': system_prompt},
        {
            'role': 'user',
            'content': json.dumps(
                {'player_recent': req.model_dump(exclude_none=True), 'kr_97k_db': compact_db},
                ensure_ascii=False,
                separators=(',', ':'),
            ),
        },
    ]

    try:
        parsed, backend = await active_client.chat_json(messages, max_tokens=480, temperature=0.2)
        diagnosis = _clean_sentence(parsed.get('diagnosis'), 180)
        pool_plan = _clean_sentence(parsed.get('pool_plan'), 220)
        raw_pts = parsed.get('focus_points')
        focus_points = (
            [_clean_sentence(p, 180) for p in raw_pts if isinstance(p, str) and _clean_sentence(p)]
            if isinstance(raw_pts, list)
            else []
        )
        habit = _clean_sentence(parsed.get('habit'), 140)
        blob = ' '.join([diagnosis, pool_plan, *focus_points, habit])
        if not diagnosis or not pool_plan or len(focus_points) < 2 or not habit or _contains_banned(blob):
            raise ValueError('등반 처방전 검증 실패')
        return {
            'diagnosis': diagnosis,
            'pool_plan': pool_plan,
            'focus_points': focus_points[:3],
            'habit': habit,
            'recommended_champions': fallback['recommended_champions'],
            'mode': 'local_llm',
            'model': backend.model,
            'provider': backend.provider,
        }
    except Exception as error:
        logger.debug('Climb plan using deterministic grounded fallback: %s', error)
        return fallback


# ---------------------------------------------------------------------------
# 3. Grounded RAG Q&A Coach (97,000-Match KR DB + Catalog + Active Match)
# ---------------------------------------------------------------------------


def _detect_roles(question: str, explicit_role: str | None) -> list[str]:
    found: list[str] = []
    if explicit_role and explicit_role in ROLE_KO:
        found.append(explicit_role)
    low = question.lower()
    for code, keywords in ROLE_KEYWORDS:
        if any(kw in low for kw in keywords) and code not in found:
            found.append(code)
    return found[:2]


def _detect_champions(question: str, explicit_id: str | None) -> list[dict[str, Any]]:
    cat = catalogue().get('champions', [])
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    if explicit_id:
        for ch in cat:
            if ch['id'] == explicit_id:
                found.append(ch)
                seen.add(ch['id'])
                break
    low = question.lower()
    # Longer names first so '미스 포츈' matches before short substrings
    for ch in sorted(cat, key=lambda c: len(c.get('name', '')), reverse=True):
        if ch['id'] in seen:
            continue
        ko = str(ch.get('name', '')).strip()
        en = str(ch.get('id', '')).lower()
        if (len(ko) >= 2 and ko in question) or (len(en) >= 3 and re.search(rf'\b{re.escape(en)}\b', low)):
            found.append(ch)
            seen.add(ch['id'])
            if len(found) >= 3:
                break
    return found


def _build_rag_context(req: AskCoachInput) -> tuple[dict[str, Any], list[str]]:
    guide = load_low_elo_guide() or {}
    sources: list[str] = []
    rag: dict[str, Any] = {}

    roles = _detect_roles(req.question, req.role)
    if not roles and req.match_context is not None:
        roles = [req.match_context.role]
    champs = _detect_champions(req.question, req.champion_id)

    if champs:
        champ_facts = []
        for ch in champs:
            entry = _lookup_champ_in_guide(ch['id'], roles[0] if roles else None)
            item: dict[str, Any] = {
                'id': ch['id'],
                'name': ch['name'],
                'tags': ch.get('tags', []),
                'difficulty': (ch.get('info') or {}).get('difficulty'),
            }
            if entry:
                item.update(
                    {
                        'role': entry['role_ko'],
                        'tier': entry['tier'],
                        'rank_in_role': entry['rank_in_role'],
                        'suitability_score': entry['suitability_score'],
                        'kr_win_rate_pct': entry['kr_win_rate_pct'],
                        'recent6_delta_pp': entry.get('recent6_delta_pp'),
                        'kr_pick_rate_pct': entry['kr_pick_rate_pct'],
                        'live_silver_ban_rate_pct': entry.get('live_silver_ban_rate_pct'),
                        'kr_trap_watch': entry.get('kr_trap_watch'),
                        'reason': entry.get('reason'),
                    }
                )
                sources.append(f'{ch["name"]} 아브실골 {entry["role_ko"]} 평가 ({entry["tier"]}티어)')
                if entry['role'] not in roles:
                    roles.append(entry['role'])
            else:
                sources.append(f'{ch["name"]} 공식 챔피언 정보')
            champ_facts.append(item)
        rag['champions'] = champ_facts

    if roles:
        role_facts = []
        for r in roles[:2]:
            pb = (guide.get('playbooks') or {}).get(r)
            tiers = (guide.get('tiers_by_role') or {}).get(r) or []
            caution = (guide.get('caution_by_role') or {}).get(r) or []
            if not pb and not tiers:
                continue
            role_facts.append(
                {
                    'role_ko': ROLE_KO[r],
                    'top_picks': [
                        {
                            'name': t['champion_ko'],
                            'tier': t['tier'],
                            'score': t['suitability_score'],
                            'wr': t['kr_win_rate_pct'],
                            'diff': t['difficulty'],
                            'ban': t.get('live_silver_ban_rate_pct'),
                        }
                        for t in tiers[:5]
                    ],
                    'easy_picks': [
                        {
                            'name': t['champion_ko'],
                            'tier': t['tier'],
                            'wr': t['kr_win_rate_pct'],
                            'diff': t['difficulty'],
                        }
                        for t in tiers
                        if t['tier'] in ('S', 'A') and (t.get('difficulty') or 10) <= 3
                    ][:3],
                    'caution_picks': [
                        {
                            'name': c['champion_ko'],
                            'wr': c['kr_win_rate_pct'],
                            'pick': c['kr_pick_rate_pct'],
                            'diff': c['difficulty'],
                        }
                        for c in caution[:3]
                    ],
                    'winning_rule': (pb or {}).get('winning_rule'),
                    'failure_trap': (pb or {}).get('failure_trap'),
                    'phases': (pb or {}).get('phases', []),
                    'habit': (pb or {}).get('deliberate_practice_habit'),
                }
            )
            sources.append(f'KR 시즌 16 97,000경기 {ROLE_KO[r]} 티어·공략 DB')
        if role_facts:
            rag['roles'] = role_facts

    if req.match_context is not None:
        rag['active_match'] = req.match_context.model_dump(exclude_none=True)
        sources.append(f'현재 경기 ({req.match_context.champion_name} · {ROLE_KO[req.match_context.role]})')

    if not sources:
        # Provide high-level KR meta snapshot across all 5 roles so general questions stay grounded
        summary_by_role = {}
        for r in ('TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT'):
            tiers = (guide.get('tiers_by_role') or {}).get(r) or []
            if tiers:
                summary_by_role[ROLE_KO[r]] = [
                    f'{t["champion_ko"]}({t["tier"]} · {t["kr_win_rate_pct"]:.1f}%)' for t in tiers[:3]
                ]
        rag['all_role_top3'] = summary_by_role
        sources.append('KR 시즌 16 97,000경기 전 포지션 추천 DB')

    return rag, list(dict.fromkeys(sources))


def _deterministic_coach_answer(req: AskCoachInput, rag: dict[str, Any], sources: list[str]) -> dict[str, Any]:
    q = req.question
    lines: list[str] = []
    action_tip = '추천 티어표에서 난이도 4 이하 주력 2~3챔프를 골라 10판 동안 집중해 보세요.'

    # Match-specific question
    if req.match_context is not None and any(k in q for k in ('방금', '이 판', '이번 판', '왜 졌', '복기', '문제')):
        brief = _deterministic_match_brief(req.match_context)
        answer_text = '\n'.join([brief['headline'], *[f'• {b}' for b in brief['bullets']]])
        return {
            'answer': answer_text,
            'action_tip': brief['next_action'],
            'sources': sources,
            'mode': 'grounded_summary',
            'model': None,
            'provider': None,
        }

    # Champion-specific facts
    for ch in rag.get('champions', []):
        if ch.get('tier'):
            ban_txt = (
                f', 실버 밴률 {ch["live_silver_ban_rate_pct"]:.1f}%'
                if ch.get('live_silver_ban_rate_pct') is not None
                else ''
            )
            lines.append(
                f'{ch["name"]}({ch["role"]})은 아브실골 {ch["tier"]}티어(#{ch["rank_in_role"]} · 추천 {ch["suitability_score"]:.1f}점)이며 '
                f'KR 시즌 16 승률 {ch["kr_win_rate_pct"]:.1f}%{ban_txt}, 조작 난이도 {ch["difficulty"]}/10입니다.'
            )
            if ch.get('kr_trap_watch'):
                lines.append(f'{ch["name"]}은 인기가 높지만 손이 많이 가고 평균 승률이 낮은 주의 픽입니다.')
        else:
            lines.append(
                f'{ch["name"]}은 현재 KR 97,000경기 주력 티어 집계 표본이 적어 도감 기본 능력치와 스킬 구성을 함께 참고하세요.'
            )

    # Role-specific facts
    for rf in rag.get('roles', []):
        wants_easy = any(k in q for k in ('쉬운', '입문', '초보', '간단', '난이도'))
        wants_caution = any(k in q for k in ('주의', '피할', '함정', '저승률', '대신'))
        picks = rf['easy_picks'] if (wants_easy and rf.get('easy_picks')) else rf['top_picks'][:3]
        if picks:
            pick_str = ', '.join(
                f'{p["name"]}({p["tier"]}티어 · 승률 {p["wr"]:.1f}% · 난이도 {p["diff"]})' for p in picks
            )
            label = '익히기 쉬운 추천 픽' if wants_easy else '아브실골 상위 추천 픽'
            lines.append(f'{rf["role_ko"]} {label}은 {pick_str}입니다.')
        if wants_caution and rf.get('caution_picks'):
            c_str = ', '.join(f'{c["name"]}(승률 {c["wr"]:.1f}% · 난이도 {c["diff"]})' for c in rf['caution_picks'])
            lines.append(f'반대로 자주 나오지만 승률이 낮은 주의 픽은 {c_str}입니다.')
        if rf.get('winning_rule') and not lines:
            lines.append(rf['winning_rule'])
        elif rf.get('failure_trap') and any(k in q for k in ('운영', '어떻게', '팁', '라인전', '버텨', '이기는')):
            if rf.get('winning_rule'):
                lines.append(rf['winning_rule'])
            lines.append(f'자주 나오는 실수: {rf["failure_trap"]}')
        if rf.get('habit'):
            action_tip = re.sub(r'^10판\s*(?:고정\s*)?습관:\s*', '', rf['habit']).strip()

    if not lines and rag.get('all_role_top3'):
        lines.append('포지션별 KR 시즌 16 아브실골 상위 추천 픽입니다.')
        for role_ko, picks in rag['all_role_top3'].items():
            lines.append(f'• {role_ko}: {", ".join(picks)}')

    return {
        'answer': '\n'.join(lines),
        'action_tip': action_tip,
        'sources': sources,
        'mode': 'grounded_summary',
        'model': None,
        'provider': None,
    }


async def answer_coach_question(
    req: AskCoachInput,
    client: LocalLLMClient | None = None,
) -> dict[str, Any]:
    """Answer an Iron-Gold player's question strictly grounded in our 97,000-match KR DB & match data."""
    rag, sources = _build_rag_context(req)
    fallback = _deterministic_coach_answer(req, rag, sources)
    active_client = client or llm_client

    system_prompt = (
        '너는 리그 오브 레전드 아이언~골드(아브실골) 유저를 돕는 한국어 코치다. '
        '반드시 함께 제공되는 우리 자체 DB(KR 시즌 16 97,000경기 집계·포지션 공략·현재 경기 요약)에 있는 수치와 사실만 근거로 답하라. '
        '외부 사이트 이름(OP.GG 등)이나 숨은 MMR, 제공되지 않은 수치를 절대 지어내지 마라. '
        '질문에 대해 핵심 결론부터 3~5문장으로 명확하고 친절하게 답하고, 바로 적용할 행동 팁 1개를 덧붙여라. '
        '반드시 다음 키만 포함한 JSON 객체로만 답하라: '
        '{"answer": "한국어 답변 본문", "action_tip": "바로 써먹을 실행 팁 1문장"}'
    )
    messages = [
        {'role': 'system', 'content': system_prompt},
        {
            'role': 'user',
            'content': json.dumps(
                {'question': req.question, 'grounded_db': rag},
                ensure_ascii=False,
                separators=(',', ':'),
            ),
        },
    ]

    try:
        parsed, backend = await active_client.chat_json(messages, max_tokens=500, temperature=0.25)
        ans = _clean_sentence(parsed.get('answer'), 700)
        tip = _clean_sentence(parsed.get('action_tip'), 160)
        if not ans or len(ans) < 12 or _contains_banned(ans + ' ' + tip):
            raise ValueError('Q&A 코치 응답 검증 실패')
        return {
            'answer': ans,
            'action_tip': tip or fallback['action_tip'],
            'sources': sources,
            'mode': 'local_llm',
            'model': backend.model,
            'provider': backend.provider,
        }
    except Exception as error:
        logger.debug('Coach Q&A using deterministic grounded fallback: %s', error)
        return fallback
