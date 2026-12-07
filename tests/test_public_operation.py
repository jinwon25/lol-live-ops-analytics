import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from service import main
from service.config import Settings
from service.demo import DEMO_GAME_NAME, DEMO_TAG_LINE, DemoGateway
from service.riot import RiotError


class SecurityHeaderTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app, base_url='http://127.0.0.1')

    def test_pages_carry_security_headers_and_strict_csp(self):
        response = self.client.get('/')
        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response.headers['X-Frame-Options'], 'DENY')
        csp = response.headers['Content-Security-Policy']
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn('unsafe-inline', csp)
        self.assertNotIn('Strict-Transport-Security', response.headers)  # HTTP에서는 HSTS를 보내지 않음

    def test_https_requests_get_hsts(self):
        response = TestClient(main.app, base_url='https://127.0.0.1').get('/healthz')
        self.assertIn('max-age=', response.headers['Strict-Transport-Security'])

    def test_healthz_is_lightweight(self):
        self.assertEqual(self.client.get('/healthz').json(), {'status': 'ok'})


class DemoGatewayTests(unittest.TestCase):
    def test_demo_runs_real_pipeline_without_leaking_identifiers(self):
        gateway = DemoGateway()
        result = asyncio.run(gateway.recent(DEMO_GAME_NAME, DEMO_TAG_LINE.lower(), 10))
        self.assertTrue(result['demo'])
        self.assertEqual(len(result['items']), 10)
        self.assertTrue(all(item.get('report') for item in result['items']))
        self.assertNotIn('demo-self', json.dumps(result, ensure_ascii=False))
        timeline = asyncio.run(gateway.timeline(result['items'][0]['timeline_ref']))
        self.assertTrue(timeline['available'])
        self.assertIsInstance(timeline['turning_point']['deaths_in_window'], int)

    def test_demo_refuses_real_riot_ids(self):
        with self.assertRaises(RiotError) as raised:
            asyncio.run(DemoGateway().recent('아무개', 'KR1', 5))
        self.assertEqual(raised.exception.status, 400)

    def test_status_announces_demo_account(self):
        with patch.object(main, 'gateway', DemoGateway()):
            data = main.riot_status()
        self.assertEqual(data['stage'], 'public_demo')
        self.assertEqual(data['demo_account'], {'game_name': DEMO_GAME_NAME, 'tag_line': DEMO_TAG_LINE})


class ClientLimitTests(unittest.TestCase):
    def setUp(self):
        main.client_hits.clear()

    def test_sliding_window_blocks_then_recovers(self):
        self.assertIsNone(main.client_retry_after('a', 2, 0.0))
        self.assertIsNone(main.client_retry_after('a', 2, 1.0))
        self.assertGreaterEqual(main.client_retry_after('a', 2, 2.0), 1)
        self.assertIsNone(main.client_retry_after('b', 2, 2.0))  # 다른 접속자는 영향 없음
        self.assertIsNone(main.client_retry_after('a', 2, 61.0))

    def test_public_riot_route_returns_429_with_retry_after(self):
        settings = Settings(ALLOW_REMOTE_ACCESS=True, PUBLIC_RIOT_REQUESTS_PER_MINUTE=2)
        fake_recent = AsyncMock(return_value={'items': []})
        with (
            patch.object(main, 'get_settings', return_value=settings),
            patch.object(main.gateway, 'recent', fake_recent),
        ):
            client = TestClient(main.app, base_url='http://example.com')
            body = {'game_name': 'Tester', 'tag_line': 'KR1', 'count': 5}
            codes = [client.post('/api/riot/recent', json=body).status_code for _ in range(3)]
            limited = client.post('/api/riot/recent', json=body)
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(limited.status_code, 429)
        self.assertGreaterEqual(int(limited.headers['Retry-After']), 1)
        self.assertEqual(fake_recent.await_count, 2)


if __name__ == '__main__':
    unittest.main()
