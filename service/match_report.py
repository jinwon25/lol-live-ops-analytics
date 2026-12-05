"""Explainable per-match summary with observation-driven focus selection.

Never invents peer percentiles or asserts causal blame from post-game totals alone.
"""

from __future__ import annotations

from typing import Any

from service.review import FOCUSES

EXCESS_DEATH_SHARE_THRESHOLD = 0.25
CONVERSION_HIGH_GOLD_SHARE = 0.23
CONVERSION_DEFICIT_THRESHOLD = -0.02
LOW_KP_BY_ROLE: dict[str, float] = {
    'TOP': 0.25,
    'JUNGLE': 0.40,
    'MID': 0.35,
    'BOT': 0.35,
    'SUPPORT': 0.40,
}
LOW_VISION_SHARE_BY_ROLE: dict[str, float] = {
    'TOP': 0.10,
    'JUNGLE': 0.14,
    'MID': 0.10,
    'BOT': 0.09,
    'SUPPORT': 0.32,
}


def _safe_share(value: Any, total: Any) -> float | None:
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isinstance(total, (int, float))
        and not isinstance(total, bool)
        and total > 0
        and value >= 0
    ):
        return float(value) / float(total)
    return None


def _select_focus_id(
    role: str,
    *,
    kp: float | None,
    gold_share: float | None,
    damage_share: float | None,
    vision_share: float | None,
    death_share: float | None,
) -> tuple[str, str | None]:
    """Choose one of the 4 established review focuses from observed match proportions."""
    if death_share is not None and death_share >= EXCESS_DEATH_SHARE_THRESHOLD:
        return 'fight_setup', f'팀 전체 데스의 {death_share * 100:.1f}%가 집중되어 교전 진입 전 점검을 우선 제안합니다.'
    low_vision = LOW_VISION_SHARE_BY_ROLE.get(role, 0.10)
    if vision_share is not None and vision_share < low_vision:
        return 'vision', f'팀 내 시야 비중({vision_share * 100:.1f}%)이 낮아 시야 준비 장면을 우선 제안합니다.'
    if (
        gold_share is not None
        and damage_share is not None
        and gold_share >= CONVERSION_HIGH_GOLD_SHARE
        and (damage_share - gold_share) <= CONVERSION_DEFICIT_THRESHOLD
    ):
        return (
            'resource',
            f'팀 골드 비중({gold_share * 100:.1f}%) 대비 피해 비중({damage_share * 100:.1f}%)이 낮아 자원 활용을 우선 제안합니다.',
        )
    low_kp = LOW_KP_BY_ROLE.get(role, 0.35)
    if kp is not None and kp < low_kp:
        return 'fight_setup', f'킬 관여율({kp * 100:.1f}%)이 낮아 오브젝트·교전 합류 타이밍을 우선 제안합니다.'
    default_focus = 'vision' if role in {'SUPPORT', 'JUNGLE'} else 'resource'
    return default_focus, None


def match_report(item: dict[str, Any]) -> dict[str, Any]:
    minutes = item['duration_minutes']
    kp = (item['kills'] + item['assists']) / item['team_kills'] if item['team_kills'] else None
    damage_share = _safe_share(item.get('damage'), item.get('team_damage'))
    gold_share = _safe_share(item.get('gold'), item.get('team_gold'))
    vision_share = _safe_share(item.get('vision'), item.get('team_vision'))
    death_share = _safe_share(item.get('deaths'), item.get('team_deaths'))

    metrics = {
        'gpm': round(item['gold'] / minutes, 1),
        'dpm': round(item['damage'] / minutes, 1),
        'vision_per_minute': round(item['vision'] / minutes, 2),
        'kill_participation': round(kp, 3) if kp is not None else None,
        'cs_per_minute': round(item['cs'] / minutes, 2) if item.get('cs') is not None else None,
        'damage_share': round(damage_share, 3) if damage_share is not None else None,
    }
    focus_id, focus_reason = _select_focus_id(
        item['role'],
        kp=kp,
        gold_share=gold_share,
        damage_share=damage_share,
        vision_share=vision_share,
        death_share=death_share,
    )
    focus = FOCUSES[focus_id]

    facts = [f"{minutes:g}분 동안 골드 {item['gold']:,}, 챔피언 피해량 {item['damage']:,}을 기록했습니다."]
    if kp is None:
        facts.append('팀 킬이 0이라 킬 관여율은 계산할 수 없습니다.')
    else:
        facts.append(
            f"팀 {item['team_kills']}킬 중 킬·도움으로 {item['kills'] + item['assists']}회 관여했습니다 ({kp * 100:.1f}%)."
        )
    share_parts = []
    if gold_share is not None:
        share_parts.append(f'골드 {gold_share * 100:.1f}%')
    if damage_share is not None:
        share_parts.append(f'딜 {damage_share * 100:.1f}%')
    if vision_share is not None:
        share_parts.append(f'시야 {vision_share * 100:.1f}%')
    if share_parts:
        facts.append('우리 팀 안에서의 비중은 ' + ' · '.join(share_parts) + '입니다.')
    if focus_reason:
        facts.append(focus_reason)
    if item.get('deaths') is not None:
        death_note = f" (팀 전체 데스의 {death_share * 100:.1f}%)" if death_share is not None else ''
        facts.append(
            f"데스 {item['deaths']}회{death_note}를 기록했습니다. 위치·시점·교환 이득은 종료 수치만으로 판단할 수 없습니다."
        )

    return {
        'version': 1,
        'metrics': metrics,
        'facts': facts,
        'focus': {'id': focus_id, 'label': focus['label']},
        'questions': [focus['observation'], focus['hypothesis']],
        'next_step': focus['action'],
        'peer_percentile': None,
        'limitations': [
            '핵심 요약은 공식 Match-V5 종료 수치로 만듭니다. 시간대별 흐름은 별도 공식 타임라인이며 리플레이 장면 분석은 포함하지 않습니다.',
            '현재 랭크를 경기 당시 티어로 대체하지 않습니다. 동티어 점수·승패 원인은 산출하지 않습니다.',
        ],
    }
