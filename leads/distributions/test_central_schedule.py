from datetime import datetime, time
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from clients.models import Central, Company, User
from distributions.models import ManualRouletteDistribution, RouletteControlEvent
from distributions.schedule import (
    can_adjust,
    schedule_state,
    update_central_schedule,
    validate_schedule,
)


class CentralScheduleRulesTests(SimpleTestCase):
    def setUp(self):
        self.schedule = SimpleNamespace(
            starts_at=time(8), ends_at=time(18), weekdays=[0, 1, 2, 3, 4],
        )
        self.monday = datetime(2026, 11, 2, tzinfo=ZoneInfo('America/New_York'))

    def test_boundaries_and_weekday(self):
        self.assertFalse(can_adjust(self.schedule, self.monday.replace(hour=7, minute=59)))
        self.assertTrue(can_adjust(self.schedule, self.monday.replace(hour=8)))
        self.assertTrue(can_adjust(self.schedule, self.monday.replace(hour=17, minute=59)))
        self.assertFalse(can_adjust(self.schedule, self.monday.replace(hour=18)))
        self.assertFalse(can_adjust(self.schedule, datetime(2026, 11, 7, 12)))

    def test_empty_and_invalid(self):
        self.assertTrue(can_adjust(None, self.monday))
        empty = SimpleNamespace(starts_at=None, ends_at=None, weekdays=[])
        self.assertEqual(schedule_state(empty, self.monday), 'unrestricted')
        invalid = SimpleNamespace(starts_at=time(8), ends_at=None, weekdays=[0])
        self.assertFalse(can_adjust(invalid, self.monday))
        for days in ([True], [0, 0], []):
            with self.assertRaises(ValidationError):
                validate_schedule(time(8), time(18), days)

    def test_aware_clock_is_evaluated_in_the_company_timezone(self):
        morning_schedule = SimpleNamespace(
            starts_at=time(8), ends_at=time(9), weekdays=[0],
        )
        instant = datetime(2026, 11, 30, 13, tzinfo=ZoneInfo('UTC'))
        self.assertEqual(
            schedule_state(morning_schedule, instant, 'America/New_York'),
            'inside',
        )
        self.assertEqual(
            schedule_state(morning_schedule, instant, 'America/Los_Angeles'),
            'outside',
        )


class CentralScheduleServiceTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Central')
        self.company = Company.objects.create(
            central=self.central, name='Equipe', active=True,
            manual_roulette_enabled=True,
        )
        self.actor = User.objects.create_user(
            username='agenda@example.test', central=self.central,
        )
        self.roulette = ManualRouletteDistribution.objects.create(
            company=self.company, is_active=True,
            activated_at=datetime(2026, 11, 2, 8, tzinfo=ZoneInfo('America/New_York')),
        )

    @patch('distributions.schedule.timezone.now', return_value=datetime(
        2026, 11, 2, 12, tzinfo=ZoneInfo('America/New_York'),
    ))
    def test_change_to_outside_stops_roulette_and_audits(self, clock):
        schedule = update_central_schedule(
            central_id=self.central.pk, actor=self.actor,
            starts_at=time(8), ends_at=time(11), weekdays=[0],
            expected_version=0,
        )
        self.roulette.refresh_from_db()
        self.assertFalse(self.roulette.is_active)
        self.assertEqual(self.roulette.control_generation, 1)
        event = self.roulette.control_events.get()
        self.assertEqual(event.action, RouletteControlEvent.Action.SCHEDULE)
        self.assertTrue(event.visible_in_roulette_summary)
        self.assertEqual(schedule.version, 1)
