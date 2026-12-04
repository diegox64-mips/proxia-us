from datetime import time, timedelta

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from chats.models import Context
from clients.models import Central, Company, User
from distributions.models import (
    CentralRouletteSchedule,
    LeadTAState,
    ManualRouletteDistribution,
    ManualRoulettePriority,
    TACycleAudit,
)
from distributions.roulette_marker import mark_last_initial_delivery
from distributions.roulette_reset import reset_empty_roulette_locked
from distributions.strategic import process_due_state, route_initial_lead
from distributions.ta_audit_export import build_ta_audit_xls, ta_export_rows


@override_settings(DEBUG=True, ALLOWED_HOSTS=["localhost", "testserver"])
class TACycleAuditTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client.defaults["HTTP_HOST"] = "localhost"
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
            company=self.company, is_active=True,
            activated_at=timezone.now(),
        )
        for position, user in enumerate(self.operators, 1):
            ManualRoulettePriority.objects.create(
                roulette=self.roulette, position=position, operator=user,
            )
        self.lead = Context.objects.create(
            central=self.central, company=self.company, status="1",
            provider="fb_mkt", strategic_origin="meta", name="Lead",
        )

    def tearDown(self):
        cache.clear()

    def expire(self):
        LeadTAState.objects.filter(lead=self.lead).update(
            due_at=timezone.now() - timedelta(seconds=1),
        )
        return process_due_state(self.lead.pk)

    def test_three_deliveries_share_one_audit_row(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        self.assertTrue(self.expire())
        self.assertTrue(self.expire())
        self.assertTrue(self.expire())

        audit = TACycleAudit.objects.get()
        self.assertEqual(
            [audit.deliveries[str(i)]["operator_id"] for i in (1, 2, 3)],
            [operator.pk for operator in self.operators],
        )
        self.assertEqual(audit.status, "completed")
        self.assertIsNotNone(audit.closed_at)
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.responsible_id)

    def test_ta_move_does_not_move_initial_delivery_marker(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        self.assertTrue(self.expire())
        self.roulette.refresh_from_db()
        rows = list(self.roulette.priorities.order_by("position"))

        mark_last_initial_delivery(self.roulette, rows)

        self.assertEqual(
            [row.operator_id for row in rows if row.is_last_initial_delivery],
            [self.operators[0].pk],
        )

    def test_clear_stops_ta_without_changing_owner_or_erasing_audit(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        self.lead.refresh_from_db()
        owner_id = self.lead.responsible_id
        with transaction.atomic():
            Central.objects.select_for_update().get(pk=self.central.pk)
            company = Company.objects.select_for_update().get(pk=self.company.pk)
            roulette = ManualRouletteDistribution.objects.select_for_update().get(
                pk=self.roulette.pk,
            )
            roulette.priorities.all().delete()
            roulette.version += 1
            roulette.save(update_fields=["version"])
            reset_empty_roulette_locked(company, roulette, actor=None)

        self.company.refresh_from_db()
        self.lead.refresh_from_db()
        self.roulette.refresh_from_db()
        self.assertIsNone(self.company.redistribution)
        self.assertFalse(self.roulette.is_active)
        self.assertEqual(self.lead.responsible_id, owner_id)
        self.assertEqual(self.lead.ta_state.status, "cancelled")
        self.assertEqual(TACycleAudit.objects.get().status, "cancelled")
        ManualRoulettePriority.objects.create(
            roulette=self.roulette, position=1, operator=self.operators[0],
        )
        rows = list(self.roulette.priorities.filter(
            is_current=True,
        ).order_by("position"))
        mark_last_initial_delivery(self.roulette, rows)
        self.assertFalse(any(
            row.is_last_initial_delivery for row in rows
        ))
        self.assertFalse(self.expire())

    def test_export_preserves_phone_as_text(self):
        self.lead.phone = "011999999999"
        self.lead.save(update_fields=["phone"])
        self.lead.refresh_from_db()
        route_initial_lead(self.lead.pk, send_notification=False)
        audit = TACycleAudit.objects.get()

        row = next(ta_export_rows(TACycleAudit.objects.all()))
        response = build_ta_audit_xls(TACycleAudit.objects.all())

        self.assertIsInstance(row[2], str)
        self.assertEqual(row[2], self.lead.phone)
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="historico-ta.xls"',
        )
        self.assertTrue(bytes(response.content).startswith(
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
        ))
        self.assertEqual(audit.phone, self.lead.phone)

    def test_admin_export_is_available_to_authorized_superuser(self):
        route_initial_lead(self.lead.pk, send_notification=False)
        admin_user = User.objects.create_user(
            username="admin-audit", password="senha-teste",
            central=self.central, company=self.company,
            is_staff=True, is_superuser=True,
        )
        self.client.force_login(admin_user)

        response = self.client.get(
            reverse("admin:distributions_tacycleaudit_export"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"], "application/vnd.ms-excel",
        )
