"""공개 데모용 합성 전적. Riot API를 호출하지 않고 실제 정규화·리포트·타임라인 분석 경로를 그대로 탄다.

실존 플레이어 데이터가 아니며, 샘플 계정 하나만 조회할 수 있게 해 입력한 실제 ID에 가짜 전적이 붙지 않도록 한다.
"""

from __future__ import annotations

import random
from typing import Any

from service.riot import RiotError, RiotGateway

DEMO_GAME_NAME = '샘플소환사'
DEMO_TAG_LINE = 'DEMO'
DEMO_MATCH_COUNT = 10
DEMO_GAME_VERSION = '16.23.1.1'
DEMO_LATEST_END_MS = 1_796_000_000_000
DEMO_MATCH_ID_BASE = 9_000_000_000  # Riot 경기 ID 형식(KR_숫자)을 따르되 합성 경기임을 구분하는 대역

POSITIONS = ['TOP', 'JUNGLE', 'MIDDLE', 'BOTTOM', 'UTILITY']
SELF_INDEX = 3  # 샘플 계정은 원딜(BOTTOM)
SELF_CHAMPIONS = [222, 222, 81, 222, 202, 81, 222, 145, 222, 81]
ALLY_CHAMPIONS = [86, 59, 99, 0, 89]  # 원딜 자리(0)는 SELF_CHAMPIONS로 채운다
ENEMY_TEAMS = [[266, 64, 103, 51, 412], [84, 121, 7, 498, 117], [24, 254, 238, 21, 111]]
RESULTS = [False, False, False, True, True, False, True, True, False, True]
SUMMONERS = (4, 7)
ITEMS = [3031, 3006, 3094, 3036, 0, 1055, 3363]
# 귀환마다 사는 아이템 묶음(시작 → 부품 → 완성). 데모 화면의 구매 기록용.
SHOP_BUNDLES = [[1055, 2003], [1038, 1001], [3031], [3006, 1037], [3094], [3036]]
PERKS = {'styles': [{'style': 8000, 'selections': [{'perk': 8008}]}, {'style': 8100}]}


def _participant(rng: random.Random, pid: int, team: int, champion: int, position: str, win: bool) -> dict[str, Any]:
    return {
        'participantId': pid,
        'puuid': f'demo-{pid}',
        'teamId': team,
        'championId': champion,
        'teamPosition': position,
        'win': win,
        'kills': rng.randint(1, 12),
        'deaths': rng.randint(1, 9),
        'assists': rng.randint(2, 14),
        'goldEarned': rng.randint(8500, 15500),
        'totalDamageDealtToChampions': rng.randint(9000, 32000),
        'totalDamageTaken': rng.randint(12000, 30000),
        'visionScore': rng.randint(10, 45),
        'totalMinionsKilled': rng.randint(120, 240),
        'neutralMinionsKilled': rng.randint(0, 20),
        'champLevel': rng.randint(13, 17),
        'visionWardsBoughtInGame': rng.choice([0, 0, 1, 2, 3]),
        'challenges': {'soloKills': 2 if win and rng.random() > 0.35 else 0},
        'summoner1Id': SUMMONERS[0],
        'summoner2Id': SUMMONERS[1],
        **{f'item{slot}': item for slot, item in enumerate(ITEMS)},
        'perks': PERKS,
    }


def demo_match(index: int) -> dict[str, Any]:
    rng = random.Random(index)
    win = RESULTS[index]
    participants = []
    for slot, position in enumerate(POSITIONS):
        champion = SELF_CHAMPIONS[index] if slot == SELF_INDEX else ALLY_CHAMPIONS[slot]
        participants.append(_participant(rng, slot + 1, 100, champion, position, win))
    participants[SELF_INDEX]['puuid'] = 'demo-self'
    for slot, position in enumerate(POSITIONS):
        participants.append(_participant(rng, slot + 6, 200, ENEMY_TEAMS[index % 3][slot], position, not win))
    return {
        'metadata': {'matchId': f'KR_{DEMO_MATCH_ID_BASE + index}'},
        'info': {
            'queueId': 420,
            'platformId': 'KR',
            'gameDuration': 1500 + index * 110,
            'gameEndTimestamp': DEMO_LATEST_END_MS - index * 5_400_000,
            'gameVersion': DEMO_GAME_VERSION,
            'participants': participants,
        },
    }


