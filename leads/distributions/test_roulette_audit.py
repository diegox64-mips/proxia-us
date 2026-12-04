from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import xlwt
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.timezone import now

from clients.models import Central, Company, User
from distributions.audit_export import audit_export_rows, build_roulette_audit_xls
from distributions.models import ManualRouletteDistribution, RouletteControlEvent
from distributions.roulette_audit import (
    actor_label,
    describe_event,
    describe_event_for_summary,
    source_label,
)


@override_settings(DEBUG=True, ALLOWED_HOSTS=['localhost', 'testserver'])
class RouletteAuditTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client.defaults['HTTP_HOST'] = 'localhost'
        self.central = Central.objects.create(name='Central teste')
        self.company = Company.objects.create(
            central=self.central, name='Equipe teste', active=True,
            manual_roulette_enabled=True,
        )
        manager_group = Group.objects.create(name='clientes')
        operator_group = Group.objects.create(name='operadores')
        self.manager = User.objects.create_user(
            username='gestor@example.com', password='senha-teste',
            first_name='Maria', last_name='Gestora', central=self.central,
            company=self.company, is_staff=True, is_superuser=True,
        )
        self.manager.groups.add(manager_group)
        self.operators = []
        for name in ('Ana', 'Bruno', 'Carla'):
            operator = User.objects.create_user(
                username=name.lower() + '@example.com', password='senha-teste',
                first_name=name, central=self.central, company=self.company,
            )
            operator.groups.add(operator_group)
            self.operators.append(operator)
        self.client.force_login(self.manager)
        self.url = reverse('distribution_operators')

    def tearDown(self):
        cache.clear()

    def save_priorities(self, operators, version):
        return self.client.post(self.url, {
            'mode': 'roleta', 'action': 'save_priorities',
            'roulette_version': str(version),
            'priority_positions': [str(index) for index in range(1, len(operators) + 1)],
            'priority_users': [str(operator.pk) if operator else '' for operator in operators],
        })

    def post_action(self, action, version):
        return self.client.post(self.url, {
            'mode': 'roleta', 'action': action, 'roulette_version': str(version),
        })

    def test_records_saved_priorities_start_and_stop_with_actor(self):
        self.save_priorities([self.operators[0], None], 0)
        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        saved = roulette.control_events.get(action='priorities')
        self.assertEqual(saved.actor_id, self.manager.pk)
        self.assertEqual(saved.actor_name, 'Maria Gestora')
        self.assertEqual(saved.actor_username, 'gestor@example.com')
        self.assertEqual(saved.source, 'crm')
        self.assertEqual(saved.company_name, 'Equipe teste')
        self.assertEqual(saved.central_name, 'Central teste')
        self.assertEqual(saved.before_state['priorities'], [])
        self.assertEqual(saved.after_state['priorities'][0]['name'], 'Ana')
        self.assertIsNone(saved.after_state['priorities'][1]['operator_id'])
        self.assertEqual(saved.version, 1)
        self.assertIsNotNone(saved.created_at)

        self.post_action('start_roulette', 1)
        self.post_action('stop_roulette', 2)
        started = roulette.control_events.get(action='start')
        stopped = roulette.control_events.get(action='stop')
        self.assertEqual((started.before_state, started.after_state), (
            {'is_active': False}, {'is_active': True},
        ))
        self.assertEqual((stopped.before_state, stopped.after_state), (
            {'is_active': True}, {'is_active': False},
        ))
        self.assertEqual((started.version, stopped.version), (2, 3))
        self.assertEqual(started.actor_id, self.manager.pk)
        self.assertEqual(stopped.actor_id, self.manager.pk)

    def test_added_removed_and_reordered_operators_are_explained(self):
        ana, bruno, carla = self.operators
        self.save_priorities([ana, ana, bruno, None], 0)
        self.save_priorities([bruno, carla], 1)
        event = RouletteControlEvent.objects.filter(action='priorities').first()
        lines = describe_event(event)
        self.assertIn('Incluído: Carla (ID {}) (1 posição(ões)).'.format(carla.pk), lines)
        self.assertIn('Removido: Ana (ID {}) (2 posição(ões)).'.format(ana.pk), lines)
        self.assertFalse(any('Incluído: Bruno' in line or 'Removido: Bruno' in line for line in lines))
        self.assertIn('P1: Ana (ID {}) → Bruno (ID {}).'.format(ana.pk, bruno.pk), lines)
        self.assertIn('P4: slot vazio → posição inexistente.', lines)

    def test_crm_summary_uses_plain_language_for_priority_changes(self):
        ana = self.operators[0]
        event = SimpleNamespace(
            action=RouletteControlEvent.Action.PRIORITIES,
            before_state={'priorities': []},
            after_state={'priorities': [{
                'position': 1, 'operator_id': ana.pk,
                'name': 'meninobom', 'username': ana.username,
            }]},
        )
        self.assertEqual(
            describe_event_for_summary(event),
            ['Inclusão: meninobom (ID {}) (Posição 1).'.format(ana.pk)],
        )

    def test_crm_summary_uses_friendly_schedule_and_state_labels(self):
        schedule_event = SimpleNamespace(
            action=RouletteControlEvent.Action.SCHEDULE,
            after_state={'schedule': {
                'starts_at': '08:00:00', 'ends_at': '18:00:00',
                'weekdays': [0, 1, 2, 3, 4],
            }},
        )
        self.assertEqual(
            describe_event_for_summary(schedule_event),
            ['Agenda configurada: 08:00–18:00 em 05 dias da semana.'],
        )
        self.assertEqual(
            describe_event_for_summary(SimpleNamespace(
                action=RouletteControlEvent.Action.START,
            )),
            ['Roleta Iniciada'],
        )
        self.assertEqual(
            describe_event_for_summary(SimpleNamespace(
                action=RouletteControlEvent.Action.STOP,
            )),
            ['Roleta Parada'],
        )

    def test_roulette_page_shows_plain_language_history(self):
        self.save_priorities([self.operators[0]], 0)
        response = self.client.get(self.url, {'mode': 'roleta'})
        self.assertContains(
            response,
            'Inclusão: Ana (ID {}) (Posição 1).'.format(self.operators[0].pk),
        )
        self.assertNotContains(response, 'posição inexistente')
        self.assertNotContains(response, 'Próxima posição:')

    def test_roulette_page_shows_only_today_events(self):
        self.save_priorities([self.operators[0]], 0)
        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        yesterday = RouletteControlEvent.objects.create(
            roulette=roulette,
            action=RouletteControlEvent.Action.START,
            actor_name='Ajuste de ontem',
            visible_in_roulette_summary=True,
        )
        yesterday_time = now().replace(
            hour=0, minute=0, second=0, microsecond=0,
        ) - timedelta(seconds=1)
        RouletteControlEvent.objects.filter(pk=yesterday.pk).update(
            created_at=yesterday_time,
        )

        response = self.client.get(self.url, {'mode': 'roleta'})
        self.assertContains(response, 'Inclusão: Ana')
        self.assertNotContains(response, 'Ajuste de ontem')

    def test_priorities_can_be_cleared_but_empty_roulette_cannot_start(self):
        self.save_priorities([self.operators[0]], 0)
        self.save_priorities([], 1)

        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        self.assertFalse(roulette.priorities.exists())
        clear_event = roulette.control_events.get(
            action=RouletteControlEvent.Action.PRIORITIES,
            version=2,
        )
        self.assertEqual(
            describe_event_for_summary(clear_event),
            ['Remoção: Ana (ID {}) da posição 1.'.format(self.operators[0].pk)],
        )

        self.post_action('start_roulette', 2)
        roulette.refresh_from_db()
        self.assertFalse(roulette.is_active)
        self.assertFalse(
            roulette.control_events.filter(
                action=RouletteControlEvent.Action.START,
            ).exists(),
        )

    def test_stale_invalid_and_repeated_actions_do_not_create_events(self):
        self.save_priorities([self.operators[0]], 0)
        self.post_action('start_roulette', 0)
        self.save_priorities([self.operators[1]], 0)
        self.assertEqual(RouletteControlEvent.objects.count(), 1)
        self.post_action('stop_roulette', 1)
        self.assertEqual(RouletteControlEvent.objects.count(), 1)
        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        self.assertEqual(roulette.version, 1)
        self.assertFalse(roulette.is_active)

    def test_stale_first_save_does_not_create_an_unaudited_roulette(self):
        self.save_priorities([self.operators[0]], 1)
        self.assertFalse(ManualRouletteDistribution.objects.filter(company=self.company).exists())
        self.assertFalse(RouletteControlEvent.objects.exists())

    def test_central_user_is_recorded_for_the_selected_company(self):
        central_user = User.objects.create_user(
            username='central@example.com', password='senha-teste',
            first_name='Gestora central', central=self.central,
        )
        central_user.groups.add(Group.objects.create(name='centrais'))
        self.client.force_login(central_user)
        self.client.post(self.url, {
            'mode': 'roleta', 'action': 'save_priorities',
            'company': self.company.pk, 'roulette_version': '0',
            'priority_positions': ['1'], 'priority_users': [str(self.operators[0].pk)],
        })
        event = RouletteControlEvent.objects.get()
        self.assertEqual(event.actor_id, central_user.pk)
        self.assertEqual(event.roulette.company_id, self.company.pk)
        self.assertEqual(event.actor_name, 'Gestora central')

    def test_audit_failure_rolls_back_priority_and_start_changes(self):
        self.save_priorities([self.operators[0]], 0)
        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        with patch('pages.views.record_roulette_event', side_effect=RuntimeError('audit failure')):
            with self.assertRaises(RuntimeError):
                self.save_priorities([self.operators[1]], 1)
            with self.assertRaises(RuntimeError):
                self.post_action('start_roulette', 1)
        roulette.refresh_from_db()
        self.assertEqual(roulette.version, 1)
        self.assertFalse(roulette.is_active)
        self.assertEqual(roulette.priorities.get().operator_id, self.operators[0].pk)
        self.assertEqual(RouletteControlEvent.objects.count(), 1)

    def test_snapshots_survive_actor_and_operator_deletion(self):
        self.save_priorities([self.operators[0]], 0)
        event = RouletteControlEvent.objects.get(action='priorities')
        self.manager.delete()
        self.operators[0].delete()
        event.refresh_from_db()
        self.assertIsNone(event.actor_id)
        self.assertEqual(actor_label(event), 'Maria Gestora (gestor@example.com)')
        self.assertEqual(event.after_state['priorities'][0]['name'], 'Ana')
        with self.assertRaises(ProtectedError):
            event.roulette.delete()

    def test_migration_event_is_identified_as_system_without_inventing_actor(self):
        roulette = ManualRouletteDistribution.objects.create(company=self.company)
        event = RouletteControlEvent.objects.create(roulette=roulette, action='migration_stop')
        self.assertEqual(actor_label(event), 'Sistema (migração)')
        self.assertEqual(source_label(event), 'Migração')
        self.assertIsNone(event.before_state)
        self.assertIsNone(event.after_state)

    def test_admin_list_and_export_apply_filters_and_escape_names(self):
        self.operators[0].first_name = '<script>alert(1)</script>'
        self.operators[0].save(update_fields=['first_name'])
        self.save_priorities([self.operators[0]], 0)
        self.post_action('start_roulette', 1)
        changelist_url = reverse('admin:distributions_roulettecontrolevent_changelist')
        export_url = reverse('admin:distributions_roulettecontrolevent_export')
        response = self.client.get(changelist_url, {'action__exact': 'priorities'})
        self.assertContains(response, 'Exportar para Excel')
        self.assertContains(response, 'action__exact=priorities')
        self.assertContains(response, 'Maria Gestora')
        self.assertContains(response, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(response, '<script>alert(1)</script>')
        self.assertNotContains(response, 'Estado: parada para ativa.')

        captured = []

        def export(queryset):
            captured.extend(queryset.values_list('action', flat=True))
            return HttpResponse('export')

        with patch('distributions.admin.build_roulette_audit_xls', side_effect=export):
            response = self.client.get(export_url, {'action__exact': 'priorities', 'q': 'gestor@example.com'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured, ['priorities'])

    def test_admin_and_export_are_read_only_and_require_view_permission(self):
        self.save_priorities([self.operators[0]], 0)
        event = RouletteControlEvent.objects.get()
        change_url = reverse('admin:distributions_roulettecontrolevent_change', args=[event.pk])
        export_url = reverse('admin:distributions_roulettecontrolevent_export')
        self.assertEqual(self.client.get(change_url).status_code, 200)
        self.assertEqual(self.client.post(change_url, {'action': 'stop'}).status_code, 403)
        self.assertEqual(self.client.post(export_url).status_code, 405)

        staff = User.objects.create_user(
            username='staff@example.com', password='senha-teste',
            central=self.central, company=self.company, is_staff=True,
        )
        self.client.force_login(staff)
        self.assertEqual(self.client.get(export_url).status_code, 403)
        content_type = ContentType.objects.get_for_model(RouletteControlEvent)
        permission, _ = Permission.objects.get_or_create(
            content_type=content_type, codename='view_roulettecontrolevent',
            defaults={'name': 'Can view roulette control event'},
        )
        staff.user_permissions.add(permission)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(export_url).status_code, 200)

    def test_xls_has_real_excel_format_details_and_sheet_overflow(self):
        self.save_priorities([self.operators[0]], 0)
        self.post_action('start_roulette', 1)
        events = RouletteControlEvent.objects.select_related('roulette__company__central')
        rows = list(audit_export_rows(events))
        self.assertTrue(any('Incluído: Ana' in row[5] for row in rows))
        self.assertTrue(all(row[3] == 'Maria Gestora (gestor@example.com)' for row in rows))
        self.assertTrue(all(row[0].year >= 2026 for row in rows))
        workbooks = []
        real_workbook = xlwt.Workbook

        def new_workbook(*args, **kwargs):
            workbook = real_workbook(*args, **kwargs)
            workbooks.append(workbook)
            return workbook

        with patch('distributions.audit_export.XLS_MAX_ROWS', 3), patch(
            'distributions.audit_export.xlwt.Workbook', side_effect=new_workbook,
        ):
            response = build_roulette_audit_xls(events)
        self.assertEqual(response['Content-Type'], 'application/vnd.ms-excel')
        self.assertIn('historico-roleta.xls', response['Content-Disposition'])
        self.assertTrue(response.content.startswith(bytes.fromhex('D0CF11E0A1B11AE1')))
        self.assertEqual(workbooks[0].get_sheet(0).name, 'Roleta')
        self.assertEqual(workbooks[0].get_sheet(1).name, 'Roleta 2')
