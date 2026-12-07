"""Runtime loader and query interface for the Iron-Gold tier & strategy guide.

Reads the PII-free aggregated artifact `service/data/low_elo_guide.json` with automatic
mtime-based hot-reload (matching `service/evidence.py` catalogue hot-reload semantics).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GUIDE_PATH = ROOT / 'service' / 'data' / 'low_elo_guide.json'
DEFAULT_CATALOGUE_PATH = ROOT / 'service' / 'data' / 'catalogue.json'

VALID_ROLES = frozenset({'TOP', 'JUNGLE', 'MID', 'BOT', 'SUPPORT'})
VALID_STYLES = frozenset({'팀 캐리형', '앞선 교전형', '시야 운영형', '팀 보조형'})
VALID_TIERS = frozenset({'S', 'A', 'B', 'C'})

_guide_cache: dict[str, Any] = {'path': None, 'mtime_ns': None, 'data': None}


def _patch_sync_status(data: dict[str, Any], catalogue_path: Path = DEFAULT_CATALOGUE_PATH) -> dict[str, Any]:
    """Compare generated guide patch metadata against the live synced catalogue."""
    sources = data.get('sources', {})
    guide_cat_version = str(sources.get('catalogue_version', ''))
    guide_cat_patch = str(sources.get('catalogue_patch') or '.'.join(guide_cat_version.split('.')[:2]))
    live_meta_patch = str(sources.get('live_meta_patch', ''))
    live_meta_status = str(sources.get('live_meta_status', 'unknown'))

    static_version = guide_cat_version
    static_patch = guide_cat_patch
    if catalogue_path.is_file():
        try:
            cat_version = str(json.loads(catalogue_path.read_text(encoding='utf-8')).get('version', ''))
            if cat_version:
                static_version = cat_version
                static_patch = '.'.join(cat_version.split('.')[:2])
        except (OSError, ValueError):
            pass

    stale = bool(static_patch and guide_cat_patch and static_patch != guide_cat_patch)
    return {
        'static_version': static_version,
        'static_patch': static_patch,
        'guide_catalogue_version': guide_cat_version,
        'guide_catalogue_patch': guide_cat_patch,
        'live_meta_patch': live_meta_patch,
        'live_meta_status': live_meta_status,
        'stale': stale,
    }


def load_low_elo_guide(path: Path = DEFAULT_GUIDE_PATH) -> dict[str, Any] | None:
    """Load and cache `low_elo_guide.json`, hot-reloading whenever file mtime changes."""
    if not path.is_file():
        return None
    mtime_ns = path.stat().st_mtime_ns
    if _guide_cache['path'] != path or _guide_cache['mtime_ns'] != mtime_ns or _guide_cache['data'] is None:
        loaded = json.loads(path.read_text(encoding='utf-8'))
        _guide_cache['path'] = path
        _guide_cache['mtime_ns'] = mtime_ns
        _guide_cache['data'] = loaded
    return _guide_cache['data']


def _unavailable_response(reason: str = '아브실골 특화 가이드 파일을 확인할 수 없습니다.') -> dict[str, Any]:
    return {
        'available': False,
        'reason': reason,
        'caveats': [
            '가이드 파일 생성 명령: python src/build_low_elo_guide.py',
        ],
    }


def _filter_role_map(
    mapping: dict[str, list[dict[str, Any]]],
    *,
    role: str | None = None,
    style: str | None = None,
    tier: str | None = None,
    low_ban_only: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    roles = [role] if role else list(mapping.keys())
    result: dict[str, list[dict[str, Any]]] = {}
    for current_role in roles:
        items = list(mapping.get(current_role, []))
        if style:
            items = [x for x in items if style in x.get('compatible_styles', [])]
        if tier:
            items = [x for x in items if x.get('tier') == tier]
        if low_ban_only:
            items = [
                x
                for x in items
                if x.get('live_silver_ban_rate_pct') is None or float(x['live_silver_ban_rate_pct']) < 15.0
            ]
        result[current_role] = items
    return result


def get_tier_list(
    *,
    role: str | None = None,
    style: str | None = None,
    tier: str | None = None,
    low_ban_only: bool = False,
    path: Path = DEFAULT_GUIDE_PATH,
) -> dict[str, Any]:
    """Return Iron-Gold specialized champion tier candidates and KR caution picks."""
    data = load_low_elo_guide(path)
    if data is None:
        return _unavailable_response()

    filtered_tiers = _filter_role_map(
        data['tiers_by_role'], role=role, style=style, tier=tier, low_ban_only=low_ban_only
    )
    filtered_caution = _filter_role_map(data['caution_by_role'], role=role, style=style)

    return {
        'available': True,
        'version': data['version'],
        'generated_at': data['generated_at'],
        'target_audience': data['target_audience'],
        'filters': {'role': role, 'style': style, 'tier': tier, 'low_ban_only': low_ban_only},
        'sources': data['sources'],
        'patch_sync': _patch_sync_status(data),
        'methodology': data['methodology'],
        'summary': {
            'matched_champions': sum(len(v) for v in filtered_tiers.values()),
            'matched_caution_picks': sum(len(v) for v in filtered_caution.values()),
        },
        'tiers_by_role': filtered_tiers,
        'caution_by_role': filtered_caution,
        'caveats': data['caveats'],
    }


def get_strategy_playbook(
    *,
    role: str | None = None,
    style: str | None = None,
    path: Path = DEFAULT_GUIDE_PATH,
) -> dict[str, Any]:
    """Return empirical role strategy playbooks backed by 96,997-match KR v2 and tempo marts."""
    data = load_low_elo_guide(path)
    if data is None:
        return _unavailable_response()

    roles = [role] if role else list(data['playbooks'].keys())
    selected_playbooks: dict[str, dict[str, Any]] = {}
    for current_role in roles:
        pb = dict(data['playbooks'][current_role])
        if style:
            matched_champs = [
                x
                for x in data['tiers_by_role'].get(current_role, [])
                if x['tier'] in ('S', 'A') and style in x.get('compatible_styles', [])
            ][:5]
            pb['style_matched_champions'] = [
                {
                    'champion_id': x['champion_id'],
                    'champion_ko': x['champion_ko'],
                    'tier': x['tier'],
                    'suitability_score': x['suitability_score'],
                    'kr_win_rate_pct': x['kr_win_rate_pct'],
                    'difficulty': x['difficulty'],
                }
                for x in matched_champs
            ]
        selected_playbooks[current_role] = pb

    return {
        'available': True,
        'version': data['version'],
        'generated_at': data['generated_at'],
        'target_audience': data['target_audience'],
        'filters': {'role': role, 'style': style},
        'sources': data['sources'],
        'patch_sync': _patch_sync_status(data),
        'tempo_and_flow': data['tempo_and_flow'],
        'playbooks': selected_playbooks,
        'caveats': data['caveats'],
    }


def get_full_guide(
    *,
    role: str | None = None,
    style: str | None = None,
    path: Path = DEFAULT_GUIDE_PATH,
) -> dict[str, Any]:
    """Return the combined Iron-Gold tier list and role strategy playbook payload."""
    data = load_low_elo_guide(path)
    if data is None:
        return _unavailable_response()

    tier_res = get_tier_list(role=role, style=style, path=path)
    strat_res = get_strategy_playbook(role=role, style=style, path=path)
    return {
        'available': True,
        'version': data['version'],
        'generated_at': data['generated_at'],
        'target_audience': data['target_audience'],
        'filters': {'role': role, 'style': style},
        'sources': data['sources'],
        'patch_sync': _patch_sync_status(data),
        'methodology': data['methodology'],
        'summary': data['summary'],
        'tempo_and_flow': data['tempo_and_flow'],
        'tiers_by_role': tier_res['tiers_by_role'],
        'caution_by_role': tier_res['caution_by_role'],
        'playbooks': strat_res['playbooks'],
        'caveats': data['caveats'],
    }
