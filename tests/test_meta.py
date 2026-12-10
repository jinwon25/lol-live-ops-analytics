import copy
import unittest

from service.evidence import catalogue
from service.meta import (
    aggregate,
    clean_game,
    latest_previous_patch_report,
    meta_history,
    save_patch_to_history,
)


def game():
    roles = ['TOP', 'JUNGLE', 'MIDDLE', 'BOTTOM', 'UTILITY']
    champions = [266, 64, 103, 81, 12, 86, 254, 7, 236, 89]
    return {
        'info': {
            'queueId': 420,
            'platformId': 'KR',
            'gameDuration': 1800,
            'gameEndTimestamp': 1791158400000,
            'gameVersion': '16.19.123.1',
            'participants': [
                {
                    'puuid': 'private-identity',
                    'championId': c,
                    'teamId': 100 if i < 5 else 200,
                    'teamPosition': roles[i % 5],
                    'win': i < 5,
                }
                for i, c in enumerate(champions)
            ],
            'teams': [
                {'bans': [{'championId': -1} for _ in range(5)]},
                {'bans': [{'championId': -1} for _ in range(5)]},
            ],
        }
    }


class MetaTests(unittest.TestCase):
    def test_clean_removes_identity_and_validates_complete_roles(self):
        clean = clean_game(game(), '16.19', catalogue())
        self.assertEqual(len(clean['rows']), 10)
        self.assertNotIn('private', str(clean))
        self.assertTrue(clean['bans_known'])
        for field, value in [
            ('queueId', 440),
            ('gameVersion', '16.18.1'),
            ('platformId', 'NA1'),
            ('gameDuration', 150),
        ]:
            raw = game()
            raw['info'][field] = value
            self.assertIsNone(clean_game(raw, '16.19', catalogue()))
        raw = game()
        raw['info']['participants'][0]['teamPosition'] = 'JUNGLE'
        self.assertIsNone(clean_game(raw, '16.19', catalogue()))
        raw = game()
        raw['info']['participants'][0]['win'] = 1
        self.assertIsNone(clean_game(raw, '16.19', catalogue()))

    def test_role_pick_denominator_and_small_sample_guard(self):
        clean = clean_game(game(), '16.19', catalogue())
        result = aggregate([copy.deepcopy(clean) for _ in range(30)], {'patch': '16.19'}, {})
        row = next(r for r in result['items'] if r['champion_id'] == 'Ezreal')
        self.assertEqual(result['games'], 30)
        self.assertEqual(result['role_denominators']['BOT'], 60)
        self.assertEqual(row['pick_rate'], 50)
        self.assertEqual(row['win_rate'], 100)
        self.assertEqual(row['ban_rate'], 0)
        self.assertEqual(row['signal'], 'positive')
        small = aggregate([clean], {'patch': '16.19'}, {})['items'][0]
        self.assertIsNone(small['win_rate'])
        self.assertIsNone(small['interval'])

    def test_unknown_bans_are_not_zero_filled(self):
        raw = game()
        raw['info']['teams'] = []
        result = aggregate([clean_game(raw, '16.19', catalogue())], {}, {})
        self.assertEqual(result['ban_denominator'], 0)
        self.assertTrue(all(r['ban_rate'] is None for r in result['items']))
        raw['info']['teams'] = None
        self.assertIsNotNone(clean_game(raw, '16.19', catalogue()))

    def test_stratified_seed_allocation_and_endpoints(self):
        import argparse
        import asyncio
        import tempfile
        import time
        from datetime import UTC, datetime
        from pathlib import Path
        from unittest.mock import patch

        import scripts.collect_riot_meta as collector
        from scripts.collect_riot_meta import TIERS, allocate_stratified_seeds, build_league_endpoint
        from service.evidence import ReviewSyncStore

        allocation = allocate_stratified_seeds(80, TIERS)
        self.assertEqual(len(allocation), 8)
        self.assertEqual(sum(allocation.values()), 80)
        self.assertTrue(all(count == 10 for count in allocation.values()))
        self.assertIn('/lol/league/v4/masterleagues/by-queue/', build_league_endpoint('RANKED_SOLO_5x5', 'MASTER', 'I'))
        self.assertIn('/lol/league/v4/grandmasterleagues/by-queue/', build_league_endpoint('GRANDMASTER'))
        self.assertIn('/lol/league/v4/challengerleagues/by-queue/', build_league_endpoint('CHALLENGER'))
        self.assertIn(
            '/lol/league/v4/entries/RANKED_SOLO_5x5/GOLD/II', build_league_endpoint('RANKED_SOLO_5x5', 'GOLD', 'II')
        )

        seed_maps = {
            'IRON': {'puuid-iron-1': 50, 'puuid-iron-2': 30},
            'GOLD': {'puuid-gold-1': 80, 'puuid-gold-2': 40},
            'MASTER': {'puuid-master-1': 120},
        }
        interleaved = allocate_stratified_seeds(seed_maps, 4, ['IRON', 'GOLD', 'MASTER'])
        self.assertEqual(len(interleaved), 4)
        self.assertEqual([t for t, _ in interleaved[:3]], ['IRON', 'GOLD', 'MASTER'])

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            store = ReviewSyncStore(db_path=tmp_path / 'meta_test.db')
            clean = clean_game(game(), '16.19', catalogue())
            agg = aggregate(
                [copy.deepcopy(clean) for _ in range(5)], {'patch': '16.19', 'region': 'KR'}, {'tiers': TIERS}
            )
            snap_id = store.persist_meta_snapshot({**agg, 'generated_at': '2026-10-16T00:00:00+00:00'})
            self.assertTrue(snap_id)
            latest = store.latest_meta_snapshot()
            self.assertIsNotNone(latest)
            self.assertEqual(latest['patch'], '16.19')
            self.assertEqual(latest['games'], 5)

            # Test async collect() end-to-end with mocked RiotGateway.get
            patch_ver = '.'.join(catalogue()['version'].split('.')[:2])
            sample_match = game()
            sample_match['info']['gameVersion'] = f'{patch_ver}.123.1'
            sample_match['info']['gameEndTimestamp'] = int(time.time() * 1000)
            match_ids = ['KR_100001']
            fetched: list[str] = []
            windows: list[tuple[int, int]] = []

            async def fake_get(_self, _client, _host, path, _params=None):
                if 'masterleagues' in path:
                    return {'entries': [{'puuid': 'puuid-master-1', 'wins': 60, 'losses': 40}]}
                if '/lol/league/v4/entries/' in path:
                    return [{'puuid': 'puuid-gold-1', 'wins': 30, 'losses': 20}]
                if '/ids' in path:
                    windows.append((_params['startTime'], _params['endTime']))
                    return match_ids
                if '/lol/match/v5/matches/KR_' in path:
                    fetched.append(path.rsplit('/', 1)[1])
                    return sample_match
                return []

            args = argparse.Namespace(
                seeds=2,
                per_seed=1,
                matches=2,
                max_calls=20,
                days=7,
                delay=0.0,
                pages=1,
                tiers=['GOLD', 'MASTER'],
                fresh=True,
            )
            with (
                patch.object(collector, 'ROOT', tmp_path),
                patch.object(collector, 'review_store', store),
                patch.dict('os.environ', {'RIOT_API_KEY': 'RGAPI-test-key'}),
                patch('service.riot.RiotGateway.get', new=fake_get),
            ):
                report = asyncio.run(collector.collect(args))
                self.assertEqual(report['games'], 1)
                self.assertIn('snapshot_id', report)
                self.assertTrue((tmp_path / 'service/data/current_meta.json').exists())

                # 정기 배치는 복원된 체크포인트를 이어 누적하고, 이미 본 경기는 다시 조회하지 않는다.
                match_ids = ['KR_100002', 'KR_100001']
                args.fresh = False
                end = datetime.fromtimestamp(time.time() // 21600 * 21600 + 21600, UTC)
                args.end = end
                windows.clear()
                report = asyncio.run(collector.collect(args))
                self.assertEqual(report['games'], 2)
                self.assertEqual(fetched, ['KR_100001', 'KR_100002'])
                self.assertEqual(report['collection']['window_end'], end.isoformat())
                self.assertEqual(set(windows), {(int(end.timestamp()) - 7 * 86400, int(end.timestamp()))})

    def test_enriched_extraction_builds_matchups_tiers_and_patch_delta(self):
        import tempfile
        from pathlib import Path

        raw = game()
        for idx, p in enumerate(raw['info']['participants']):
            p.update(
                {
                    'summoner1Id': 4,
                    'summoner2Id': 7 if idx in (3, 8) else 14,
                    'item0': 3078,
                    'item1': 3006,
                    'item2': 1055,  # starter -> excluded
                    'item3': 3340,  # trinket -> excluded
                    'item4': 0,
                    'item5': 0,
                    'kills': 8 if idx < 5 else 2,
                    'deaths': 2 if idx < 5 else 7,
                    'assists': 6,
                    'totalMinionsKilled': 180,
                    'neutralMinionsKilled': 20,
                    'visionScore': 24,
                    'totalDamageDealtToChampions': 24000,
                    'goldEarned': 13500,
                    'perks': {'styles': [{'style': 8000, 'selections': [{'perk': 8005}]}, {'style': 8200}]},
                }
            )
        clean = clean_game(raw, '16.19', catalogue())
        self.assertIsNotNone(clean)
        assert clean is not None
        self.assertNotIn('private', str(clean))
        self.assertEqual(clean['duration'], 1800)
        ez_row = next(r for r in clean['rows'] if r['champion_id'] == 'Ezreal')
        self.assertEqual(ez_row['opponent_id'], 'Lucian')
        self.assertEqual(ez_row['keystone'], 8005)
        self.assertEqual(ez_row['spells'], [4, 7])
        self.assertEqual(ez_row['items'], [3078, 3006])

        games_batch = []
        for idx in range(30):
            g = copy.deepcopy(clean)
            g['seed_tier'] = 'SILVER' if idx < 15 else 'GOLD'
            games_batch.append(g)

        prev_report = {
            'collected_at': '2026-10-01T00:00:00+00:00',
            'scope': {'patch': '16.18'},
            'games': 100,
            'participants': 1000,
            'items': [
                {
                    'champion_id': 'Ezreal',
                    'role': 'BOT',
                    'games': 40,
                    'win_rate': 50.0,
                    'pick_rate': 20.0,
                    'ban_rate': 10.0,
                }
            ],
        }
        result = aggregate(
            games_batch,
            {'patch': '16.19', 'seed_tiers': ['SILVER', 'GOLD']},
            {},
            previous_report=prev_report,
        )
        self.assertEqual(result['schema_version'], 2)
        self.assertEqual(result['avg_game_duration_sec'], 1800.0)
        self.assertEqual(result['tier_breakdown']['SILVER']['games'], 15)
        self.assertEqual(result['tier_breakdown']['GOLD']['share_pct'], 50.0)
        self.assertEqual(result['previous_patch']['patch'], '16.18')
        self.assertTrue(result['bot_duos'])
        ez_duo = next(d for d in result['bot_duos'] if d['bot_id'] == 'Ezreal')
        self.assertEqual(ez_duo['support_id'], 'Alistar')
        self.assertEqual(ez_duo['games'], 30)
        self.assertEqual(ez_duo['win_rate'], 100.0)

        ez = next(r for r in result['items'] if r['champion_id'] == 'Ezreal')
        self.assertEqual(ez['top_keystones'][0]['perk_id'], 8005)
        self.assertEqual(ez['top_spells'][0]['spells'], [4, 7])
        self.assertEqual([it['item_id'] for it in ez['top_items']], [3078, 3006])
        self.assertEqual(ez['matchups']['easiest'][0]['opponent_id'], 'Lucian')
        self.assertEqual(ez['by_tier']['SILVER']['games'], 15)
        self.assertIsNone(ez['by_tier']['SILVER']['win_rate'])
        self.assertEqual(ez['patch_delta']['prev_patch'], '16.18')
        self.assertEqual(ez['patch_delta']['win_rate_pp'], 50.0)
        self.assertEqual(ez['patch_delta']['pick_rate_pp'], 30.0)
        self.assertEqual(ez['patch_delta']['ban_rate_pp'], -10.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            hist_path = Path(tmpdir) / 'meta_history.json'
            save_patch_to_history(prev_report, hist_path)
            save_patch_to_history(result, hist_path)
            prev = latest_previous_patch_report('16.20', hist_path)
            self.assertIsNotNone(prev)
            assert prev is not None
            self.assertEqual(prev['patch'], '16.19')
            summary = meta_history(hist_path)
            self.assertEqual(summary['patch_count'], 2)

    def test_bfs_expansion_adaptive_rate_and_budget_reached_clean_exit(self):
        import argparse
        import asyncio
        import json
        import tempfile
        import time
        from datetime import UTC, datetime
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch

        import scripts.collect_riot_meta as collector
        from service.evidence import ReviewSyncStore

        # Adaptive delay scales automatically from Dev key (100/120s) to Production key (500/10s, 30000/600s)
        dev_budget = SimpleNamespace(limits={'asia': {1: 20, 120: 100}})
        prod_budget = SimpleNamespace(limits={'asia': {10: 500, 600: 30000}})
        self.assertGreater(collector.compute_adaptive_delay(dev_budget, 'asia', 1.35), 1.3)
        self.assertEqual(collector.compute_adaptive_delay(prod_budget, 'asia', 1.35), 0.05)

        div_a, page_a = collector.select_rotated_division(datetime(2026, 12, 10, 0, 0, tzinfo=UTC), collector.DIVISIONS)
        div_b, page_b = collector.select_rotated_division(datetime(2026, 12, 10, 4, 0, tzinfo=UTC), collector.DIVISIONS)
        self.assertNotEqual(div_a, div_b)
        self.assertGreaterEqual(page_a, 1)
        self.assertGreaterEqual(page_b, 1)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            store = ReviewSyncStore(db_path=tmp_path / 'bfs_test.db')
            patch_ver = '.'.join(catalogue()['version'].split('.')[:2])

            # Pre-seed an older patch report to verify automatic meta_history archiving on rollover
            old_meta = tmp_path / 'service/data/current_meta.json'
            old_meta.parent.mkdir(parents=True, exist_ok=True)
            old_meta.write_text(
                json.dumps(
                    {
                        'collected_at': '2026-12-01T00:00:00+00:00',
                        'scope': {'patch': '16.0'},
                        'games': 40,
                        'participants': 400,
                        'items': [
                            {
                                'champion_id': 'Ezreal',
                                'role': 'BOT',
                                'games': 30,
                                'win_rate': 50.0,
                                'pick_rate': 10.0,
                                'ban_rate': 5.0,
                            }
                        ],
                    }
                ),
                encoding='utf-8',
            )

            def make_match(puuid_prefix: str) -> dict:
                m = game()
                m['info']['gameVersion'] = f'{patch_ver}.123.1'
                m['info']['gameEndTimestamp'] = int(time.time() * 1000)
                for i, p in enumerate(m['info']['participants']):
                    p['puuid'] = f'{puuid_prefix}-p{i}'
                return m

            async def fake_get(_self, _client, _host, path, _params=None):
                if '/lol/league/v4/entries/' in path:
                    tier = path.split('/')[-2]
                    return [{'puuid': f'seed-{tier}-1', 'wins': 40, 'losses': 35}]
                if '/ids' in path:
                    if 'seed-IRON-1' in path:
                        return ['KR_200001']
                    if 'seed-GOLD-1' in path:
                        return ['KR_200002']
                    if 'm1-p0' in path:
                        return ['KR_200003']
                    if 'm2-p0' in path:
                        return ['KR_200004']
                    return []
                if path.endswith('KR_200001'):
                    return make_match('m1')
                if path.endswith('KR_200002'):
                    return make_match('m2')
                if path.endswith('KR_200003'):
                    return make_match('m3')
                if path.endswith('KR_200004'):
                    return make_match('m4')
                return []

            args = argparse.Namespace(
                seeds=2,
                per_seed=5,
                matches=10,
                max_calls=8,
                days=14,
                delay=0.0,
                pages=1,
                tiers=['IRON', 'GOLD'],
                rotate_divisions=True,
                bfs_expansion=True,
                adaptive_rate=True,
                fresh=True,
                end=datetime(2026, 12, 10, 4, 0, tzinfo=UTC),
            )
            with (
                patch.object(collector, 'ROOT', tmp_path),
                patch.object(collector, 'review_store', store),
                patch.dict('os.environ', {'RIOT_API_KEY': 'RGAPI-test-key'}),
                patch('service.riot.RiotGateway.get', new=fake_get),
            ):
                report = asyncio.run(collector.collect(args))
                # BFS expanded beyond initial 2 seeds AND hitting max_calls=8 exited cleanly (stopped is None!)
                self.assertIsNone(report['collection']['stopped'])
                self.assertTrue(report['collection']['budget_reached'])
                self.assertGreaterEqual(report['games'], 3)
                self.assertGreater(report['collection']['bfs_discovered_this_run'], 0)
                self.assertTrue((tmp_path / '.local/meta-active-checkpoint.json.gz').exists())
                # Outgoing patch 16.0 was archived to meta_history.json and wired into previous_patch
                self.assertTrue((tmp_path / 'service/data/meta_history.json').exists())
                self.assertEqual(report['previous_patch']['patch'], '16.0')
                self.assertTrue((tmp_path / '.local/last-collection-status.json').exists())

    def test_single_404_seed_and_match_are_skipped_without_aborting_run(self):
        import argparse
        import asyncio
        import tempfile
        import time
        from pathlib import Path
        from unittest.mock import patch

        import scripts.collect_riot_meta as collector
        from service.evidence import ReviewSyncStore
        from service.riot import RiotError

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            store = ReviewSyncStore(db_path=tmp_path / 'skip404.db')
            patch_ver = '.'.join(catalogue()['version'].split('.')[:2])
            valid_match = game()
            valid_match['info']['gameVersion'] = f'{patch_ver}.123.1'
            valid_match['info']['gameEndTimestamp'] = int(time.time() * 1000)

            async def fake_get(_self, _client, _host, path, _params=None):
                if '/lol/league/v4/entries/' in path:
                    return [
                        {'puuid': 'seed-404', 'wins': 80, 'losses': 70},
                        {'puuid': 'seed-ok', 'wins': 40, 'losses': 35},
                    ]
                if '/ids' in path:
                    if 'seed-404' in path:
                        raise RiotError(404, 'Riot ID 또는 경기 정보를 찾지 못했습니다.')
                    return ['KR_404001', 'KR_200999']
                if path.endswith('KR_404001'):
                    raise RiotError(404, 'Riot ID 또는 경기 정보를 찾지 못했습니다.')
                if path.endswith('KR_200999'):
                    return valid_match
                return []

            args = argparse.Namespace(
                seeds=2,
                per_seed=5,
                matches=5,
                max_calls=20,
                days=14,
                delay=0.0,
                pages=1,
                tiers=['SILVER'],
                bfs_expansion=False,
                adaptive_rate=False,
                fresh=True,
            )
            with (
                patch.object(collector, 'ROOT', tmp_path),
                patch.object(collector, 'review_store', store),
                patch.dict('os.environ', {'RIOT_API_KEY': 'RGAPI-test-key'}),
                patch('service.riot.RiotGateway.get', new=fake_get),
            ):
                report = asyncio.run(collector.collect(args))
                self.assertIsNone(report['collection']['stopped'])
                self.assertEqual(report['games'], 1)
                self.assertEqual(report['collection']['excluded_this_run'], 1)


if __name__ == '__main__':
    unittest.main()
