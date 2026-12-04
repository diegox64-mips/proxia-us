import json
from datetime import datetime, timedelta

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.utils import timezone

from chats.models import Context, ImportantDate, LeadSchedule, ScheduleOutcome
from clients.models import Central, Company, User


@override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
})
class ScheduleCalendarFeedAndKpiTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(
            name='Central Agenda Visual',
            type='b2b',
        )
        self.company = Company.objects.create(
            central=self.central,
            name='Equipe Agenda Visual',
            active=True,
        )
        self.operator_a = User.objects.create_user(
            username='op-a@example.test',
            password='senha-teste',
            first_name='Alice',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        self.operator_a.groups.add(Group.objects.get_or_create(name='operadores')[0])
        self.operator_b = User.objects.create_user(
            username='op-b@example.test',
            password='senha-teste',
            first_name='Bruno',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        self.operator_b.groups.add(Group.objects.get_or_create(name='operadores')[0])
        self.manager = User.objects.create_user(
            username='gestor-agenda-visual@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        self.manager.groups.add(Group.objects.get_or_create(name='clientes')[0])
        self.lead_a = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.operator_a,
            provider='test',
            status='3',
            name='Maria Souza Lima',
        )
        self.lead_b = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.operator_b,
            provider='test',
            status='3',
            name='Carlos Eduardo',
        )
        self.client.force_login(self.manager)

    def feed(self, start, end, **extra):
        params = {'getPosts': 'true', 'start': start, 'end': end}
        params.update(extra)
        response = self.client.get('/schedules/', params)
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content.decode())

    def test_calendar_returns_first_name_no_history_prefix_and_flags(self):
        active_date = timezone.now() + timedelta(days=2)
        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=active_date,
            outcome=ScheduleOutcome.COMPLETED,
            finished=True,
        )
        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=active_date - timedelta(days=10),
            outcome=ScheduleOutcome.NO_SHOW,
            archived_at=timezone.now(),
            ticket_snapshot={
                'lead_name': 'Maria Souza Lima',
                'publish_at': (active_date - timedelta(days=10)).isoformat(),
            },
        )
        ImportantDate.objects.create(
            central=self.central,
            company=self.company,
            name='Plantão Especial',
            publish_at=active_date,
        )

        start = (active_date - timedelta(days=30)).strftime('%Y-%m-%d')
        end = (active_date + timedelta(days=30)).strftime('%Y-%m-%d')
        events = self.feed(start, end)

        schedule_events = [e for e in events if e['isSchedule']]
        important_events = [e for e in events if not e['isSchedule']]

        self.assertEqual(len(schedule_events), 2)
        self.assertEqual(len(important_events), 1)
        self.assertEqual([e['title'] for e in schedule_events], ['Maria', 'Maria'])
        self.assertFalse(any('Histórico' in e['title'] for e in schedule_events))
        self.assertTrue(all(e['fullTitle'] == 'Maria Souza Lima' for e in schedule_events))
        self.assertEqual(sum(1 for e in schedule_events if e['isEffective']), 1)
        self.assertFalse(important_events[0]['isEffective'])

    def test_calendar_only_returns_visible_range(self):
        old_schedule = LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=timezone.now() - timedelta(days=400),
            outcome=ScheduleOutcome.PENDING,
        )
        recent = LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=timezone.now() + timedelta(days=3),
            outcome=ScheduleOutcome.PENDING,
        )

        range_start = timezone.now().strftime('%Y-%m-%d')
        range_end = (timezone.now() + timedelta(days=30)).strftime('%Y-%m-%d')
        urls = {e['url'] for e in self.feed(range_start, range_end)}

        self.assertIn(f'/schedules/{recent.pk}/', urls)
        self.assertNotIn(f'/schedules/{old_schedule.pk}/', urls)

    def test_schedule_page_renders_modern_theme_and_monthly_kpis_for_filtered_month(self):
        oct_10 = datetime(2026, 10, 10, 10, 0)
        oct_15 = datetime(2026, 10, 15, 14, 0)
        oct_20 = datetime(2026, 10, 20, 16, 0)
        nov_05 = datetime(2026, 11, 5, 9, 0)

        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=oct_10,
            outcome=ScheduleOutcome.COMPLETED,
            finished=True,
        )
        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=oct_15,
            outcome=ScheduleOutcome.PENDING,
        )
        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_b,
            publish_at=oct_20,
            outcome=ScheduleOutcome.NO_SHOW,
        )
        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=nov_05,
            outcome=ScheduleOutcome.COMPLETED,
            finished=True,
        )
        ImportantDate.objects.create(
            central=self.central,
            company=self.company,
            name='Feriado Outubro',
            publish_at=oct_15,
        )

        response = self.client.get('/schedules/', {
            'from': '01/10/2026',
            'to': '31/10/2026',
        })
        self.assertEqual(response.status_code, 200)
        summary = response.context['month_summary']
        self.assertEqual(summary['month_key'], '2026-10')
        self.assertEqual(summary['month_label'], 'Outubro de 2026')
        self.assertEqual(summary['total'], 3)
        self.assertEqual(summary['effective'], 1)
        self.assertEqual(summary['rate'], 33)

        self.assertContains(response, 'schedule-overview')
        self.assertContains(response, 'schedule-kpis')
        self.assertContains(response, 'schedule-calendar__loader')
        self.assertContains(response, 'schedule-day-count')
        self.assertContains(response, 'Outubro de 2026', count=2)
        self.assertContains(response, 'id="schedule-kpi-effective-month"')

        filtered_response = self.client.get('/schedules/', {
            'from': '01/10/2026',
            'to': '31/10/2026',
            'q': str(self.operator_a.pk),
        })
        self.assertEqual(filtered_response.status_code, 200)
        filtered_summary = filtered_response.context['month_summary']
        self.assertEqual(filtered_summary['total'], 2)
        self.assertEqual(filtered_summary['effective'], 1)
        self.assertEqual(filtered_summary['rate'], 50)

    def test_month_summary_json_endpoint_respects_month_and_operator_filter(self):
        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_a,
            publish_at=datetime(2026, 9, 12, 10, 0),
            outcome=ScheduleOutcome.COMPLETED,
            finished=True,
        )
        LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=self.lead_b,
            publish_at=datetime(2026, 9, 18, 11, 0),
            outcome=ScheduleOutcome.PENDING,
        )

        resp = self.client.get('/schedules/', {
            'getMonthSummary': 'true',
            'month': '2026-09',
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['total'], 2)
        self.assertEqual(data['effective'], 1)
        self.assertEqual(data['rate'], 50)
        self.assertEqual(data['month_label'], 'Setembro de 2026')

        resp_op = self.client.get('/schedules/', {
            'getMonthSummary': 'true',
            'month': '2026-09',
            'q': str(self.operator_b.pk),
        })
        self.assertEqual(resp_op.status_code, 200)
        data_op = resp_op.json()
        self.assertEqual(data_op['total'], 1)
        self.assertEqual(data_op['effective'], 0)
        self.assertEqual(data_op['rate'], 0)

        bad_resp = self.client.get('/schedules/', {
            'getMonthSummary': 'true',
            'month': 'invalido',
        })
        self.assertEqual(bad_resp.status_code, 400)
