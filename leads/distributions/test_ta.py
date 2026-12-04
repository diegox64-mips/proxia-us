from datetime import time, timedelta
from importlib import import_module
import json
from threading import Event, Thread
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.apps import apps
from django.core.cache import cache
from django.db import close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token

from chats.models import Condition, Context, ContextHistory, Message
from chats.services import mark_lead_as_viewed
from clients.models import AutomaticDistributionUser, Central, Company, User
from distributions.models import (
    CentralRouletteSchedule, LeadTAState, LeadTransferLog, ManualRouletteDistribution,
    ManualRoulettePriority, RouletteControlEvent,
)
from distributions.strategic import (
    maintain_company, manual_transfer_context_to_pool, process_due_state,
    route_initial_lead,
)
from distributions.tasks import dispatch_ta_companies, send_assignment_push
from distributions.testing import UnboundedFlushMixin
from pages.tasks import distribute_operators_leads


class TADistributionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.central = Central.objects.create(name="Central")
        self.company = Company.objects.create(
            name="Equipe", central=self.central, active=True,
            manual_roulette_enabled=True, redistribution=5,
            redistribution_activated_at=timezone.now(),
        )
        CentralRouletteSchedule.objects.create(
            central=self.central, starts_at=time(0), ends_at=time(23, 59, 59, 999999),
            weekdays=list(range(7)),
        )
        group = Group.objects.create(name="operadores")
        self.operators = []
        for name in ("ana", "bruno", "carlos"):
            user = User.objects.create_user(
                username=name, password="senha-teste",
                central=self.central, company=self.company,
                first_name=name,
            )
            user.groups.add(group)
            self.operators.append(user)
        self.roulette = ManualRouletteDistribution.objects.create(
            company=self.company, is_active=True, activated_at=timezone.now(),
        )
        for position, user in enumerate(self.operators, 1):
            ManualRoulettePriority.objects.create(
                roulette=self.roulette, position=position, operator=user,
            )
        self.lead = Context.objects.create(
            central=self.central, company=self.company, status="1",
            provider="fb_mkt", strategic_origin="meta", name="Lead",
        )

    def expire(self):
        LeadTAState.objects.filter(lead=self.lead).update(
            due_at=timezone.now() - timedelta(seconds=1),
        )
        return process_due_state(self.lead.pk)

    def test_three_deliveries_and_return_are_idempotent(self):
        self.assertTrue(route_initial_lead(self.lead.pk))
        for operator in self.operators:
            self.lead.refresh_from_db()
            self.assertEqual(self.lead.responsible_id, operator.pk)
            self.assertFalse(process_due_state(self.lead.pk))
            self.assertTrue(self.expire())
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.responsible_id)
        self.assertEqual(self.lead.ta_state.status, "completed")
        self.assertFalse(self.expire())
        logs = list(LeadTransferLog.objects.filter(
            lead=self.lead, event_kind="movement",
        ).order_by("pk"))
        self.assertEqual(len(logs), 4)
        self.assertEqual(
            [(log.from_user_id, log.to_user_id) for log in logs],
            [(None, self.operators[0].pk),
             (self.operators[0].pk, self.operators[1].pk),
             (self.operators[1].pk, self.operators[2].pk),
             (self.operators[2].pk, None)],
        )
        self.assertFalse(ContextHistory.objects.filter(lead=self.lead).exists())

    def test_attachment_cancels_without_moving_lead(self):
        route_initial_lead(self.lead.pk)
        Message.objects.create(context=self.lead, content="arquivo", media="file.pdf")
        self.assertFalse(self.expire())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertTrue(LeadTransferLog.objects.filter(
            lead=self.lead, reason_code="sensitive_case",
        ).exists())

    def test_manual_pool_transfer_closes_and_prevents_reentry(self):
        route_initial_lead(self.lead.pk)
        self.assertTrue(manual_transfer_context_to_pool(
            self.lead.pk, self.operators[0],
        ))
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.responsible_id)
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertTrue(route_initial_lead(self.lead.pk))
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.responsible_id)

    def test_operator_deactivation_preserves_managed_and_protected_leads(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        ordinary = Context.objects.create(
            central=self.central, company=self.company, provider="site",
            responsible=self.operators[0], status="1",
        )
        protected = Context.objects.create(
            central=self.central, company=self.company, provider="site",
            responsible=self.operators[0], status="1",
            manual_distribution_protected=True,
        )
        distribute_operators_leads(json.dumps({"user": self.operators[0].pk}))
        ordinary.refresh_from_db()
        protected.refresh_from_db()
        self.lead.refresh_from_db()
        self.assertIsNone(ordinary.responsible_id)
        self.assertEqual(protected.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)

    def test_ta_configuration_rejects_stale_revision_and_invalid_minutes(self):
        manager = User.objects.create_user(
            username="gestor", password="senha-teste",
            central=self.central, company=self.company,
        )
        manager.groups.add(Group.objects.create(name="clientes"))
        self.client.force_login(manager)
        status_url = f"/settings/distributions/ta/status/?company={self.company.pk}"
        status = self.client.get(status_url)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["minutes"], 5)
        self.assertEqual(status["Cache-Control"], "no-store")
        url = "/settings/distributions/ta/"
        payload = {
            "company": self.company.pk, "enabled": "true",
            "minutes": "10", "expected_version": "0",
        }
        saved = self.client.post(url, payload)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["version"], 1)
        self.assertEqual(self.client.post(url, payload).status_code, 409)
        payload.update(minutes="4", expected_version="1")
        self.assertEqual(self.client.post(url, payload).status_code, 400)
        self.company.refresh_from_db()
        self.assertEqual(self.company.redistribution, 10)

    def test_ta_configuration_scope_and_permissions(self):
        manager = User.objects.create_user(
            username="gestor", password="senha-teste",
            central=self.central, company=self.company,
        )
        manager.groups.add(Group.objects.create(name="clientes"))
        other = Company.objects.create(central=self.central, name="Outra equipe")
        self.client.force_login(manager)
        response = self.client.get(
            f"/settings/distributions/ta/status/?company={other.pk}",
        )
        self.assertEqual(response.status_code, 404)
        self.client.force_login(self.operators[0])
        response = self.client.get(
            f"/settings/distributions/ta/status/?company={self.company.pk}",
        )
        self.assertEqual(response.status_code, 403)

    @patch("distributions.tasks.send_assignment_push.delay")
    def test_push_is_enqueued_only_after_commit(self, enqueue):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            route_initial_lead(self.lead.pk)
            enqueue.assert_not_called()
        self.assertEqual(len(callbacks), 1)
        enqueue.assert_called_once()

    @patch("distributions.tasks.send_assignment_push.delay")
    def test_rolled_back_assignment_does_not_send_push(self, enqueue):
        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    route_initial_lead(self.lead.pk)
                    raise ValueError("rollback")
            except ValueError:
                pass
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.responsible_id)
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())
        enqueue.assert_not_called()

    @patch("distributions.helper.send_push_notification")
    def test_stale_push_is_not_sent_after_manual_transfer(self, send):
        route_initial_lead(self.lead.pk, send_notification=False)
        self.lead.refresh_from_db()
        state = self.lead.ta_state
        args = (
            self.lead.pk, self.lead.responsible_id,
            self.lead.assignment_revision, str(state.cycle_id), state.generation,
        )
        manual_transfer_context_to_pool(self.lead.pk, self.operators[0])
        self.assertFalse(send_assignment_push.run(*args))
        send.assert_not_called()

    def test_stopped_roulette_cancels_without_moving_owner(self):
        route_initial_lead(self.lead.pk)
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.assertTrue(process_due_state(self.lead.pk))
        self.assertFalse(self.expire())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertTrue(LeadTransferLog.objects.filter(
            lead=self.lead, reason_code="roulette_stopped",
        ).exists())

    def test_stopping_and_restarting_does_not_revive_old_roulette_cycle(self):
        route_initial_lead(self.lead.pk)
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.roulette.is_active = True
        self.roulette.control_generation += 1
        self.roulette.activated_at = timezone.now()
        self.roulette.save(update_fields=["is_active", "control_generation", "activated_at"])
        self.assertTrue(process_due_state(self.lead.pk))
        self.assertFalse(self.expire())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertTrue(LeadTransferLog.objects.filter(
            lead=self.lead, reason_code="roulette_stopped",
        ).exists())

    @patch("distributions.tasks.process_ta_company.apply_async")
    def test_dispatch_includes_inactive_company_with_open_cycle(self, dispatch):
        route_initial_lead(self.lead.pk)
        self.company.active = False
        self.company.save(update_fields=["active"])
        dispatch_ta_companies()
        dispatch.assert_any_call(args=[self.company.pk], expires=14)
        self.assertTrue(process_due_state(self.lead.pk))
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")

    def test_round_does_not_starve_valid_leads_behind_untrusted_origins(self):
        for index in range(101):
            Context.objects.create(
                central=self.central, company=self.company, status="1",
                provider="unknown", name=f"Outro {index}",
            )
        Context.objects.filter(company=self.company, provider="unknown").update(
            created_date=self.lead.created_date - timedelta(seconds=1),
        )
        self.assertGreaterEqual(maintain_company(self.company.pk), 1)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)

    def test_netiv_phone_only_name_is_not_admitted(self):
        lead = Context.objects.create(
            central=self.central, company=self.company, status="1",
            provider="netiv_ia", strategic_origin="netiv", netiv_contact_id=123,
            do_not_redistribute=True, name="(11) 99999-9999",
        )
        maintain_company(self.company.pk)
        lead.refresh_from_db()
        self.assertIsNone(lead.responsible_id)
        self.assertFalse(LeadTAState.objects.filter(lead=lead).exists())

    def test_unknown_legacy_origin_does_not_enter_roulette(self):
        lead = Context.objects.create(
            central=self.central, company=self.company, status="1",
            provider="fb_mkt", name="Lead legado",
        )
        route_initial_lead(lead.pk)
        lead.refresh_from_db()
        self.assertIsNone(lead.responsible_id)
        self.assertFalse(LeadTAState.objects.filter(lead=lead).exists())

    def test_netiv_without_roulette_uses_company_sequential_queue(self):
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.company.on_duty = True
        self.company.manual_roulette_enabled = False
        self.company.save(update_fields=["on_duty", "manual_roulette_enabled"])
        for operator in self.operators:
            operator.on_duty = True
            operator.save(update_fields=["on_duty"])
        AutomaticDistributionUser.objects.create(
            central=self.central, company=self.company,
        )
        lead = Context.objects.create(
            central=self.central, company=self.company, status="1",
            provider="netiv_ia", strategic_origin="netiv",
            netiv_contact_id=124, do_not_redistribute=True, name="Maria",
        )
        route_initial_lead(lead.pk)
        lead.refresh_from_db()
        self.assertEqual(lead.responsible_id, self.operators[0].pk)
        self.assertEqual(lead.ta_state.queue_kind, "sequential")
        self.assertTrue(lead.do_not_redistribute)

    def test_repeated_operator_in_distinct_roulette_slots(self):
        slot = self.roulette.priorities.get(position=3)
        slot.operator = self.operators[0]
        slot.save(update_fields=["operator"])
        route_initial_lead(self.lead.pk)
        self.assertTrue(self.expire())
        self.assertTrue(self.expire())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.deliveries, 3)
        self.assertTrue(self.expire())
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.responsible_id)

    def test_roulette_takes_over_without_fake_receipt(self):
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.company.on_duty = True
        self.company.manual_roulette_enabled = False
        self.company.save(update_fields=["on_duty", "manual_roulette_enabled"])
        self.operators[0].on_duty = True
        self.operators[0].save(update_fields=["on_duty"])
        AutomaticDistributionUser.objects.create(
            central=self.central, company=self.company,
        )
        route_initial_lead(self.lead.pk)
        self.company.manual_roulette_enabled = True
        self.company.save(update_fields=["manual_roulette_enabled"])
        self.roulette.is_active = True
        self.roulette.activated_at = timezone.now()
        self.roulette.control_generation += 1
        self.roulette.save(update_fields=["is_active", "activated_at", "control_generation"])
        before = timezone.now()
        self.assertTrue(process_due_state(self.lead.pk))
        self.lead.refresh_from_db()
        state = self.lead.ta_state
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(state.deliveries, 1)
        self.assertGreaterEqual(state.due_at, before + timedelta(minutes=5))
        self.assertEqual(
            LeadTransferLog.objects.filter(lead=self.lead, event_kind="movement").count(),
            1,
        )
        self.assertFalse(process_due_state(self.lead.pk))

    def test_view_stops_cycle_and_preserves_normal_history(self):
        route_initial_lead(self.lead.pk)
        mark_lead_as_viewed(self.lead.pk, self.operators[0])
        self.assertTrue(self.expire())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertEqual(ContextHistory.objects.filter(lead=self.lead).count(), 1)

    def test_bought_condition_closes_cycle_even_if_later_removed(self):
        route_initial_lead(self.lead.pk)
        self.lead.refresh_from_db()
        self.lead.condition = Condition.objects.create(name="Comprou")
        self.lead.save(update_fields=["condition"])
        self.lead.condition = None
        self.lead.save(update_fields=["condition"])
        self.assertFalse(self.expire())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")

    def test_stale_crm_form_is_rejected_before_view_or_history(self):
        route_initial_lead(self.lead.pk)
        self.client.force_login(self.operators[0])
        response = self.client.post(
            f"/chat/{self.lead.pk}/",
            {"assignment_revision": 0, "name": "Nome obsoleto"},
        )
        self.assertEqual(response.status_code, 409, response.get("Location"))
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.name, "Lead")
        self.assertEqual(self.lead.status, "1")
        self.assertFalse(ContextHistory.objects.filter(lead=self.lead).exists())

    def test_current_crm_form_can_attend_lead(self):
        route_initial_lead(self.lead.pk)
        self.lead.refresh_from_db()
        self.client.force_login(self.operators[0])
        response = self.client.post(
            f"/chat/{self.lead.pk}/",
            {
                "assignment_revision": self.lead.assignment_revision,
                "name": "Nome atualizado", "phone": "11999999999",
                "email": "cliente@example.com",
                "responsible": self.operators[0].pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.name, "Nome atualizado")
        self.assertEqual(self.lead.status, "2")
        self.assertIsNotNone(self.lead.first_response)

    def test_stale_mobile_update_is_rejected_before_history(self):
        route_initial_lead(self.lead.pk)
        token = Token.objects.create(user=self.operators[0])
        response = self.client.put(
            f"/bff-mobile/v1/leads/{self.lead.pk}/",
            data='{"assignment_revision": 0, "name": "Nome obsoleto"}',
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token.key}",
        )
        self.assertEqual(response.status_code, 409)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.name, "Lead")
        self.assertFalse(ContextHistory.objects.filter(lead=self.lead).exists())

    def test_current_mobile_update_can_attend_lead(self):
        route_initial_lead(self.lead.pk)
        self.lead.refresh_from_db()
        token = Token.objects.create(user=self.operators[0])
        condition = Condition.objects.create(name="Em atendimento", flow="top")
        response = self.client.put(
            f"/bff-mobile/v1/leads/{self.lead.pk}/",
            data={
                "assignment_revision": self.lead.assignment_revision,
                "name": "Nome atualizado", "phone": "11999999999",
                "email": "cliente@example.com", "condition": condition.pk,
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token.key}",
        )
        self.assertEqual(response.status_code, 200)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.name, "Nome atualizado")
        self.assertEqual(self.lead.condition_id, condition.pk)
        self.assertEqual(response.json()["lead"]["assignment_revision"], self.lead.assignment_revision)

    @patch.dict("os.environ", {"API_TOKEN": "local-test-token"})
    def test_stale_legacy_api_update_is_rejected_before_history(self):
        route_initial_lead(self.lead.pk)
        response = self.client.put(
            f"/api/v1.0/leads/{self.lead.pk}",
            data='{"assignment_revision": 0, "comments": "texto antigo"}',
            content_type="application/json",
            HTTP_API_TOKEN="local-test-token",
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(ContextHistory.objects.filter(lead=self.lead).exists())


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL row locks")
class TAConcurrencyTests(UnboundedFlushMixin, TransactionTestCase):
    def setUp(self):
        TADistributionTests.setUp(self)

    def test_view_wins_against_pending_ta_worker(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        LeadTAState.objects.filter(lead=self.lead).update(
            due_at=timezone.now() - timedelta(seconds=1),
        )
        started, finished = Event(), Event()
        errors = []

        def run_worker():
            close_old_connections()
            try:
                started.set()
                process_due_state(self.lead.pk)
            except Exception as exc:
                errors.append(exc)
            finally:
                connection.close()
                finished.set()

        with transaction.atomic():
            Central.objects.select_for_update().get(pk=self.central.pk)
            Company.objects.select_for_update().get(pk=self.company.pk)
            worker = Thread(target=run_worker)
            worker.start()
            self.assertTrue(started.wait(5))
            self.assertFalse(finished.wait(0.25))
            mark_lead_as_viewed(self.lead.pk, self.operators[0])
        worker.join(timeout=10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
