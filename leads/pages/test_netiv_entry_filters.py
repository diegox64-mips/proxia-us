import json
from unittest.mock import Mock, patch

from django.test import RequestFactory, TestCase

from chats.models import Context
from clients.models import Central, Company
from pages.netiv_api_client import (
    sync_netiv_appointments_to_django,
    sync_netiv_conversations_to_django,
)
from pages.tasks import _run_netiv_leads_sync, sync_netiv_leads_daily
from pages.netiv_webhook import netiv_lead_webhook


class NetivInvalidNameWebhookTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(
            name="Central NETIV",
            netiv_reject_invalid_name_enabled=True,
        )
        self.company = Company.objects.create(
            central=self.central,
            name="Equipe NETIV",
        )
        self.factory = RequestFactory()

    def post_lead(self, data):
        request = self.factory.post(
            "/api/webhook/netiv-lead/",
            data=json.dumps(data),
            content_type="application/json",
        )
        with patch(
            "pages.netiv_webhook._validate_webhook_secret",
            return_value=True,
        ), patch(
            "pages.netiv_utils.get_netiv_central",
            return_value=self.central,
        ):
            return netiv_lead_webhook(request)

    def test_phone_only_name_is_discarded_without_creating_lead(self):
        response = self.post_lead({
            "phone": "+55 (11) 99999-9999",
            "name": "+55 (11) 99999-9999",
            "netiv_conversation_id": 8001,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["action"], "skipped_invalid_name")
        self.assertFalse(Context.objects.exists())

    def test_phone_only_update_does_not_modify_existing_lead(self):
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider="netiv_ia",
            status="1",
            name="Nome existente",
            phone="11999999999",
            enterprise="1",
            netiv_conversation_id=8002,
        )
        previous_modified = lead.modified_date

        response = self.post_lead({
            "phone": "11999999999",
            "name": "11999999999",
            "enterprise_id": 2,
            "netiv_conversation_id": 8002,
        })

        lead.refresh_from_db()
        self.assertEqual(json.loads(response.content)["action"], "skipped_invalid_name")
        self.assertEqual(lead.name, "Nome existente")
        self.assertEqual(lead.enterprise, "1")
        self.assertEqual(lead.modified_date, previous_modified)

    def test_disabled_filter_keeps_existing_creation_flow(self):
        Central.objects.filter(pk=self.central.pk).update(
            netiv_reject_invalid_name_enabled=False,
        )
        self.central.default_netiv_company = self.company
        self.central.save(update_fields=["default_netiv_company"])

        response = self.post_lead({
            "phone": "11999999999",
            "name": "11999999999",
            "netiv_conversation_id": 8003,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["action"], "created")
        self.assertTrue(
            Context.objects.filter(
                netiv_conversation_id=8003,
                name="11999999999",
            ).exists()
        )

    def test_daily_and_manual_sync_skip_phone_only_names(self):
        api = Mock()
        api.get_conversations.return_value = {
            "conversations": [{
                "id": 8004,
                "contact_phone": "11999999999",
                "customer_name": "11999999999",
            }],
        }
        with patch(
            "pages.netiv_api_client.get_netiv_api_client",
            return_value=api,
        ), patch(
            "pages.netiv_utils.get_netiv_central",
            return_value=self.central,
        ), patch("pages.tasks._reset_context_sequence"):
            sync_netiv_leads_daily()
            self.assertEqual(
                _run_netiv_leads_sync("2026-10-20", "2026-10-20"),
                (0, 0, 0, ""),
            )

        self.assertFalse(Context.objects.exists())

    def test_legacy_conversation_and_appointment_sync_skip_invalid_names(self):
        api = Mock()
        api.get_conversations.return_value = {
            "conversations": [{
                "id": 8005,
                "contact_phone": "11999999999",
                "customer_name": "11999999999",
            }],
        }
        api.get_appointments.return_value = {
            "appointments": [{
                "customer_phone": "11999999999",
                "customer_name": "11999999999",
            }],
        }
        with patch(
            "pages.netiv_api_client.get_netiv_api_client",
            return_value=api,
        ), patch(
            "pages.netiv_utils.get_netiv_central",
            return_value=self.central,
        ):
            sync_netiv_conversations_to_django()
            sync_netiv_appointments_to_django()

        self.assertFalse(Context.objects.exists())
