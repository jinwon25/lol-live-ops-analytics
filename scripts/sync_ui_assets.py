"""공식 챔피언 초상·게임 아이콘과 고정 버전 Tabler 아이콘을 로컬에 보관한다."""

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'web' / 'images'
TABLER_VERSION = '3.46.0'
CDRAGON_BASE = 'https://raw.communitydragon.org/latest/plugins'
RANKED_TIERS = (
    'iron',
    'bronze',
    'silver',
    'gold',
    'platinum',
    'emerald',
    'diamond',
    'master',
    'grandmaster',
    'challenger',
)
POSITION_ICONS = {
    'TOP': 'top',
    'JUNGLE': 'jungle',
    'MID': 'middle',
    'BOT': 'bottom',
    'SUPPORT': 'utility',
}
SUMMONER_RIFT_SPELL_KEYS = frozenset({'1', '3', '4', '6', '7', '11', '12', '14', '21'})
CORE_LOCAL_ITEMS = ('3340', '1055', '1054', '3363', '3006', '3042', '3078', '3158', '3153', '3031', '3036')


def fetch(url):
    with urlopen(Request(url, headers={'User-Agent': 'LoL-Insight-Notes-Assets/1.0'}), timeout=30) as response:
        return response.read()


def main():
    catalogue = json.loads((ROOT / 'service/data/catalogue.json').read_text(encoding='utf-8'))
    version = catalogue['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('정적 자료 버전을 확인하세요.')
    base = f'https://ddragon.leagueoflegends.com/cdn/{version}'
    jobs = []
    for champion in catalogue['champions']:
        champion_id = champion['id']
        if not re.fullmatch(r'[A-Za-z0-9]{1,40}', champion_id):
            raise ValueError('공식 챔피언 ID를 확인하세요.')
        jobs.append((f'champions/{champion_id}.png', f'{base}/img/champion/{champion_id}.png', 'Riot Games'))
    items = json.loads(fetch(f'{base}/data/ko_KR/item.json'))['data']
    for item_id in CORE_LOCAL_ITEMS:
        if item_id in items:
            jobs.append((f'game/{item_id}.png', f'{base}/img/item/{items[item_id]["image"]["full"]}', 'Riot Games'))
    jobs.append(('game/SummonerFlash.png', f'{base}/img/spell/SummonerFlash.png', 'Riot Games'))

    # Sync Summoner's Rift spells mapped by numeric spell key for O(1) Match-V5 lookup.
    spells = json.loads(fetch(f'{base}/data/ko_KR/summoner.json'))['data']
    for spell in spells.values():
        spell_key = str(spell.get('key', ''))
        image_name = spell.get('image', {}).get('full', '')
        if spell_key in SUMMONER_RIFT_SPELL_KEYS and re.fullmatch(r'[A-Za-z0-9_.-]+\.png', image_name):
            jobs.append((f'spells/{spell_key}.png', f'{base}/img/spell/{image_name}', 'Riot Games'))

    # Sync Rune Style trees and Keystone runes mapped by numeric perk/style ID.
    rune_trees = json.loads(fetch(f'{base}/data/ko_KR/runesReforged.json'))
    for tree in rune_trees:
        tree_id = tree.get('id')
        tree_icon = tree.get('icon', '')
        if isinstance(tree_id, int) and tree_icon.endswith('.png'):
            jobs.append(
                (f'runes/{tree_id}.png', f'https://ddragon.leagueoflegends.com/cdn/img/{tree_icon}', 'Riot Games')
            )
        slots = tree.get('slots') or []
        if slots and isinstance(slots[0], dict):
            for keystone in slots[0].get('runes', []):
                ks_id = keystone.get('id')
                ks_icon = keystone.get('icon', '')
                if isinstance(ks_id, int) and ks_icon.endswith('.png'):
                    jobs.append(
                        (f'runes/{ks_id}.png', f'https://ddragon.leagueoflegends.com/cdn/img/{ks_icon}', 'Riot Games')
                    )

    # Sync official Ranked Tier Emblems and Position Icons via CommunityDragon.
    for tier_slug in RANKED_TIERS:
        jobs.append(
            (
                f'tiers/{tier_slug.upper()}.png',
                f'{CDRAGON_BASE}/rcp-fe-lol-shared-components/global/default/{tier_slug}.png',
                'Riot Games / CommunityDragon',
            )
        )
    for role_code, pos_slug in POSITION_ICONS.items():
        jobs.append(
            (
                f'positions/{role_code}.png',
                f'{CDRAGON_BASE}/rcp-fe-lol-clash/global/default/assets/images/position-selector/positions/icon-position-{pos_slug}.png',
                'Riot Games / CommunityDragon',
            )
        )
    for icon in [
        'notebook',
        'layout-dashboard',
        'users',
        'swords',
        'message-circle',
        'search',
        'arrow-right',
        'chart-line',
        'target',
        'download',
        'chevron-right',
        'check',
        'clock',
        'book-2',
    ]:
        jobs.append(
            (
                f'icons/{icon}.svg',
                f'https://raw.githubusercontent.com/tabler/tabler-icons/v{TABLER_VERSION}/icons/outline/{icon}.svg',
                'Tabler Icons / MIT',
            )
        )
    jobs.append(
        (
            'icons/LICENSE',
            f'https://raw.githubusercontent.com/tabler/tabler-icons/v{TABLER_VERSION}/LICENSE',
            'Tabler Icons / MIT',
        )
    )

    def save(job):
        path, url, owner = job
        target = DEST / path
        data = fetch(url)
        if path.endswith('.png') and not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError(f'PNG 검증 실패: {path}')
        if path.endswith('.svg') and b'<svg' not in data:
            raise ValueError(f'SVG 검증 실패: {path}')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {
            'path': path,
            'source': url,
            'owner': owner,
            'bytes': len(data),
            'sha256': hashlib.sha256(data).hexdigest(),
        }

    with ThreadPoolExecutor(max_workers=12) as executor:
        entries = list(executor.map(save, jobs))
    manifest = {
        'version': version,
        'tabler_version': TABLER_VERSION,
        'reference': 'https://developer.riotgames.com/docs/lol#data-dragon',
        'assets': entries,
    }
    (DEST / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Assets: {len(entries)} / {sum(e["bytes"] for e in entries):,} bytes')
    print(json.dumps({item_id: items[item_id]['name'] for item_id in ['3340', '1055', '1054']}, ensure_ascii=True))


if __name__ == '__main__':
    main()
