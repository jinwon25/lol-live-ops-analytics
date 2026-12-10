import csv
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from service.low_elo_guide import (
    _patch_sync_status,
    get_full_guide,
    get_strategy_playbook,
    get_tier_list,
    load_low_elo_guide,
)
from src.build_low_elo_guide import (
    ROLES,
    _select_backfill_window,
    build_low_elo_guide,
    empirical_bayes_wr,
    infer_compatible_styles,
    spearman_rank_corr,
    wilson_interval,
    write_outputs,
)

try:
    from fastapi.testclient import TestClient

    from service.main import app

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False


class LowEloGuideBuilderAndServiceTests(unittest.TestCase):
    def test_wilson_empirical_bayes_and_spearman_math(self):
        lb, ub = wilson_interval(500, 1000)
        self.assertGreater(lb, 46.0)
        self.assertLess(ub, 54.0)
        self.assertLess(lb, 50.0)
        self.assertGreater(ub, 50.0)
        self.assertEqual(wilson_interval(0, 0), (0.0, 0.0))

        shrunk = empirical_bayes_wr(150, 200, prior_games=200.0)
        self.assertEqual(shrunk, 62.5)
        self.assertEqual(empirical_bayes_wr(0, 0), 50.0)

        self.assertEqual(spearman_rank_corr([1.0, 2.0, 3.0, 4.0], [10.0, 20.0, 30.0, 40.0]), 1.0)
        self.assertEqual(spearman_rank_corr([1.0, 2.0, 3.0, 4.0], [40.0, 30.0, 20.0, 10.0]), -1.0)
        self.assertEqual(spearman_rank_corr([1.0], [1.0]), 0.0)

    def test_build_low_elo_guide_v2_invariants_and_sensitivity(self):
        payload, candidates, playbook_rows, sensitivity_rows = build_low_elo_guide()

        self.assertEqual(payload['schema_version'], 2)
        self.assertEqual(payload['version'], 'low-elo-guide-v2')
        self.assertEqual(len(playbook_rows), 5)
        self.assertEqual(len(sensitivity_rows), 15)  # 5 roles x 3 alternative profiles
        self.assertGreater(len(candidates), 100)

        # Weights must sum exactly to 1.0
        weights = payload['methodology']['weights']
        self.assertAlmostEqual(sum(weights.values()), 1.0, places=6)

        # Sensitivity audit must prove high rank stability across alternative weight profiles
        sens = payload['methodology']['sensitivity_audit']
        self.assertGreaterEqual(sens['mean_spearman_rho'], 0.90)
        self.assertGreaterEqual(sens['min_spearman_rho'], 0.85)
        self.assertGreaterEqual(sens['mean_top5_overlap_pct'], 75.0)

        # Analytical integrity: must explicitly warn about missing match-time solo_tier
        caveat_blob = ' '.join(payload['caveats'])
        self.assertIn('solo_tier', caveat_blob)
        self.assertIn('티어', caveat_blob)

        tier_order = {'S': 0, 'A': 1, 'B': 2, 'C': 3}
        for role in ROLES:
            role_items = payload['tiers_by_role'][role]
            self.assertGreater(len(role_items), 10)
            orders = [tier_order[x['tier']] for x in role_items]
            self.assertEqual(orders, sorted(orders))
            self.assertEqual([x['rank_in_role'] for x in role_items], list(range(1, len(role_items) + 1)))

            # S티어 개수는 매일 갱신되는 실버 밴률에 따라 달라지므로 개수 대신 추천 가능한 후보(S·A)와 S 기준만 고정한다.
            s_picks = [x for x in role_items if x['tier'] == 'S']
            recommendable = [x for x in role_items if x['tier'] in ('S', 'A')]
            self.assertGreaterEqual(len(recommendable), 2, f'{role} should have at least 2 S/A picks')
            for pick in s_picks:
                self.assertGreaterEqual(pick['wilson_lb_pct'], 48.5)
                self.assertLessEqual(pick['difficulty'], 6.0)
                self.assertFalse(pick['kr_trap_watch'])

            for item in role_items:
                if item['difficulty_imputed']:
                    self.assertEqual(item['difficulty'], 5.0)
                self.assertIn('draft_availability_score', item)
                self.assertIn('draft_slot_role', item)

            # Enriched strategy card contract (3-pool blueprint, GPI targets, ban watch, habit)
            pb = payload['playbooks'][role]
            self.assertEqual(pb['role'], role)
            self.assertEqual(len(pb['phases']), 3)
            self.assertEqual(len(pb['gpi_target_benchmarks']), 4)
            self.assertGreater(pb['style_win_rate_gap_pp'], 0.0)
            self.assertTrue(pb['deliberate_practice_habit'])
            expected_high_ban = [
                x
                for x in role_items
                if x['live_silver_ban_rate_pct'] is not None and x['live_silver_ban_rate_pct'] >= 15.0
            ]
            if expected_high_ban:
                self.assertTrue(pb['priority_ban_watch'])
                self.assertLessEqual(len(pb['priority_ban_watch']), 3)
                for ban_entry in pb['priority_ban_watch']:
                    self.assertGreaterEqual(ban_entry['live_silver_ban_rate_pct'], 15.0)
            else:
                self.assertEqual(pb['priority_ban_watch'], [])

            # Every 3-pool slot must obey low-elo mastery curve guardrail (difficulty <= 6)
            pool_slots = pb['recommended_pool_blueprint']['slots']
            self.assertGreaterEqual(len(pool_slots), 2)
            for slot in pool_slots:
                self.assertLessEqual(slot['difficulty'], 6.0)
            # Primary slot should be low-ban (<15%) for reliable main locking
            primary_ban = pool_slots[0]['live_silver_ban_rate_pct']
            self.assertTrue(primary_ban is None or primary_ban < 15.0)

        # Known KR empirical trap verification (Ezreal BOT & Lee Sin JUNGLE)
        bot_traps = {x['champion_id'] for x in payload['caution_by_role']['BOT']}
        jg_traps = {x['champion_id'] for x in payload['caution_by_role']['JUNGLE']}
        self.assertIn('Ezreal', bot_traps)
        self.assertIn('LeeSin', jg_traps)

    def test_patch_transition_and_dynamic_season_window(self):
        # 1. Dynamic window stays on rolling 22 patches when a new season has < 6 patches
        patches_early_s17 = [{'patch': f'16.{i}'} for i in range(1, 23)] + [{'patch': '17.1'}, {'patch': '17.2'}]
        win_rolling, label_rolling = _select_backfill_window(patches_early_s17)
        self.assertEqual(len(win_rolling), 22)
        self.assertEqual(win_rolling[-1], '17.2')
        self.assertIn('최근 22개 패치', label_rolling)

        # Once a new season reaches >= 6 patches, it automatically advances to that season
        patches_full_s17 = [{'patch': f'16.{i}'} for i in range(1, 23)] + [{'patch': f'17.{i}'} for i in range(1, 7)]
        win_s17, label_s17 = _select_backfill_window(patches_full_s17)
        self.assertEqual(win_s17, [f'17.{i}' for i in range(1, 7)])
        self.assertIn('시즌 17', label_s17)

        # 2. Patch transition (catalogue bumped 1 minor patch ahead of live meta)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_data = Path(tmp)
            for fn in ('catalogue.json', 'current_meta.json', 'public_flow.json'):
                shutil.copy2(Path('service/data') / fn, tmp_data / fn)
            meta_file = tmp_data / 'current_meta.json'
            meta_json = json.loads(meta_file.read_text(encoding='utf-8'))
            live_patch = str(meta_json['scope']['patch'])
            major_str, minor_str = live_patch.split('.')[:2]
            next_patch = f'{int(major_str)}.{int(minor_str) + 1}'
            next_version = f'{next_patch}.1'

            cat_file = tmp_data / 'catalogue.json'
            cat_json = json.loads(cat_file.read_text(encoding='utf-8'))
            cat_json['version'] = next_version
            cat_file.write_text(json.dumps(cat_json, ensure_ascii=False), encoding='utf-8')

            payload, _, _, _ = build_low_elo_guide(service_data_dir=tmp_data)
            self.assertEqual(payload['sources']['catalogue_patch'], next_patch)
            self.assertEqual(payload['sources']['live_meta_status'], 'patch_transition')
            self.assertFalse(payload['sources']['live_meta_aligned'])
            # Ban availability falls back safely to neutral 90.0 during patch transition
            for role in ROLES:
                for item in payload['tiers_by_role'][role]:
                    self.assertEqual(item['draft_availability_score'], 90.0)
                    self.assertIsNone(item['live_silver_ban_rate_pct'])

            # 3. Warming-up state (same patch as catalogue, but live sample < 30 games)
            cat_json['version'] = f'{live_patch}.1'
            cat_file.write_text(json.dumps(cat_json, ensure_ascii=False), encoding='utf-8')
            meta_json['games'] = 12
            meta_file.write_text(json.dumps(meta_json, ensure_ascii=False), encoding='utf-8')

            warmup_payload, _, _, _ = build_low_elo_guide(service_data_dir=tmp_data)
            self.assertEqual(warmup_payload['sources']['catalogue_patch'], live_patch)
            self.assertEqual(warmup_payload['sources']['live_meta_status'], 'warming_up')
            self.assertTrue(warmup_payload['sources']['live_meta_aligned'])
            for role in ROLES:
                for item in warmup_payload['tiers_by_role'][role]:
                    self.assertEqual(item['draft_availability_score'], 90.0)
                    self.assertIsNone(item['live_silver_ban_rate_pct'])

            # 4. Runtime stale check detects mismatch when catalogue moves ahead of generated guide
            cat_json['version'] = next_version
            cat_file.write_text(json.dumps(cat_json, ensure_ascii=False), encoding='utf-8')
            guide_stale_payload = dict(payload)
            guide_stale_payload['sources'] = {
                **payload['sources'],
                'catalogue_patch': live_patch,
                'catalogue_version': f'{live_patch}.1',
            }
            sync = _patch_sync_status(guide_stale_payload, catalogue_path=cat_file)
            self.assertTrue(sync['stale'])
            self.assertEqual(sync['static_patch'], next_patch)

    def test_write_outputs_and_service_loader_hot_reload(self):
        payload, candidates, playbook_rows, sensitivity_rows = build_low_elo_guide()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cand_csv, pb_csv, sens_csv, guide_json = write_outputs(
                payload,
                candidates,
                playbook_rows,
                sensitivity_rows,
                outputs_dir=tmp_dir,
                service_data_dir=tmp_dir,
            )
            self.assertTrue(cand_csv.is_file())
            self.assertTrue(pb_csv.is_file())
            self.assertTrue(sens_csv.is_file())
            self.assertTrue(guide_json.is_file())

            with cand_csv.open(encoding='utf-8-sig', newline='') as f:
                csv_rows = list(csv.DictReader(f))
            self.assertEqual(len(csv_rows), len(candidates))

            with sens_csv.open(encoding='utf-8-sig', newline='') as f:
                sens_csv_rows = list(csv.DictReader(f))
            self.assertEqual(len(sens_csv_rows), len(sensitivity_rows))

            loaded = load_low_elo_guide(guide_json)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded['version'], 'low-elo-guide-v2')

            modified = dict(loaded)
            modified['version'] = 'low-elo-guide-v2-reloaded'
            guide_json.write_text(json.dumps(modified, ensure_ascii=False), encoding='utf-8')
            stat = guide_json.stat()
            os.utime(guide_json, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
            reloaded = load_low_elo_guide(guide_json)
            assert reloaded is not None
            self.assertEqual(reloaded['version'], 'low-elo-guide-v2-reloaded')

    def test_service_filters_low_ban_and_missing_file_fallback(self):
        unfiltered = get_tier_list(role='SUPPORT', tier='S', low_ban_only=False)
        tiers = get_tier_list(role='SUPPORT', tier='S', low_ban_only=True)
        self.assertTrue(tiers['available'])
        self.assertEqual(list(tiers['tiers_by_role'].keys()), ['SUPPORT'])
        for item in tiers['tiers_by_role']['SUPPORT']:
            self.assertEqual(item['tier'], 'S')
            br = item['live_silver_ban_rate_pct']
            self.assertTrue(br is None or br < 15.0)
        high_ban_ids = {
            x['champion_id']
            for x in unfiltered['tiers_by_role']['SUPPORT']
            if x['live_silver_ban_rate_pct'] is not None and x['live_silver_ban_rate_pct'] >= 15.0
        }
        filtered_ids = {x['champion_id'] for x in tiers['tiers_by_role']['SUPPORT']}
        self.assertTrue(high_ban_ids.isdisjoint(filtered_ids))

        # Deterministic fixture check: low_ban_only=True always excludes >=15% bans and keeps <15% and None
        with tempfile.TemporaryDirectory() as tmp:
            fixture_path = Path(tmp) / 'low_elo_guide.json'
            fixture_payload = {
                'version': 'low-elo-guide-v2',
                'generated_at': '2026-12-10T00:00:00+00:00',
                'target_audience': 'test',
                'sources': {'catalogue_version': '16.24.1', 'catalogue_patch': '16.24'},
                'methodology': {},
                'tiers_by_role': {
                    'SUPPORT': [
                        {'champion_id': 'Morgana', 'tier': 'S', 'live_silver_ban_rate_pct': 31.8},
                        {'champion_id': 'Braum', 'tier': 'S', 'live_silver_ban_rate_pct': 4.2},
                        {'champion_id': 'Leona', 'tier': 'S', 'live_silver_ban_rate_pct': None},
                    ]
                },
                'caution_by_role': {'SUPPORT': []},
                'caveats': [],
            }
            fixture_path.write_text(json.dumps(fixture_payload, ensure_ascii=False), encoding='utf-8')
            fixture_tiers = get_tier_list(role='SUPPORT', tier='S', low_ban_only=True, path=fixture_path)
            self.assertEqual(
                {x['champion_id'] for x in fixture_tiers['tiers_by_role']['SUPPORT']},
                {'Braum', 'Leona'},
            )

        strategy = get_strategy_playbook(role='SUPPORT', style='팀 보조형')
        self.assertTrue(strategy['available'])
        self.assertEqual(list(strategy['playbooks'].keys()), ['SUPPORT'])
        self.assertIn('style_matched_champions', strategy['playbooks']['SUPPORT'])
        self.assertIn('recommended_pool_blueprint', strategy['playbooks']['SUPPORT'])
        self.assertIn('gpi_target_benchmarks', strategy['playbooks']['SUPPORT'])

        full = get_full_guide(role='TOP')
        self.assertTrue(full['available'])
        self.assertIn('tempo_and_flow', full)
        self.assertIn('playbooks', full)
        self.assertIn('tiers_by_role', full)

        missing = get_tier_list(path=Path('/nonexistent/low_elo_guide.json'))
        self.assertFalse(missing['available'])

    def test_infer_compatible_styles_returns_nonempty_unique_styles(self):
        for role in ROLES:
            for tags in (['Tank'], ['Fighter', 'Assassin'], ['Mage', 'Support'], ['Marksman']):
                styles = infer_compatible_styles(role, tags)
                self.assertGreaterEqual(len(styles), 1)
                self.assertEqual(len(styles), len(set(styles)))

    def test_empirical_bayes_live_blending_and_enriched_passthrough(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_data = Path(tmp)
            for fn in ('catalogue.json', 'current_meta.json', 'public_flow.json'):
                shutil.copy2(Path('service/data') / fn, tmp_data / fn)
            cat_json = json.loads((tmp_data / 'catalogue.json').read_text(encoding='utf-8'))
            cat_patch = '.'.join(cat_json['version'].split('.')[:2])

            meta_file = tmp_data / 'current_meta.json'
            meta_json = json.loads(meta_file.read_text(encoding='utf-8'))
            meta_json['scope']['patch'] = cat_patch
            meta_json['scope']['seed_tiers'] = ['IRON', 'BRONZE', 'SILVER', 'GOLD']
            meta_json['games'] = 2400
            meta_json['tier_breakdown'] = {
                'IRON': {'games': 600, 'share_pct': 25.0},
                'BRONZE': {'games': 600, 'share_pct': 25.0},
                'SILVER': {'games': 600, 'share_pct': 25.0},
                'GOLD': {'games': 600, 'share_pct': 25.0},
            }
            meta_json['previous_patch'] = {'patch': '16.22', 'games': 1800, 'collected_at': '2026-11-25T00:00:00+00:00'}
            # Inject a high-sample aligned live entry for Ashe BOT (400 games -> exact 0.50 EB live blend cap)
            meta_json['items'] = [
                x for x in meta_json['items'] if not (x['champion_id'] == 'Ashe' and x['role'] == 'BOT')
            ] + [
                {
                    'champion_id': 'Ashe',
                    'role': 'BOT',
                    'games': 400,
                    'wins': 224,
                    'win_rate': 56.0,
                    'interval': [51.1, 60.8],
                    'pick_rate': 9.5,
                    'ban_rate': 3.2,
                    'signal': 'positive',
                    'top_items': [{'item_id': 3153, 'games': 320, 'pick_pct': 80.0, 'win_rate': 57.5}],
                    'top_keystones': [{'perk_id': 8008, 'games': 350, 'pick_pct': 87.5, 'win_rate': 56.3}],
                    'top_spells': [{'spells': [4, 7], 'games': 360, 'pick_pct': 90.0, 'win_rate': 56.1}],
                    'matchups': {
                        'hardest': [],
                        'easiest': [{'opponent_id': 'Ezreal', 'games': 40, 'wins': 26, 'win_rate': 65.0}],
                    },
                    'patch_delta': {'prev_patch': '16.22', 'win_rate_pp': 1.8, 'pick_rate_pp': 0.9, 'ban_rate_pp': 0.2},
                }
            ]
            meta_file.write_text(json.dumps(meta_json, ensure_ascii=False), encoding='utf-8')

            payload, _, _, _ = build_low_elo_guide(service_data_dir=tmp_data)
            self.assertEqual(payload['sources']['live_meta_status'], 'aligned')
            self.assertEqual(payload['sources']['live_meta_tier_breakdown']['GOLD']['games'], 600)
            self.assertEqual(payload['sources']['live_meta_previous_patch']['patch'], '16.22')
            ashe = next(x for x in payload['tiers_by_role']['BOT'] if x['champion_id'] == 'Ashe')
            self.assertEqual(ashe['live_blend_weight'], 0.5)
            self.assertEqual(ashe['live_patch_delta_wr_pp'], 1.8)
            self.assertEqual(ashe['live_top_items'][0]['item_id'], 3153)
            self.assertEqual(ashe['live_top_keystones'][0]['perk_id'], 8008)
            self.assertEqual(ashe['live_matchups']['easiest'][0]['opponent_id'], 'Ezreal')


@unittest.skipUnless(HAS_FASTAPI, 'fastapi not installed in active interpreter')
class LowEloGuideApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app, base_url='http://127.0.0.1')

    def test_low_elo_endpoints(self):
        res_tier = self.client.get('/api/low-elo/tier-list?role=SUPPORT&tier=S&low_ban_only=true')
        self.assertEqual(res_tier.status_code, 200)
        body_tier = res_tier.json()
        self.assertTrue(body_tier['available'])
        self.assertEqual(list(body_tier['tiers_by_role'].keys()), ['SUPPORT'])
        self.assertTrue(all(x['tier'] == 'S' for x in body_tier['tiers_by_role']['SUPPORT']))

        res_strat = self.client.get(
            '/api/low-elo/strategy?role=JUNGLE&style=%EC%95%9E%EC%84%A0%20%EA%B5%90%EC%A0%84%ED%98%95'
        )
        self.assertEqual(res_strat.status_code, 200)
        body_strat = res_strat.json()
        self.assertTrue(body_strat['available'])
        self.assertIn('JUNGLE', body_strat['playbooks'])
        self.assertIn('recommended_pool_blueprint', body_strat['playbooks']['JUNGLE'])
        self.assertIn('gpi_target_benchmarks', body_strat['playbooks']['JUNGLE'])

        res_full = self.client.get('/api/low-elo/guide?role=MID')
        self.assertEqual(res_full.status_code, 200)
        self.assertTrue(res_full.json()['available'])

        self.assertEqual(self.client.get('/api/low-elo/tier-list?role=INVALID').status_code, 422)
        self.assertEqual(self.client.get('/api/low-elo/tier-list?tier=Z').status_code, 422)

        res_hist = self.client.get('/api/meta/history')
        self.assertEqual(res_hist.status_code, 200)
        self.assertIn('patches', res_hist.json())


if __name__ == '__main__':
    unittest.main()