def demo_timeline(index: int) -> dict[str, Any]:
    rng = random.Random(1000 + index)
    own_id, enemy_id = SELF_INDEX + 1, SELF_INDEX + 6
    frames, own_gold, enemy_gold, own_cs, enemy_cs = [], 500, 500, 0, 0
    swing_minute = 12 + index % 6
    # 귀환 시각: 첫 귀환과 이후 방문. 그 사이에는 골드가 쌓여 '쓰지 못한 구간'이 생긴다.
    back_minutes = [6 + index % 3, 12 + index % 2, 19 + index % 3, 24]
    current_gold, bundle = 500, 0
    for minute in range(26 + index % 5):
        income = rng.randint(280, 460)
        own_gold += income
        enemy_gold += rng.randint(280, 440) + (900 if minute == swing_minute else 0)
        own_cs += rng.randint(5, 9)
        enemy_cs += rng.randint(5, 9)
        events: list[dict[str, Any]] = []
        if minute == 0 or minute in back_minutes:
            for offset, item_id in enumerate(SHOP_BUNDLES[min(bundle, len(SHOP_BUNDLES) - 1)]):
                events.append(
                    {
                        'type': 'ITEM_PURCHASED',
                        'timestamp': minute * 60000 + 8000 + offset * 3000,
                        'participantId': own_id,
                        'itemId': item_id,
                    }
                )
            bundle += 1
            frame_gold = current_gold + income  # 프레임은 구매 직전 보유 골드를 보여준다
            current_gold = rng.randint(80, 260)
        else:
            current_gold += income
            frame_gold = current_gold
        if minute in (6, swing_minute - 1):
            events.append(
                {
                    'type': 'CHAMPION_KILL',
                    'timestamp': minute * 60000 + 30000,
                    'victimId': own_id,
                    'killerId': enemy_id,
                    'assistingParticipantIds': [] if minute == 6 else [enemy_id + 1],
                    'position': {'x': 12400, 'y': 2200} if minute == 6 else {'x': 9800, 'y': 4700},
                }
            )
        if minute in (4, 9):
            events.append(
                {
                    'type': 'WARD_PLACED',
                    'timestamp': minute * 60000 + 5000,
                    'creatorId': own_id,
                    'wardType': 'YELLOW_TRINKET',
                }
            )
        if minute == 10:
            events.append(
                {
                    'type': 'ELITE_MONSTER_KILL',
                    'timestamp': minute * 60000 + 20000,
                    'monsterType': 'DRAGON',
                    'killerTeamId': 100,
                }
            )
        frames.append(
            {
                'timestamp': minute * 60000,
                'events': events,
                'participantFrames': {
                    str(own_id): {
                        'totalGold': own_gold,
                        'currentGold': frame_gold,
                        'minionsKilled': own_cs,
                        'jungleMinionsKilled': 0,
                        'level': min(18, 1 + minute * 2 // 3),
                    },
                    str(enemy_id): {
                        'totalGold': enemy_gold,
                        'minionsKilled': enemy_cs,
                        'jungleMinionsKilled': 0,
                        'level': min(18, 1 + (minute * 2 + 1) // 3),
                    },
                },
            }
        )
    return {'info': {'frames': frames}}


class DemoGateway(RiotGateway):
    """Riot 대신 합성 응답을 돌려주는 게이트웨이. 요청 예산·키를 쓰지 않는다."""

    def _api_key(self) -> str:
        return 'demo-sample'

    async def recent(self, game_name: str, tag_line: str, count: int = 5, force_refresh: bool = False):
        if (game_name, tag_line.upper()) != (DEMO_GAME_NAME, DEMO_TAG_LINE):
            raise RiotError(
                400,
                f'공개 데모에서는 샘플 계정({DEMO_GAME_NAME}#{DEMO_TAG_LINE})만 조회할 수 있습니다. 실제 전적은 조회하지 않습니다.',
            )
        result = await super().recent(DEMO_GAME_NAME, DEMO_TAG_LINE, count, force_refresh=force_refresh)
        return {**result, 'demo': True}

    async def _get(self, client, host, path, params=None, api_key=None, bypass_cache=False):
        if '/accounts/by-riot-id/' in path:
            return {'puuid': 'demo-self', 'gameName': DEMO_GAME_NAME, 'tagLine': DEMO_TAG_LINE}
        if path.endswith('/ids'):
            count = int((params or {}).get('count', 5))
            return [f'KR_{DEMO_MATCH_ID_BASE + index}' for index in range(min(count, DEMO_MATCH_COUNT))]
        if '/league/v4/' in path:
            return [
                {
                    'queueType': 'RANKED_SOLO_5x5',
                    'tier': 'GOLD',
                    'rank': 'II',
                    'leaguePoints': 47,
                    'wins': 61,
                    'losses': 55,
                }
            ]
        match_id = path.rsplit('/', 2)[-2] if path.endswith('/timeline') else path.rsplit('/', 1)[-1]
        index = int(match_id.removeprefix('KR_')) - DEMO_MATCH_ID_BASE
        return demo_timeline(index) if path.endswith('/timeline') else demo_match(index)
