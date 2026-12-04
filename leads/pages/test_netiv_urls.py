import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib import admin
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import resolve, reverse

from clients.middleware import AdminHostRestrictionMiddleware
from pages.admin import NetivConfigAdmin
from pages.models import NetivConfig
from pages.netiv_api_client import NetivApiClient, get_netiv_api_client
from pages.netiv_sso import get_netiv_sso_token
from pages.netiv_urls import build_netiv_api_url


class NetivAdminURLTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.model_admin = NetivConfigAdmin(NetivConfig, admin.site)

    @override_settings(DEBUG=False)
    def test_production_config_menu_redirects_without_admin_prefix(self):
        request = self.factory.get(
            '/pages/netivconfig/',
            HTTP_HOST='admin.proxia.local',
        )
        AdminHostRestrictionMiddleware(lambda request: None).process_request(request)

        with patch.object(NetivConfig, 'get', return_value=SimpleNamespace(pk=1)):
            response = self.model_admin.changelist_view(request)

        self.assertEqual(response['Location'], '/pages/netivconfig/1/change/')

    @override_settings(ROOT_URLCONF='leads.urls', DEBUG=True)
    def test_development_config_menu_keeps_admin_prefix(self):
        request = self.factory.get('/admin/pages/netivconfig/', HTTP_HOST='localhost:8001')

        with patch.object(NetivConfig, 'get', return_value=SimpleNamespace(pk=1)):
            response = self.model_admin.changelist_view(request)

        self.assertEqual(response['Location'], '/admin/pages/netivconfig/1/change/')

    def test_production_add_fallback_uses_dedicated_urlconf(self):
        request = self.factory.get('/pages/netivconfig/')
        request.urlconf = 'leads.admin_urls'

        with patch.object(NetivConfig, 'get', side_effect=RuntimeError('unavailable')):
            response = self.model_admin.changelist_view(request)

        self.assertEqual(response['Location'], '/pages/netivconfig/add/')

    @override_settings(DEBUG=False)
    def test_production_admin_endpoints_require_root_mounted_login(self):
        paths = [
            '/pages/netivconfig/',
            '/pages/netivconfig/1/change/',
            '/pages/netivconfig/sync-enterprises/',
            '/pages/netivconfig/sync-leads/',
            '/clients/netiventerprise/',
            '/clients/netiventerprise/sync/',
            '/pages/netivsynclog/',
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(
                    path,
                    secure=True,
                    HTTP_HOST='admin.proxia.local',
                )
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith('/login/?next='))

    def test_all_netiv_admin_links_reverse_and_resolve_in_both_environments(self):
        routes = [
            ('pages_netivconfig_changelist', 'pages/netivconfig/', ()),
            ('pages_netivconfig_change', 'pages/netivconfig/1/change/', (1,)),
            ('netivconfig-sync-enterprises', 'pages/netivconfig/sync-enterprises/', ()),
            ('netivconfig-sync-leads', 'pages/netivconfig/sync-leads/', ()),
            ('clients_netiventerprise_changelist', 'clients/netiventerprise/', ()),
            ('clients_netiventerprise_change', 'clients/netiventerprise/1/change/', (1,)),
            ('sync-netiv-enterprises', 'clients/netiventerprise/sync/', ()),
            ('pages_netivsynclog_changelist', 'pages/netivsynclog/', ()),
            ('pages_netivsynclog_change', 'pages/netivsynclog/1/change/', (1,)),
        ]
        for urlconf, prefix in [('leads.urls', '/admin/'), ('leads.admin_urls', '/')]:
            for name, suffix, args in routes:
                with self.subTest(urlconf=urlconf, name=name):
                    path = reverse(f'admin:{name}', args=args, urlconf=urlconf)
                    self.assertEqual(path, prefix + suffix)
                    self.assertEqual(resolve(path, urlconf=urlconf).url_name, name)


