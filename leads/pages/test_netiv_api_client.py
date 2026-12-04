import json
from itertools import count
from types import SimpleNamespace
from unittest.mock import patch

import requests
from django.test import SimpleTestCase

from pages.models import NetivConfig
from pages.netiv_api_client import NetivApiClient


def api_response(status, payload):
    response = requests.Response()
    response.status_code = status
    response.encoding = 'utf-8'
    response._content = json.dumps(payload).encode('utf-8')
    return response


class NetivServiceRouteFallbackTests(SimpleTestCase):
    normalized_url = 'https://netiv.example/api/service/conversations'
    legacy_url = 'https://netiv.example/api/api/service/conversations'

    def setUp(self):
        self.enterContext(patch.object(
            NetivConfig, 'get',
            return_value=SimpleNamespace(netiv_api_url='https://netiv.example/api/'),
        ))
        tokens = count()
        self.jwt = self.enterContext(patch(
            'pages.netiv_api_client.create_service_jwt',
            side_effect=lambda **kwargs: f'test-jwt-{next(tokens)}',
        ))
        self.request = self.enterContext(patch('pages.netiv_api_client.requests.request'))
        self.sleep = self.enterContext(patch('pages.netiv_api_client.time.sleep'))
        self.client = NetivApiClient()

    def requested_urls(self):
        return [call.kwargs['url'] for call in self.request.call_args_list]

    def test_normalized_success_does_not_call_legacy_route(self):
        self.request.return_value = api_response(200, {'conversations': []})

        self.assertEqual(self.client.get_conversations(), {'conversations': []})
        self.assertEqual(self.requested_urls(), [self.normalized_url])

    def test_session_middleware_errors_and_get_404_try_legacy_once(self):
        for status, payload in [
            (401, {'code': 'SESSION_INVALID'}),
            (401, {'code': 'UNAUTHENTICATED'}),
            (404, {'error': 'Not found'}),
        ]:
            with self.subTest(status=status, payload=payload):
                self.request.reset_mock()
                self.request.side_effect = [
                    api_response(status, payload),
                    api_response(200, {'conversations': [{'id': 123}]}),
                ]
                result = self.client._make_request('/conversations', max_retries=1)

                self.assertEqual(result, {'conversations': [{'id': 123}]})
                self.assertEqual(self.requested_urls(), [self.normalized_url, self.legacy_url])
        self.sleep.assert_not_called()

    def test_fallback_preserves_payload_method_filters_and_renews_jwt(self):
        for method in ['POST', 'PATCH']:
            with self.subTest(method=method):
                self.request.reset_mock()
                self.request.side_effect = [
                    api_response(401, {'code': 'SESSION_INVALID'}),
                    api_response(200, {'id': 123}),
                ]
                data = {'name': 'Example'}
                params = {'page': '1'}
                result = self.client._make_request(
                    '/enterprises', method=method, params=params, data=data,
                )

                self.assertEqual(result, {'id': 123})
                self.assertEqual(self.requested_urls(), [
                    'https://netiv.example/api/service/enterprises',
                    'https://netiv.example/api/api/service/enterprises',
                ])
                calls = self.request.call_args_list
                for call in calls:
                    self.assertEqual(call.kwargs['method'], method)
                    self.assertEqual(call.kwargs['json'], data)
                    self.assertEqual(call.kwargs['params'], params)
                self.assertNotEqual(
                    calls[0].kwargs['headers']['Authorization'],
                    calls[1].kwargs['headers']['Authorization'],
                )

    def test_other_client_errors_and_write_404_do_not_trigger_fallback(self):
        for method, status, payload in [
            ('GET', 400, {'error': 'Invalid filters'}),
            ('GET', 401, {'error': 'Invalid or expired JWT'}),
            ('GET', 401, {'error': 'Invalid JWT issuer'}),
            ('GET', 401, ['SESSION_INVALID']),
            ('GET', 403, {'error': 'Forbidden'}),
            ('GET', 422, {'error': 'Invalid data'}),
            ('POST', 404, {'error': 'Not found'}),
            ('PATCH', 404, {'error': 'Not found'}),
        ]:
            with self.subTest(method=method, status=status, payload=payload):
                self.request.reset_mock()
                response = api_response(status, payload)
                self.request.return_value = response

                result = self.client._make_request('/conversations', method=method)

                self.assertEqual(result['status'], status)
                self.assertEqual(self.requested_urls(), [self.normalized_url])
        self.sleep.assert_not_called()

    def test_unrecognized_401_body_does_not_trigger_fallback(self):
        response = api_response(401, {})
        response._content = b'Unauthorized'
        self.request.return_value = response

        result = self.client.get_conversations()

        self.assertEqual(result['status'], 401)
        self.assertEqual(self.requested_urls(), [self.normalized_url])

    def test_legacy_auth_failure_returns_error_without_switching_again(self):
        self.request.side_effect = [
            api_response(401, {'code': 'SESSION_INVALID'}),
            api_response(401, {'error': 'Invalid or expired JWT'}),
        ]

        result = self.client.get_conversations()

        self.assertEqual(result['status'], 401)
        self.assertIn('Invalid or expired JWT', result['error'])
        self.assertEqual(self.requested_urls(), [self.normalized_url, self.legacy_url])
        self.sleep.assert_not_called()

    def test_transient_errors_retry_normalized_route_without_fallback(self):
        for failure in [requests.Timeout('timeout'), api_response(503, {'error': 'Unavailable'})]:
            with self.subTest(failure=type(failure).__name__):
                self.request.reset_mock()
                self.sleep.reset_mock()
                self.request.side_effect = [failure, api_response(200, {'conversations': []})]

                self.assertEqual(self.client.get_conversations(), {'conversations': []})
                self.assertEqual(self.requested_urls(), [self.normalized_url, self.normalized_url])
                self.sleep.assert_called_once_with(5)

    def test_transient_legacy_errors_retry_only_legacy_route(self):
        for failure in [requests.Timeout('timeout'), api_response(503, {'error': 'Unavailable'})]:
            with self.subTest(failure=type(failure).__name__):
                self.request.reset_mock()
                self.request.side_effect = [
                    api_response(401, {'code': 'SESSION_INVALID'}),
                    failure,
                    api_response(200, {'conversations': []}),
                ]

                self.assertEqual(self.client.get_conversations(), {'conversations': []})
                self.assertEqual(self.requested_urls(), [
                    self.normalized_url, self.legacy_url, self.legacy_url,
                ])

    def test_new_call_starts_with_normalized_route_after_legacy_success(self):
        self.request.side_effect = [
            api_response(401, {'code': 'SESSION_INVALID'}),
            api_response(200, {'conversations': []}),
            api_response(200, {'conversations': []}),
        ]

        self.client.get_conversations()
        self.client.get_conversations()

        self.assertEqual(self.requested_urls(), [
            self.normalized_url, self.legacy_url, self.normalized_url,
        ])
