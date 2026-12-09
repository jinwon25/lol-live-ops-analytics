import json
import unittest
from unittest.mock import patch

import httpx

from service.ai_coach import (
    AskCoachInput,
    ClimbPlanInput,
    MatchBriefInput,
    answer_coach_question,
    generate_climb_plan,
    generate_match_brief,
)
from service.llm_client import LocalLLMClient, extract_json_object, is_loopback_url, strip_thinking_and_fences
from service.main import app


def sample_brief_payload() -> dict:
    return {
        'champion_id': 'Jinx',
        'champion_name': '징크스',
        'role': 'BOT',
        'win': False,
        'duration_minutes': 25.0,
        'kills': 6,
        'deaths': 4,
        'assists': 10,
        'cs': 144,
        'control_wards_bought': 0,
        'gpm': 496.3,
        'dpm': 940.2,
        'vision_per_minute': 1.04,
        'kill_participation': 0.421,
        'cs_per_minute': 5.76,
        'damage_share': 0.214,
        'lane_opponent': {'champion_name': '케이틀린', 'gold_diff': 2401, 'cs_diff': -62, 'damage_diff': 8301},
        'timeline': {
            'first_death_minute': 6.5,
            'first_death_attackers': 2,
            'first_death_ward_90s': 0,
            'turning_from_minute': 11.0,
            'turning_to_minute': 12.0,
            'turning_gold_swing': -790,
            'turning_deaths': 1,
            'unspent_from_minute': 16.0,
            'unspent_to_minute': 19.0,
            'unspent_peak_gold': 2697,
        },
    }


def sample_climb_payload() -> dict:
    return {
        'primary_role': 'BOT',
        'games': 10,
        'wins': 5,
        'losses': 5,
        'loss_streak': 3,
        'unique_champions': 4,
        'avg_kda_ratio': 2.88,
        'avg_deaths': 5.0,
        'avg_cs_per_min': 5.5,
        'avg_kp_pct': 43.0,
        'style_headline': '팀 보조형 (90%)',
        'style_summary': '자원 욕심은 적고 뒤에서 차분하게 팀을 돕는 스타일입니다.',
        'top_champions': [
            {'champion_id': 'Jinx', 'champion_name': '징크스', 'games': 5, 'win_rate_pct': 40.0},
            {'champion_id': 'Ezreal', 'champion_name': '이즈리얼', 'games': 3, 'win_rate_pct': 33.3},
        ],
        'win_avg_deaths': 4.0,
        'loss_avg_deaths': 6.0,
    }


