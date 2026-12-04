from datetime import time, timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from clients.models import Central, Company, User
from distributions.configuration import update_ta_configuration
from distributions.models import CentralRouletteSchedule, ManualRouletteDistribution


class TAActivationConfigurationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.central = Central.objects.create(name="Central")
        cls.company = Company.objects.create(
            central=cls.central, name="Equipe", active=True,
            manual_roulette_enabled=True,
        )
        CentralRouletteSchedule.objects.create(
            central=cls.central, starts_at=time(0), ends_at=time(23, 59, 59, 999999),
            weekdays=list(range(7)),
        )
        cls.roulette = ManualRouletteDistribution.objects.create(company=cls.company)
        cls.actor = User.objects.create_user(
            username="gestor-ativacao", password="senha-teste",
            central=cls.central, company=cls.company,
        )
        cls.actor.groups.add(Group.objects.create(name="clientes"))

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_enable_records_activation_and_audit_atomically(self):
        now = timezone.now()
        with patch("distributions.configuration.timezone.now", return_value=now):
            company = update_ta_configuration(self.company.pk, 0, 5, self.actor)
        self.assertEqual(company.redistribution_activated_at, now)
        self.assertEqual(company.redistribution_version, 1)
        event = self.roulette.control_events.get()
        self.assertEqual(event.after_state["activated_at"], now.isoformat())
        self.assertIsNone(event.before_state["activated_at"])

    def test_minutes_change_and_noop_do_not_move_activation_cutoff(self):
        first = update_ta_configuration(self.company.pk, 0, 5, self.actor)
        later = first.redistribution_activated_at + timedelta(minutes=1)
        with patch("distributions.configuration.timezone.now", return_value=later):
            changed = update_ta_configuration(self.company.pk, 1, 10, self.actor)
            noop = update_ta_configuration(self.company.pk, 2, 10, self.actor)
        self.assertEqual(changed.redistribution_activated_at, first.redistribution_activated_at)
        self.assertEqual(noop.redistribution_activated_at, first.redistribution_activated_at)
        self.assertEqual(noop.redistribution_version, 2)
        self.assertEqual(self.roulette.control_events.count(), 2)

    def test_off_then_on_starts_a_new_cutoff(self):
        first = update_ta_configuration(self.company.pk, 0, 5, self.actor)
        disabled = update_ta_configuration(self.company.pk, 1, None, self.actor)
        self.assertIsNone(disabled.redistribution_activated_at)
        later = first.redistribution_activated_at + timedelta(minutes=1)
        with patch("distributions.configuration.timezone.now", return_value=later):
            enabled = update_ta_configuration(self.company.pk, 2, 5, self.actor)
        self.assertEqual(enabled.redistribution_activated_at, later)
        self.assertGreater(enabled.redistribution_activated_at, first.redistribution_activated_at)

    def test_explicit_confirmation_of_legacy_active_ta_starts_cutoff_now(self):
        Company.objects.filter(pk=self.company.pk).update(redistribution=5)
        now = timezone.now()
        with patch("distributions.configuration.timezone.now", return_value=now):
            company = update_ta_configuration(self.company.pk, 0, 5, self.actor)
        self.assertEqual(company.redistribution_activated_at, now)
        self.assertEqual(company.redistribution_version, 1)

    def test_unrelated_stale_save_preserves_activation_and_version(self):
        stale = Company.objects.get(pk=self.company.pk)
        activated = update_ta_configuration(self.company.pk, 0, 5, self.actor)
        stale.name = "Nome atualizado"
        stale.save()
        self.company.refresh_from_db()
        self.assertEqual(
            self.company.redistribution_activated_at, activated.redistribution_activated_at,
        )
        self.assertEqual(self.company.redistribution_version, 1)
        self.assertEqual(self.company.redistribution, 5)

    def test_ordinary_save_cannot_set_activation_timestamp(self):
        self.company.redistribution_activated_at = timezone.now()
        with self.assertRaises(ValidationError):
            self.company.save(update_fields=["redistribution_activated_at"])

    @patch("distributions.configuration.record_roulette_event", side_effect=ValueError("audit"))
    def test_audit_failure_does_not_persist_activation(self, audit):
        with self.assertRaises(ValueError):
            update_ta_configuration(self.company.pk, 0, 5, self.actor)
        self.company.refresh_from_db()
        self.assertIsNone(self.company.redistribution)
        self.assertIsNone(self.company.redistribution_activated_at)
        self.assertEqual(self.company.redistribution_version, 0)

    @override_settings(DEBUG=True, ALLOWED_HOSTS=["localhost", "testserver"])
    def test_status_and_update_api_expose_activation_timestamp(self):
        self.client.force_login(self.actor)
        response = self.client.post("/settings/distributions/ta/", {
            "company": self.company.pk, "enabled": "true",
            "minutes": "5", "expected_version": "0",
        }, HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.json()["activated_at"])
        status = self.client.get(
            "/settings/distributions/ta/status/", {"company": self.company.pk},
            HTTP_HOST="localhost",
        )
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["activated_at"], response.json()["activated_at"])
