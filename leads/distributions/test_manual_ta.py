from datetime import time, timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from chats.models import Context, Message
from clients.models import Central, Company, User
from distributions.configuration import update_ta_configuration
from distributions.helper import provisional_distribution
from distributions.models import (
    CentralRouletteSchedule, LeadTAState, LeadTransferLog, ManualRouletteDistribution,
    ManualRoulettePriority, ProvisionalDistribution, TACycleAudit,
)
from distributions.strategic import (
    maintain_company, manual_transfer_context_to_pool, process_due_state,
    route_initial_lead,
)
from distributions.tasks import send_assignment_push


class ManualTransferTATests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    @classmethod
    def setUpTestData(cls):
        cls.central = Central.objects.create(name="Central")
        cls.company = Company.objects.create(
            central=cls.central, name="Equipe", active=True,
            manual_roulette_enabled=True, redistribution=5,
            redistribution_activated_at=timezone.now(),
        )
        CentralRouletteSchedule.objects.create(
            central=cls.central, starts_at=time(0), ends_at=time(23, 59, 59, 999999),
            weekdays=list(range(7)),
        )
        operators = Group.objects.create(name="operadores")
        cls.operators = []
        for name in ("ana", "bruno", "carlos"):
            user = User.objects.create(
                username=name, first_name=name,
                central=cls.central, company=cls.company,
            )
            user.groups.add(operators)
            cls.operators.append(user)
        cls.manager = User.objects.create_user(
            username="gestor", password="senha-teste",
            central=cls.central, company=cls.company,
        )
        cls.manager.groups.add(Group.objects.create(name="clientes"))
        cls.roulette = ManualRouletteDistribution.objects.create(
            company=cls.company, is_active=True, activated_at=timezone.now(),
        )
        for position, user in enumerate(cls.operators, 1):
            ManualRoulettePriority.objects.create(
                roulette=cls.roulette, position=position, operator=user,
            )
        cls.lead = Context.objects.create(
            central=cls.central, company=cls.company, name="Lead",
            status="1", provider="fb_mkt", strategic_origin="meta",
        )

    def transfer(self, user=None, leads=None):
        distribution = ProvisionalDistribution.objects.create(
            central=self.central, company=self.company,
        )
        distribution.base_users.add(user or self.operators[0])
        provisional_distribution(
            leads or [self.lead.pk], distribution, "clientes",
            performed_by=self.manager,
        )
        self.lead.refresh_from_db()

    def expire(self):
        LeadTAState.objects.filter(lead=self.lead).update(
            due_at=timezone.now() - timedelta(seconds=1),
        )
        changed = process_due_state(self.lead.pk)
        self.lead.refresh_from_db()
        return changed

    def test_manual_delivery_starts_ta_and_three_deliveries_return_to_pool(self):
        self.transfer()
        state = self.lead.ta_state
        self.assertFalse(self.lead.manual_distribution_protected)
        self.assertEqual(state.deliveries, 1)
        self.assertEqual(state.delivered_at, self.lead.assigned_at)
        self.assertEqual(state.due_at, self.lead.assigned_at + timedelta(minutes=5))
        self.assertFalse(process_due_state(self.lead.pk))
        for user in self.operators[1:]:
            self.assertTrue(self.expire())
            self.assertEqual(self.lead.responsible_id, user.pk)
        self.assertTrue(self.expire())
        self.assertIsNone(self.lead.responsible_id)
        self.assertFalse(self.expire())
        audit = TACycleAudit.objects.get(cycle_id=state.cycle_id)
        self.assertEqual(audit.status, "completed")
        self.assertEqual(
            [audit.deliveries[str(i)]["operator_id"] for i in (1, 2, 3)],
            [user.pk for user in self.operators],
        )
        logs = list(LeadTransferLog.objects.filter(
            lead=self.lead, event_kind="movement",
        ).order_by("pk"))
        self.assertEqual(len(logs), 4)
        self.assertEqual(logs[0].source, "manual")
        self.assertEqual(logs[0].performed_by_id, self.manager.pk)
        self.assertTrue(all(log.cycle_id == state.cycle_id for log in logs))
        self.roulette.refresh_from_db()
        self.assertEqual(self.roulette.next_position, 1)

    def test_old_creation_date_cannot_be_redistributed_by_existing_cycle(self):
        self.transfer()
        LeadTransferLog.objects.filter(
            lead=self.lead, event_kind="movement",
        ).update(created_date=timezone.now() - timedelta(days=1))
        Context.objects.filter(pk=self.lead.pk).update(
            created_date=timezone.now() - timedelta(days=1),
        )
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertEqual(self.lead.transfers.filter(event_kind="movement").count(), 1)
        self.assertTrue(self.lead.transfers.filter(
            event_kind="decision", reason_code="outside_business_day",
        ).exists())

    @override_settings(DEBUG=True, ALLOWED_HOSTS=["localhost", "testserver"])
    def test_crm_transfer_of_two_leads_starts_independent_cycles(self):
        other = Context.objects.create(
            central=self.central, company=self.company, status="1",
            name="Outro lead", provider="site", strategic_origin="manual",
        )
        self.client.force_login(self.manager)
        response = self.client.post("/leads/transfer/", {
            "type": "transferAll",
            "contexts[]": [self.lead.pk, other.pk],
            "users[]": [self.operators[0].pk],
        }, HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 200, response.get("Location"))
        states = LeadTAState.objects.filter(lead__in=[self.lead, other])
        self.assertEqual(states.count(), 2)
        self.assertEqual(len(set(states.values_list("cycle_id", flat=True))), 2)
        self.assertEqual(TACycleAudit.objects.filter(status="waiting").count(), 2)

    def test_lead_created_yesterday_does_not_start_manual_ta_today(self):
        Context.objects.filter(pk=self.lead.pk).update(
            created_date=timezone.now() - timedelta(days=10),
        )
        self.transfer()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())
        self.assertEqual(
            self.lead.transfers.latest("pk").reason_code,
            "outside_business_day",
        )

    def test_old_first_distribution_gets_activation_cutoff_reason(self):
        self.transfer()
        first = self.lead.transfers.get(event_kind="movement")
        LeadTransferLog.objects.filter(pk=first.pk).update(
            created_date=timezone.now() - timedelta(days=1),
        )
        self.transfer(self.operators[1])
        self.assertEqual(
            self.lead.transfers.latest("pk").reason_code,
            "ta_activation_cutoff",
        )

    def test_manual_recipient_outside_roulette_uses_current_pointer(self):
        outside = User.objects.create(
            username="fora", central=self.central, company=self.company,
        )
        outside.groups.add(Group.objects.get(name="operadores"))
        self.roulette.next_position = 2
        self.roulette.save(update_fields=["next_position"])
        self.transfer(outside)
        self.assertIsNone(self.lead.ta_state.position)
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[1].pk)

    def test_repeated_recipient_uses_first_matching_slot(self):
        ManualRoulettePriority.objects.create(
            roulette=self.roulette, position=4, operator=self.operators[0],
        )
        self.transfer()
        self.assertEqual(self.lead.ta_state.position, 1)
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[1].pk)

    def test_manual_delivery_starts_ta_without_automatic_roulette(self):
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.transfer()
        self.assertFalse(self.lead.manual_distribution_protected)
        self.assertEqual(self.lead.ta_state.status, "waiting")
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[1].pk)
        self.assertEqual(self.lead.ta_state.queue_kind, "manual")

    @patch("distributions.helper.send_push_notification", return_value=204)
    def test_manual_cycle_push_is_allowed_while_automatic_roulette_is_stopped(self, send):
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.transfer()
        state = self.lead.ta_state
        args = (
            self.lead.pk, self.lead.responsible_id,
            self.lead.assignment_revision, str(state.cycle_id), state.generation,
        )
        self.assertTrue(send_assignment_push.run(*args))
        send.assert_called_once_with(self.operators[0], self.lead)

    def test_disabled_ta_keeps_manual_transfer_protected(self):
        self.company.redistribution = None
        self.company.save(update_fields=["redistribution"])
        self.transfer()
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())
        self.assertFalse(TACycleAudit.objects.exists())

    def test_attended_or_sensitive_leads_do_not_start_ta(self):
        for field, value in (
            ("first_response", timezone.now()), ("status", "2"),
            ("do_not_redistribute", True),
        ):
            with self.subTest(field=field):
                attributes = {"status": "1", field: value}
                lead = Context.objects.create(
                    central=self.central, company=self.company,
                    name="Protegido", **attributes,
                )
                self.transfer(leads=[lead.pk])
                self.assertFalse(LeadTAState.objects.filter(lead=lead).exists())
        Message.objects.create(context=self.lead, content="arquivo", media="doc.pdf")
        self.transfer()
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())

    def test_same_owner_preserves_cycle_deadline_and_delivery_count(self):
        self.transfer()
        before = self.lead.ta_state
        self.transfer()
        after = self.lead.ta_state
        self.assertEqual(after.cycle_id, before.cycle_id)
        self.assertEqual(after.due_at, before.due_at)
        self.assertEqual(after.deliveries, 1)
        self.assertEqual(TACycleAudit.objects.count(), 1)

    @patch("distributions.helper.send_push_notification")
    def test_retransfer_replaces_old_cycle_and_invalidates_old_push(self, send):
        route_initial_lead(self.lead.pk, send_notification=False)
        self.lead.refresh_from_db()
        old = self.lead.ta_state
        args = (
            self.lead.pk, self.lead.responsible_id, self.lead.assignment_revision,
            str(old.cycle_id), old.generation,
        )
        self.transfer(self.operators[1])
        self.assertNotEqual(self.lead.ta_state.cycle_id, old.cycle_id)
        self.assertEqual(TACycleAudit.objects.get(cycle_id=old.cycle_id).status, "cancelled")
        self.assertEqual(self.lead.ta_state.deliveries, 1)
        self.assertFalse(send_assignment_push.run(*args))
        send.assert_not_called()

    def test_explicit_manual_reassignment_can_admit_previously_protected_lead(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        manual_transfer_context_to_pool(self.lead.pk, self.manager)
        self.transfer()
        self.assertFalse(self.lead.manual_distribution_protected)
        self.assertEqual(self.lead.ta_state.status, "waiting")
        self.assertTrue(self.expire())

    def test_ordinary_save_cannot_remove_manual_protection(self):
        manual_transfer_context_to_pool(self.lead.pk, self.manager)
        self.lead.refresh_from_db()
        self.lead.manual_distribution_protected = False
        with self.assertRaises(ValidationError):
            self.lead.save(update_fields=["manual_distribution_protected"])

    @patch("distributions.strategic.sync_ta_audit", side_effect=ValueError("audit"))
    def test_audit_failure_rolls_back_manual_assignment(self, audit):
        with self.assertRaises(ValueError), transaction.atomic():
            self.transfer()
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.responsible_id)
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())
        self.assertFalse(LeadTransferLog.objects.filter(lead=self.lead).exists())

    def test_first_manual_or_automatic_transfer_yesterday_blocks_new_cycle(self):
        for source in ("manual", "roulette", ""):
            with self.subTest(source=source):
                lead = Context.objects.create(
                    central=self.central, company=self.company, name="Carteira antiga",
                    status="1", responsible=self.operators[0], strategic_transferred=True,
                )
                first = LeadTransferLog.objects.create(
                    central=self.central, company=self.company, lead=lead,
                    to_user=self.operators[0], source=source,
                )
                LeadTransferLog.objects.filter(pk=first.pk).update(
                    created_date=timezone.now() - timedelta(days=1),
                )
                self.transfer(self.operators[1], leads=[lead.pk])
                lead.refresh_from_db()
                self.assertEqual(lead.responsible_id, self.operators[1].pk)
                self.assertTrue(lead.manual_distribution_protected)
                self.assertFalse(LeadTAState.objects.filter(lead=lead).exists())

    def test_latest_transfer_today_does_not_hide_first_transfer_yesterday(self):
        self.transfer()
        first = self.lead.transfers.get(event_kind="movement")
        LeadTransferLog.objects.filter(pk=first.pk).update(
            created_date=timezone.now() - timedelta(days=1),
        )
        self.transfer(self.operators[1])
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertEqual(TACycleAudit.objects.count(), 1)
        self.assertEqual(
            self.lead.transfers.latest("pk").reason_code,
            "ta_activation_cutoff",
        )
        self.assertFalse(self.expire())

    def test_existing_owner_without_transfer_history_fails_closed(self):
        self.lead.responsible = self.operators[0]
        self.lead.save(update_fields=["responsible"])
        self.transfer(self.operators[1])
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())

    def test_midnight_cancels_cycle_without_changing_owner(self):
        self.transfer()
        tomorrow = timezone.now() + timedelta(days=1)
        with patch("distributions.strategic.timezone.now", return_value=tomorrow):
            self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertTrue(self.lead.transfers.filter(
            event_kind="decision", reason_code="outside_business_day",
        ).exists())
        self.assertEqual(self.lead.transfers.filter(event_kind="movement").count(), 1)

    def test_stopping_automatic_roulette_does_not_stop_manual_ta_cycle(self):
        self.transfer()
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[1].pk)
        self.assertEqual(self.lead.ta_state.status, "waiting")
        self.assertEqual(self.lead.ta_state.queue_kind, "manual")

    def test_cutoff_includes_midnight_but_excludes_previous_second(self):
        midnight = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        Company.objects.filter(pk=self.company.pk).update(redistribution_activated_at=midnight)
        for at, expected in ((midnight, True), (midnight - timedelta(seconds=1), False)):
            with self.subTest(at=at):
                lead = Context.objects.create(
                    central=self.central, company=self.company,
                    name="Limite do dia", responsible=self.operators[0],
                    status="1", strategic_transferred=True,
                )
                log = LeadTransferLog.objects.create(
                    central=self.central, company=self.company,
                    lead=lead, to_user=self.operators[0], source="manual",
                )
                LeadTransferLog.objects.filter(pk=log.pk).update(created_date=at)
                self.transfer(self.operators[1], leads=[lead.pk])
                self.assertEqual(
                    LeadTAState.objects.filter(lead=lead, status="waiting").exists(),
                    expected,
                )

    def test_automatic_cycle_with_historical_first_transfer_is_cancelled(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        LeadTransferLog.objects.filter(lead=self.lead, event_kind="movement").update(
            created_date=timezone.now() - timedelta(days=1),
        )
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")

    def test_closed_schedule_does_not_admit_manual_delivery(self):
        now = timezone.now().replace(hour=12)
        CentralRouletteSchedule.objects.filter(central=self.central).update(
            starts_at=time(8), ends_at=time(10), weekdays=[now.weekday()],
        )
        with patch("distributions.strategic.timezone.now", return_value=now):
            self.transfer()
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())
        self.assertTrue(self.lead.manual_distribution_protected)

    def test_company_round_closes_previous_day_even_before_deadline(self):
        self.transfer()
        tomorrow = timezone.now() + timedelta(days=1)
        LeadTAState.objects.filter(lead=self.lead).update(
            due_at=tomorrow + timedelta(minutes=5),
        )
        with patch("distributions.strategic.timezone.now", return_value=tomorrow):
            self.assertGreaterEqual(maintain_company(self.company.pk), 1)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")

    @patch("distributions.helper.send_push_notification")
    def test_delayed_push_is_blocked_after_midnight_or_roulette_stop(self, send):
        self.transfer()
        state = self.lead.ta_state
        args = (
            self.lead.pk, self.lead.responsible_id, self.lead.assignment_revision,
            str(state.cycle_id), state.generation,
        )
        with patch(
            "distributions.tasks.timezone.now",
            return_value=timezone.now() + timedelta(days=1),
        ):
            self.assertFalse(send_assignment_push.run(*args))
        self.roulette.is_active = False
        self.roulette.save(update_fields=["is_active"])
        self.assertFalse(send_assignment_push.run(*args))
        send.assert_not_called()

    def test_delivery_before_activation_cannot_enter_by_manual_retransfer(self):
        self.transfer()
        cutoff = timezone.now()
        Company.objects.filter(pk=self.company.pk).update(
            redistribution_activated_at=cutoff,
        )
        self.transfer(self.operators[1])
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertEqual(TACycleAudit.objects.count(), 1)
        self.assertEqual(self.lead.transfers.latest("pk").reason_code, "ta_activation_cutoff")

    def test_roulette_delivery_while_ta_disabled_is_not_adopted_when_enabled(self):
        self.company.redistribution = None
        self.company.redistribution_activated_at = None
        update_ta_configuration(self.company.pk, 0, None, self.manager)
        route_initial_lead(self.lead.pk, send_notification=False)
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.ta_state.minutes)
        self.assertIsNone(self.lead.ta_state.due_at)
        update_ta_configuration(self.company.pk, 1, 5, self.manager)
        self.assertTrue(process_due_state(self.lead.pk))
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertFalse(TACycleAudit.objects.exists())

    def test_reenable_invalidates_prior_cycle_without_moving_owner(self):
        self.transfer()
        old_cycle = self.lead.ta_state.cycle_id
        update_ta_configuration(self.company.pk, 0, None, self.manager)
        company = update_ta_configuration(self.company.pk, 1, 5, self.manager)
        self.assertGreater(company.redistribution_activated_at, self.lead.assigned_at)
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.cycle_id, old_cycle)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertTrue(self.lead.transfers.filter(
            event_kind="decision", reason_code="ta_activation_cutoff",
        ).exists())

    def test_missing_activation_fails_closed_for_manual_and_automatic_ta(self):
        Company.objects.filter(pk=self.company.pk).update(redistribution_activated_at=None)
        self.transfer()
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())
        other = Context.objects.create(
            central=self.central, company=self.company, status="1", name="Novo",
            provider="fb_mkt", strategic_origin="meta",
        )
        route_initial_lead(other.pk, send_notification=False)
        other.refresh_from_db()
        self.assertIsNotNone(other.responsible_id)
        self.assertIsNone(other.ta_state.minutes)
        self.assertIsNone(other.ta_state.due_at)
        self.assertFalse(TACycleAudit.objects.exists())

    def test_missing_schedule_does_not_admit_manual_ta(self):
        CentralRouletteSchedule.objects.filter(central=self.central).delete()
        self.transfer()
        self.assertTrue(self.lead.manual_distribution_protected)
        self.assertFalse(LeadTAState.objects.filter(lead=self.lead).exists())

    def test_disabling_roulette_mode_does_not_return_manual_delivery_to_pool(self):
        self.transfer()
        Company.objects.filter(pk=self.company.pk).update(manual_roulette_enabled=False)
        self.assertTrue(self.expire())
        self.assertEqual(self.lead.responsible_id, self.operators[0].pk)
        self.assertEqual(self.lead.ta_state.status, "cancelled")

    def test_receipt_exactly_at_activation_cutoff_is_eligible(self):
        first = LeadTransferLog.objects.create(
            central=self.central, company=self.company, lead=self.lead,
            to_user=self.operators[0], source="roulette",
        )
        LeadTransferLog.objects.filter(pk=first.pk).update(
            created_date=self.company.redistribution_activated_at,
        )
        self.lead.responsible = self.operators[0]
        self.lead.save(update_fields=["responsible"])
        self.transfer(self.operators[1])
        self.assertEqual(self.lead.ta_state.status, "waiting")
        self.assertFalse(self.lead.manual_distribution_protected)