class LocalLLMClientAndAICoachTests(unittest.IsolatedAsyncioTestCase):
    def test_loopback_guard_and_thinking_strip(self):
        self.assertTrue(is_loopback_url('http://127.0.0.1:11434'))
        self.assertTrue(is_loopback_url('http://localhost:8080/v1/chat/completions'))
        self.assertFalse(is_loopback_url('https://api.openai.com/v1/chat/completions'))
        self.assertFalse(is_loopback_url('http://169.254.169.254/latest/meta-data'))

        raw = '<think>internal reasoning</think>\n```json\n{"headline":"요약","bullets":["a","b"],"next_action":"행동"}\n```'
        self.assertEqual(strip_thinking_and_fences(raw), '{"headline":"요약","bullets":["a","b"],"next_action":"행동"}')
        parsed = extract_json_object(raw)
        self.assertEqual(parsed['headline'], '요약')

    async def test_ollama_discovery_chat_and_caching(self):
        calls: list[tuple[str, str]] = []

        def mock_ollama(request: httpx.Request) -> httpx.Response:
            calls.append((request.method, request.url.path))
            if request.url.path == '/api/tags':
                return httpx.Response(200, json={'models': [{'name': 'qwen3:4b'}, {'name': 'llama3.2:3b'}]})
            if request.url.path == '/v1/chat/completions':
                body = json.loads(request.content.decode('utf-8'))
                self.assertEqual(body['model'], 'qwen3:4b')
                return httpx.Response(
                    200,
                    json={
                        'choices': [
                            {
                                'message': {
                                    'content': '<think>plan</think>'
                                    + json.dumps(
                                        {
                                            'headline': '초반 첫 데스와 귀환 지연이 겹쳐 템포가 밀렸습니다.',
                                            'bullets': [
                                                '6:30 와드 없는 첫 데스로 라인 주도권을 내줬습니다.',
                                                '16:00–19:00 구간에 최대 2,697G를 들고 귀환이 늦어졌습니다.',
                                                '11:00→12:00 1분 동안 골드 격차가 -790G 벌어졌습니다.',
                                            ],
                                            'next_action': '1,500G 이상 모이면 웨이브를 밀고 바로 귀환하기',
                                        },
                                        ensure_ascii=False,
                                    )
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock_ollama)) as http_client:
            client = LocalLLMClient(http_client=http_client)
            st = await client.status()
            self.assertTrue(st['available'])
            self.assertEqual(st['provider'], 'ollama')
            self.assertEqual(st['model'], 'qwen3:4b')

            req = MatchBriefInput.model_validate(sample_brief_payload())
            first = await generate_match_brief(req, client=client)
            second = await generate_match_brief(req, client=client)
            self.assertEqual(first['mode'], 'local_llm')
            self.assertEqual(first['model'], 'qwen3:4b')
            self.assertEqual(len(first['bullets']), 3)
            self.assertEqual(second['headline'], first['headline'])
            # Second identical brief hits response cache rather than calling /v1/chat/completions twice
            self.assertEqual([p for _, p in calls].count('/v1/chat/completions'), 1)

    async def test_banned_output_and_offline_fallback_return_grounded_results(self):
        def bad_llm(request: httpx.Request) -> httpx.Response:
            if request.url.path == '/api/tags':
                return httpx.Response(200, json={'models': [{'name': 'qwen3:4b'}]})
            return httpx.Response(
                200,
                json={
                    'choices': [
                        {
                            'message': {
                                'content': json.dumps(
                                    {
                                        'headline': '숨은 MMR이 낮아 OP.GG에서 확인하세요.',
                                        'bullets': ['a', 'b'],
                                        'next_action': 'c',
                                    },
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ]
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(bad_llm)) as http_client:
            client = LocalLLMClient(http_client=http_client)
            res = await generate_match_brief(MatchBriefInput.model_validate(sample_brief_payload()), client=client)
            self.assertEqual(res['mode'], 'grounded_summary')
            self.assertNotIn('MMR', res['headline'])
            self.assertIn('6:30', res['bullets'][0])

        # Offline client -> climb plan & RAG Q&A both fall back cleanly to 97,000-match KR DB
        def offline(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError('connection refused')

        async with httpx.AsyncClient(transport=httpx.MockTransport(offline)) as http_client:
            offline_client = LocalLLMClient(http_client=http_client)
            plan = await generate_climb_plan(ClimbPlanInput.model_validate(sample_climb_payload()), client=offline_client)
            self.assertEqual(plan['mode'], 'grounded_summary')
            self.assertIn('이즈리얼', plan['pool_plan'])
            self.assertEqual(len(plan['focus_points']), 3)

            qa = await answer_coach_question(
                AskCoachInput(question='실버 정글에서 익히기 쉬운 1티어 추천해줘'), client=offline_client
            )
            self.assertEqual(qa['mode'], 'grounded_summary')
            self.assertIn('브라이어', qa['answer'])
            self.assertTrue(any('정글' in s for s in qa['sources']))

    async def test_ai_endpoints_enforce_pii_boundary_and_no_store_headers(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=('127.0.0.1', 50000)), base_url='http://127.0.0.1'
        ) as api_client:
            with patch('service.main.llm_client.discover_backend', return_value=None):
                st = await api_client.get('/api/ai/status')
                self.assertEqual(st.status_code, 200)
                self.assertEqual(st.headers['Cache-Control'], 'no-store')
                self.assertFalse(st.json()['available'])

                # Reject PII fields (extra='forbid')
                bad_brief = await api_client.post(
                    '/api/ai/match-brief', json={**sample_brief_payload(), 'puuid': 'secret-id'}
                )
                self.assertEqual(bad_brief.status_code, 422)

                ok_brief = await api_client.post('/api/ai/match-brief', json=sample_brief_payload())
                self.assertEqual(ok_brief.status_code, 200)
                self.assertEqual(ok_brief.headers['Cache-Control'], 'no-store')
                self.assertEqual(len(ok_brief.json()['bullets']), 3)

                ok_plan = await api_client.post('/api/ai/climb-plan', json=sample_climb_payload())
                self.assertEqual(ok_plan.status_code, 200)
                self.assertTrue(ok_plan.json()['habit'])

                bad_champ = await api_client.post(
                    '/api/ai/ask', json={'question': '추천해줘', 'champion_id': 'NotARealChampion'}
                )
                self.assertEqual(bad_champ.status_code, 404)

                ok_ask = await api_client.post('/api/ai/ask', json={'question': '브라이어 정글 어때?'})
                self.assertEqual(ok_ask.status_code, 200)
                self.assertIn('브라이어', ok_ask.json()['answer'])

                # Disallowed cross-origin request is rejected with 403
                bad_origin = await api_client.post(
                    '/api/ai/ask',
                    json={'question': '브라이어 정글 어때?'},
                    headers={'Origin': 'https://evil.example.com'},
                )
                self.assertEqual(bad_origin.status_code, 403)
