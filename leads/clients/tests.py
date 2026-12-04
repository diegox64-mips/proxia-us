import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.contrib import admin
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from clients.facebookads_helper import FacebookAdsAPI
from clients.admin import NetivEnterpriseAdmin
from clients.middleware import AdminHostRestrictionMiddleware, CompanyTimezoneMiddleware
from clients.models import Company, Central, NetivEnterprise, User


class FacebookAdsAPITests(SimpleTestCase):
    def setUp(self):
        self.api = FacebookAdsAPI("token")
        self.api.get_adlocation = MagicMock(return_value={"cities": [], "places": []})
        self.api._post = MagicMock(return_value=MagicMock(status_code=200, json=lambda: {"id": "123"}))

    def _targeting(self):
        return {
            "age_min": 18,
            "age_max": 65,
            "locations": [],
            "interestings": [],
            "lifeEvents": [],
            "behaviors": [],
        }

    def test_create_adsets_sends_advantage_audience_enabled_by_default(self):
        self.api.create_adsets("456", "Campanha", "123", "789", self._targeting())

        payload = self.api._post.call_args.args[1]
        self.assertEqual(
            payload["targeting"]["targeting_automation"]["advantage_audience"],
            1,
        )

    def test_housing_adsets_keep_broad_audience_enabled(self):
        self.api.create_adsets("456", "Campanha", "123", "789", self._targeting(), 0)

        payload = self.api._post.call_args.args[1]
        self.assertEqual(
            payload["targeting"]["targeting_automation"]["advantage_audience"],
            1,
        )
        self.assertEqual(payload["targeting"]["age_min"], 18)
        self.assertEqual(payload["targeting"]["age_max"], 65)
        self.assertNotIn("flexible_spec", payload["targeting"])
        self.assertEqual(payload["targeting"]["geo_locations"]["places"], [])

    def test_housing_adset_update_keeps_broad_audience_enabled(self):
        self.api.update_adsets("adset-123", "456", "Campanha", "123", "789", self._targeting(), 0)

        payload = self.api._post.call_args.args[1]
        self.assertEqual(
            payload["targeting"]["targeting_automation"]["advantage_audience"],
            1,
        )

    def test_invalid_advantage_audience_falls_back_to_enabled(self):
        self.api.create_adsets("456", "Campanha", "123", "789", self._targeting(), "invalid")

        payload = self.api._post.call_args.args[1]
        self.assertEqual(
            payload["targeting"]["targeting_automation"]["advantage_audience"],
            1,
        )

    def test_create_campaign_preserves_json_special_ad_categories(self):
        self.api.create_campaign("456", "Campanha", "OUTCOME_LEADS", '["HOUSING"]', "AUCTION", "1000")

        payload = self.api._post.call_args.args[1]
        self.assertEqual(payload["special_ad_categories"], ["HOUSING"])

    def test_create_campaign_always_declares_housing_for_real_estate(self):
        self.api.create_campaign("456", "Campanha", "OUTCOME_LEADS", "['NONE']", "AUCTION", "1000")

        payload = self.api._post.call_args.args[1]
        self.assertEqual(payload["special_ad_categories"], ["HOUSING"])


class AdminHostRestrictionMiddlewareTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.middleware = AdminHostRestrictionMiddleware(lambda request: None)

    @override_settings(DEBUG=True)
    def test_admin_path_is_available_in_development(self):
        request = self.factory.get('/admin/', HTTP_HOST='localhost:8001')

        response = self.middleware.process_request(request)

        self.assertIsNone(response)
        self.assertFalse(hasattr(request, 'urlconf'))

    @override_settings(DEBUG=False)
    def test_admin_path_is_blocked_outside_the_admin_host_in_production(self):
        request = self.factory.get('/admin/', HTTP_HOST='localhost')

        response = self.middleware.process_request(request)

        self.assertEqual(response.status_code, 400)

    @override_settings(DEBUG=False)
    def test_production_admin_host_keeps_dedicated_admin_urlconf(self):
        request = self.factory.get('/', HTTP_HOST='admin.proxia.local')

        response = self.middleware.process_request(request)

        self.assertIsNone(response)
        self.assertEqual(request.urlconf, 'leads.admin_urls')


class CompanyTimezoneMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.middleware = CompanyTimezoneMiddleware(lambda request: None)
        self.factory = RequestFactory()

    def test_activates_company_timezone_for_request_and_cleans_up(self):
        request = self.factory.get('/')
        request.user = SimpleNamespace(
            is_authenticated=True,
            company=SimpleNamespace(time_zone='America/Los_Angeles'),
        )

        self.middleware.process_request(request)
        from django.utils import timezone
        self.assertEqual(timezone.get_current_timezone_name(), 'America/Los_Angeles')

        self.middleware.process_response(request, SimpleNamespace())
        self.assertEqual(timezone.get_current_timezone_name(), 'America/New_York')


class NetivEnterpriseAdminDisplayTests(SimpleTestCase):
    def setUp(self):
        self.model_admin = NetivEnterpriseAdmin(NetivEnterprise, admin.site)

    def test_unmapped_company_display_renders(self):
        result = self.model_admin.company_display(SimpleNamespace(company=None))

        self.assertIn('color:#c00', str(result))
        self.assertIn('— não mapeado —', str(result))

    def test_auto_mapped_display_renders(self):
        result = self.model_admin.auto_mapped_display(SimpleNamespace(auto_mapped=True))

        self.assertIn('color:#f39c12', str(result))
        self.assertIn('(auto)', str(result))