@override_settings(DEBUG=False, ROOT_URLCONF='leads.urls')
class NetivPublicURLTests(SimpleTestCase):
    def test_service_endpoints_are_reachable_and_require_auth_on_app_host(self):
        paths = [
            '/api/v2/empreendimentos/',
            '/api/v2/empreendimentos/1/',
            '/api/v2/empreendimentos/1/units/',
            '/api/v2/leads/',
            '/api/v2/leads/1/',
            '/api/v2/schedules/',
            '/api/v2/schedules/1/',
        ]
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path, secure=True, HTTP_HOST='app.proxia.local')
                self.assertEqual(response.status_code, 401)

    def test_webhooks_are_reachable_and_require_auth_on_app_host(self):
        with patch.object(NetivConfig, 'get_sso_secret', return_value='test-secret'):
            for path in ['/api/webhook/netiv-lead/', '/api/webhook/netiv-appointment/']:
                with self.subTest(path=path):
                    response = self.client.post(
                        path,
                        data={},
                        content_type='application/json',
                        secure=True,
                        HTTP_HOST='app.proxia.local',
                    )
                    self.assertEqual(response.status_code, 401)


class NetivOutboundURLTests(SimpleTestCase):
    def test_backend_path_prefix_and_api_hostname_are_preserved(self):
        for base, expected in [
            ('http://api', 'http://api/api/service/enterprises'),
            ('https://netiv.example/backend/api/', 'https://netiv.example/backend/api/service/enterprises'),
        ]:
            with self.subTest(base=base):
                self.assertEqual(build_netiv_api_url(base, 'service/enterprises'), expected)

    @patch('pages.netiv_api_client.create_service_jwt', return_value='test-jwt')
    @patch('pages.netiv_api_client.requests.request')
    def test_service_urls_have_one_api_prefix(self, request, create_jwt):
        request.return_value = Mock(ok=True, json=Mock(return_value={}))
        methods = [
            ('get_conversations', (), 'GET', 'conversations'),
            ('get_conversation', (1,), 'GET', 'conversations/1'),
            ('get_appointments', (), 'GET', 'appointments'),
            ('get_appointment', (1,), 'GET', 'appointments/1'),
            ('get_corretores', (), 'GET', 'corretores'),
            ('get_corretor', (1,), 'GET', 'corretores/1'),
            ('get_enterprises', (), 'GET', 'enterprises'),
            ('get_enterprise', (1,), 'GET', 'enterprises/1'),
            ('create_enterprise', ({'name': 'Example'},), 'POST', 'enterprises'),
            ('update_enterprise', (1, {'name': 'Example'}), 'PATCH', 'enterprises/1'),
        ]
        for base in ['https://netiv.example', 'https://netiv.example/', 'https://netiv.example/api/']:
            with patch.object(NetivConfig, 'get', return_value=SimpleNamespace(netiv_api_url=base)):
                client = NetivApiClient()
            for method, args, http_method, endpoint in methods:
                with self.subTest(base=base, method=method):
                    getattr(client, method)(*args)
                    self.assertEqual(request.call_args.kwargs['method'], http_method)
                    self.assertEqual(
                        request.call_args.kwargs['url'],
                        f'https://netiv.example/api/service/{endpoint}',
                    )

    def test_admin_url_takes_priority_and_changes_apply_to_new_clients(self):
        config = SimpleNamespace(netiv_api_url='https://first.example')
        with patch.object(NetivConfig, 'get', return_value=config), patch.dict(
            os.environ, {'NETIV_API_URL': 'https://fallback.example'},
        ):
            first = get_netiv_api_client()
            config.netiv_api_url = 'https://second.example'
            second = get_netiv_api_client()
            config.netiv_api_url = ''
            fallback = get_netiv_api_client()

        self.assertEqual(first.base_url, 'https://first.example')
        self.assertEqual(second.base_url, 'https://second.example')
        self.assertEqual(fallback.base_url, 'https://fallback.example')

    @patch('pages.netiv_sso._create_jwt', return_value='test-jwt')
    @patch('pages.netiv_sso.urllib.request.urlopen')
    def test_sso_accepts_backend_url_with_or_without_api_suffix(self, urlopen, create_jwt):
        urlopen.return_value.__enter__.return_value.read.return_value = b'{"sessionToken":"session"}'
        user = SimpleNamespace(
            role='operadores',
            is_superuser=False,
            email='operator@example.test',
            pk=1,
            get_full_name=lambda: 'Operator',
            username='operator',
            netiv_broker_id=None,
        )
        for base in ['https://netiv.example', 'https://netiv.example/api/']:
            with self.subTest(base=base):
                token = get_netiv_sso_token(user, api_url=base, secret='test-secret')
                self.assertEqual(token, 'session')
                self.assertEqual(
                    urlopen.call_args.args[0].full_url,
                    'https://netiv.example/api/auth/sso',
                )
