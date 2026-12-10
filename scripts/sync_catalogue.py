"""API 키 없이 공식 한국어 챔피언 정적 자료를 갱신한다. 경기 통계 수집과 별개다."""

import argparse
import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://ddragon.leagueoflegends.com'


def fetch(url):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', help='생략하면 공식 KR realm의 챔피언 버전')
    args = parser.parse_args()
    realm_url = BASE + '/realms/kr.json'
    version = args.version or fetch(realm_url)['n']['champion']
    if version not in fetch(BASE + '/api/versions.json'):
        raise SystemExit('공식 버전 목록에 없는 버전입니다.')
    url = f'{BASE}/cdn/{version}/data/ko_KR/champion.json'
    raw = fetch(url)
    item_names: dict[str, str] = {}
    rune_names: dict[str, str] = {}
    spell_names: dict[str, str] = {}
    try:
        items_raw = fetch(f'{BASE}/cdn/{version}/data/ko_KR/item.json').get('data', {})
        item_names = {
            str(k): str(v.get('name', '')) for k, v in items_raw.items() if isinstance(v, dict) and v.get('name')
        }
    except Exception:
        pass
    try:
        for tree in fetch(f'{BASE}/cdn/{version}/data/ko_KR/runesReforged.json'):
            if isinstance(tree, dict) and isinstance(tree.get('id'), int) and tree.get('name'):
                rune_names[str(tree['id'])] = str(tree['name'])
            for slot in tree.get('slots') or []:
                for rune in slot.get('runes') or []:
                    if isinstance(rune, dict) and isinstance(rune.get('id'), int) and rune.get('name'):
                        rune_names[str(rune['id'])] = str(rune['name'])
    except Exception:
        pass
    try:
        spells_raw = fetch(f'{BASE}/cdn/{version}/data/ko_KR/summoner.json').get('data', {})
        for sp in spells_raw.values():
            if isinstance(sp, dict) and sp.get('key') and sp.get('name'):
                spell_names[str(sp['key'])] = str(sp['name'])
    except Exception:
        pass
    result = {
        'version': version,
        'locale': 'ko_KR',
        'realm': 'KR',
        'checked_at': datetime.now(UTC).isoformat(),
        'source_url': url,
        'realm_url': realm_url,
        'source_sha256': sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        'champions': [
            {k: champ[k] for k in ['id', 'key', 'name', 'tags', 'info', 'stats']} for champ in raw['data'].values()
        ],
        'item_names': item_names,
        'rune_names': rune_names,
        'spell_names': spell_names,
    }
    path = ROOT / 'service/data/catalogue.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'공식 챔피언 정적 자료: {version}, {len(result["champions"])}개. 경기 통계 변경 없음.')


if __name__ == '__main__':
    main()
