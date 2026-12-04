from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from chats.models import Context, LeadSchedule
from clients.models import Central, Company, User
from salesmanagement.models import Empreendimento


@override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
})
class ReceptionistScheduleTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(
            name='Central Agenda Recepção',
            type='b2b',
            max_user=100,
        )
        self.company = Company.objects.create(
            central=self.central,
            name='Equipe Agenda Recepção',
            active=True,
            max_user=100,
        )
        self.operator = User.objects.create_user(
            username='corretor-agenda@example.test',
            password='senha-teste',
            first_name='Corretor Teste',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        self.operator.groups.add(Group.objects.get_or_create(name='operadores')[0])
        self.receiver = User.objects.create_user(
            username='recepcionista-agenda@example.test',
            password='senha-teste',
            first_name='Recepcionista Teste',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        self.receiver.groups.add(
            Group.objects.get_or_create(name='recepcionistas')[0],
        )
        self.client.force_login(self.receiver)

    def test_receptionist_only_sees_new_lead_button_on_schedule(self):
        response = self.client.get('/schedules/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'CADASTRAR NOVO LEAD')
        self.assertContains(response, 'FILTRAGEM DE AGENDAMENTOS')
        self.assertContains(response, 'schedule-toolbar__actions--receptionist')
        self.assertNotContains(response, '>EXPORTAR<')

    def test_manager_does_not_see_receptionist_schedule_button(self):
        manager = User.objects.create_user(
            username='gestor-agenda@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        manager.groups.add(Group.objects.get_or_create(name='clientes')[0])
        self.client.force_login(manager)

        response = self.client.get('/schedules/')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'CADASTRAR NOVO LEAD')
        self.assertContains(response, 'EXPORTAR')

    @patch('pages.views.webhook_dispatch')
    def test_receptionist_can_leave_operator_blank_for_manager_portfolio(
        self,
        dispatch,
    ):
        response = self.client.post('/settings/import/', {
            'name': 'Lead carteira gestor',
            'campaign': 'Indicação',
            'provider': 'off',
            'responsible': '',
        })

        lead = Context.objects.get(name='Lead carteira gestor')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(lead.company_id, self.company.pk)
        self.assertIsNone(lead.responsible)
        dispatch.assert_called_once_with(lead)

    def test_receptionist_manual_lead_form_has_centered_card_and_no_top_link(self):
        response = self.client.get('/settings/import/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'CADASTRO MANUAL DE LEAD')
        self.assertContains(response, 'receptionist-lead-card')
        self.assertContains(response, 'Carteira do gestor (opcional)')
        self.assertContains(response, 'pages/css/receptionist-lead.css')
        self.assertNotContains(
            response,
            'href="/settings/import/">Cadastrar Novo Lead</a>',
        )

    @patch('pages.views.webhook_dispatch')
    def test_receptionist_creates_manual_lead_for_selected_company_operator(
        self,
        dispatch,
    ):
        response = self.client.post('/settings/import/', {
            'name': 'Lead com corretor',
            'campaign': 'Indicação',
            'provider': 'off',
            'responsible': str(self.operator.pk),
        })

        lead = Context.objects.get(name='Lead com corretor')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(lead.company_id, self.company.pk)
        self.assertEqual(lead.responsible_id, self.operator.pk)
        self.assertEqual(lead.strategic_origin, 'manual')
        dispatch.assert_called_once_with(lead)

    def test_receptionist_cannot_assign_inactive_or_external_operator(self):
        other_company = Company.objects.create(
            central=self.central,
            name='Outra equipe',
            active=True,
        )
        outside = User.objects.create_user(
            username='corretor-externo@example.test',
            password='senha-teste',
            central=self.central,
            company=other_company,
            is_active=True,
        )
        outside.groups.add(Group.objects.get(name='operadores'))

        response = self.client.post('/settings/import/', {
            'name': 'Lead fora do escopo',
            'campaign': 'Indicação',
            'provider': 'off',
            'responsible': str(outside.pk),
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Context.objects.filter(name='Lead fora do escopo').exists())

    def test_receptionist_cannot_upload_a_lead_import(self):
        response = self.client.post(
            '/settings/import/',
            {
                'type': 'basecsv',
                'myfile': SimpleUploadedFile('leads.csv', b'name;phone\nTest;1'),
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_receptionist_can_open_company_schedule_ticket_and_lead_details(self):
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.operator,
            provider='test',
            status='3',
            name='Lead do ticket',
        )
        schedule = LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=lead,
            publish_at=timezone.now(),
            outcome='pending',
        )

        response = self.client.get(f'/schedules/{schedule.pk}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Lead do ticket')
        self.assertContains(response, f'/chat/{lead.pk}/')
        self.assertContains(response, 'Reagendar / Retorno de Visita')

    def test_receptionist_can_open_lead_chat_within_own_company(self):
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.operator,
            provider='test',
            status='3',
            name='Lead detalhe recepção',
        )

        response = self.client.get(f'/chat/{lead.pk}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Lead detalhe recepção')

    def test_receptionist_cannot_open_lead_chat_from_other_company(self):
        other_company = Company.objects.create(
            central=self.central,
            name='Outra equipe chat',
            active=True,
        )
        outside = Context.objects.create(
            central=self.central,
            company=other_company,
            provider='test',
            status='3',
            name='Lead fora da empresa',
        )

        response = self.client.get(f'/chat/{outside.pk}/', follow=False)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/schedules/')

    def test_schedule_ticket_shows_enterprise_and_orange_footer_buttons(self):
        enterprise = Empreendimento.objects.create(
            central=self.central,
            name='Residencial Horizonte',
            social_reason='Horizonte Empreendimentos Ltda.',
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.operator,
            provider='test',
            status='3',
            name='Lead do empreendimento',
            enterprise=enterprise.name,
        )
        schedule = LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=lead,
            publish_at=timezone.now() + timedelta(days=1),
            outcome='pending',
        )
        manager = User.objects.create_user(
            username='gestor-ticket-agenda@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        manager.groups.add(Group.objects.get_or_create(name='clientes')[0])
        self.client.force_login(manager)

        response = self.client.get(f'/schedules/{schedule.pk}/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<dt>Empreendimento</dt>')
        self.assertContains(response, '<dd>Residencial Horizonte</dd>')
        self.assertContains(response, 'visit-button visit-button--footer')
        self.assertContains(response, 'visit-ticket__delete')

    def test_receptionist_reschedule_returns_new_id_and_keeps_old_ticket_read_only(self):
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.operator,
            provider='test',
            status='3',
            name='Lead que retornará',
        )
        original_date = timezone.now() + timedelta(days=2)
        original = LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=lead,
            publish_at=original_date,
            outcome='pending',
        )

        response = self.client.post(f'/schedules/{original.pk}/', {
            'action': 'reschedule',
            'date': (original_date + timedelta(days=2)).strftime(
                '%d/%m/%Y %H:%M',
            ),
            'booking_operation_id': str(uuid4()),
            'booking_revision': '0',
        })

        self.assertEqual(response.status_code, 302)
        next_schedule = LeadSchedule.objects.active().get(lead=lead)
        original.refresh_from_db()
        self.assertNotEqual(next_schedule.pk, original.pk)
        self.assertIsNotNone(original.archived_at)
        self.assertEqual(
            original.ticket_snapshot['lead_name'],
            'Lead que retornará',
        )

        history_response = self.client.post(f'/schedules/{original.pk}/', {
            'action': 'outcome',
            'finished': 'sim',
            'booking_operation_id': str(uuid4()),
            'booking_revision': '1',
        })
        self.assertEqual(history_response.status_code, 409)
    @patch('pages.views.webhook_dispatch')
    def test_receptionist_creates_lead_with_future_schedule_as_pending(
        self,
        dispatch,
    ):
        visit_at = timezone.now() + timedelta(days=1)

        response = self.client.post('/settings/import/', {
            'name': 'Lead agendado futuro',
            'campaign': 'Indicação',
            'provider': 'off',
            'responsible': str(self.operator.pk),
            'schedule_date': visit_at.strftime('%d/%m/%Y %H:%M'),
        })

        lead = Context.objects.get(name='Lead agendado futuro')
        schedule = LeadSchedule.objects.active().get(lead=lead)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/schedules/')
        self.assertEqual(schedule.outcome, 'pending')
        self.assertEqual(schedule.publish_at, visit_at.replace(second=0, microsecond=0))

    @patch('pages.views.webhook_dispatch')
    def test_receptionist_creates_lead_with_past_schedule_marked_completed(
        self,
        dispatch,
    ):
        visit_at = timezone.now() - timedelta(hours=2)

        response = self.client.post('/settings/import/', {
            'name': 'Lead visita confirmada',
            'campaign': 'Indicação',
            'provider': 'off',
            'responsible': str(self.operator.pk),
            'schedule_date': visit_at.strftime('%d/%m/%Y %H:%M'),
            'visit_outcome': 'sim',
        })

        lead = Context.objects.get(name='Lead visita confirmada')
        schedule = LeadSchedule.objects.active().get(lead=lead)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(schedule.outcome, 'completed')
        self.assertTrue(schedule.finished)

    def test_receptionist_cannot_mark_outcome_for_future_schedule(self):
        visit_at = timezone.now() + timedelta(days=1)

        response = self.client.post('/settings/import/', {
            'name': 'Lead futuro indevido',
            'campaign': 'Indicação',
            'provider': 'off',
            'responsible': str(self.operator.pk),
            'schedule_date': visit_at.strftime('%d/%m/%Y %H:%M'),
            'visit_outcome': 'sim',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'Só é possível confirmar se a visita ocorreu',
        )
        self.assertFalse(
            Context.objects.filter(name='Lead futuro indevido').exists(),
        )

    @patch('pages.views.webhook_dispatch')
    def test_receptionist_lead_form_shows_enterprise_and_schedule_fields(
        self,
        dispatch,
    ):
        Empreendimento.objects.create(
            central=self.central,
            name='Residencial Teste',
            social_reason='Residencial Teste LTDA',
        )

        response = self.client.get('/settings/import/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="enterprise"')
        self.assertContains(response, 'name="schedule_date"')
        self.assertContains(response, 'name="visit_outcome"')
        self.assertContains(response, 'Residencial Teste')

    def test_receptionist_sees_today_agenda_panel_with_lead_details(self):
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.operator,
            provider='test',
            status='3',
            name='Lead de hoje',
            phone='11999990000',
        )
        schedule = LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=lead,
            publish_at=timezone.now(),
            outcome='pending',
        )

        response = self.client.get('/schedules/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Agendamentos de hoje')
        self.assertContains(response, 'Lead de hoje')
        self.assertContains(response, f'/chat/{lead.pk}/')
        self.assertContains(response, f'/schedules/{schedule.pk}/')
