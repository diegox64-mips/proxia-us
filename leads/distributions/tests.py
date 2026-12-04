from datetime import timedelta

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from chats.models import Context
from clients.models import Central, Company, User
from distributions.helper import distribution_orchestrator
from distributions.models import (
    CampaignFacebookDistribution,
    LeadTransferLog,
    ManualRouletteDistribution,
    ManualRoulettePriority,
)


class ManualRouletteTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.central = Central.objects.create(name='Central teste')
        self.company = Company.objects.create(
            central=self.central,
            name='Company teste',
            active=True,
            manual_roulette_enabled=True,
        )
        self.client_group = Group.objects.create(name='clientes')
        self.operator_group = Group.objects.create(name='operadores')
        self.manager = User.objects.create_user(
            username='gestor@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        self.manager.groups.add(self.client_group)
        self.operator = User.objects.create_user(
            username='corretor@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        self.operator.groups.add(self.operator_group)
        self.url = reverse('distribution_operators')
        self.client.force_login(self.manager)

    def tearDown(self):
        cache.clear()

    def _create_roulette(self, **kwargs):
        priorities = {
            position: kwargs.pop('priority_{}'.format(position), None)
            for position in range(1, 5)
        }
        roulette = ManualRouletteDistribution.objects.create(**kwargs)
        ManualRoulettePriority.objects.bulk_create([
            ManualRoulettePriority(
                roulette=roulette,
                position=position,
                operator=operator,
            )
            for position, operator in priorities.items()
        ])
        return roulette

    # View
    def test_ta_control_appears_only_in_roulette_mode(self):
        sequential = self.client.get(self.url, {'mode': 'sequencial'})
        self.assertNotContains(sequential, 'data-ta-enabled')
        self.assertNotContains(sequential, 'Tempo de atendimento (TA)')

        roulette = self.client.get(self.url, {'mode': 'roleta'})
        self.assertContains(roulette, 'Tempo de atendimento (TA)', count=1)
        self.assertContains(roulette, 'Ativar Redistribuição por Tempo de Atendimento')
        self.assertContains(roulette, 'aria-label="Minutos por entrega (mínimo 5)"')
        self.assertContains(roulette, 'Roleta Manual de Leads', count=2)
        self.assertNotContains(roulette, 'Roleta Manual Meta Ads')

    def test_roulette_ta_explanation_starts_closed(self):
        response = self.client.get(self.url, {'mode': 'roleta'})
        self.assertContains(response, '<details class="ta-control__help">')
        self.assertContains(response, '<summary>Entenda como funciona</summary>')
        self.assertContains(response, 'o próximo corretor recebe esse lead')
        self.assertContains(response, 'O lead volta para a base do gestor para distribuição manual.')
        self.assertContains(response, 'class="ta-control__outcome"', count=1)
        self.assertContains(response, 'class="ta-control__question"', count=1)
        self.assertNotContains(response, '→ E o que ocorre')
        self.assertNotContains(response, '– O lead volta')
        self.assertNotContains(response, 'Até 3 entregas por ciclo.')

    def test_roulette_ta_status_icon_reflects_saved_configuration(self):
        inactive = self.client.get(self.url, {'mode': 'roleta'})
        self.assertContains(inactive, 'class="ta-control__status is-inactive"')
        self.assertContains(inactive, 'aria-label="TA desativado"')
        self.assertContains(inactive, 'data-ta-feedback aria-live="polite"></p>')
        self.company.redistribution = 5
        self.company.save(update_fields=['redistribution'])
        active = self.client.get(self.url, {'mode': 'roleta'})
        self.assertContains(active, 'class="ta-control__status is-active"')
        self.assertContains(active, 'aria-label="TA ativado"')
        self.assertContains(active, 'data-ta-feedback aria-live="polite"></p>')

    def test_ta_control_is_inside_settings_box(self):
        response = self.client.get(reverse('settings_permissions'))
        self.assertContains(response, 'Redistribuição por Tempo')
        self.assertNotContains(response, 'Ativar Redistribuição por Tempo de Atendimento')
        self.assertContains(response, 'aria-label="Minutos por entrega (mínimo 5)"')
        self.assertNotContains(response, 'Tempo de atendimento (TA)')
        self.assertNotContains(response, 'TA desativado')
        self.assertNotContains(response, 'Entenda como funciona')
        self.assertRegex(
            response.content.decode(),
            r'<div class="status_box">\s*<h4>Configurações</h4>\s*'
            r'<section class="ta-control ta-control--compact"',
        )

    def test_ta_settings_does_not_show_active_status(self):
        self.company.redistribution = 5
        self.company.save(update_fields=['redistribution'])
        response = self.client.get(reverse('settings_permissions'))
        self.assertContains(response, 'Redistribuição por Tempo')
        self.assertNotContains(response, 'TA ativado')
        self.assertNotContains(response, 'TA desativado')

    def test_central_sees_ta_control_after_selecting_roulette_company(self):
        central_user = User.objects.create_user(
            username='central@teste.com', password='senha-teste', central=self.central,
        )
        central_user.groups.add(Group.objects.create(name='centrais'))
        self.client.force_login(central_user)

        unselected = self.client.get(self.url, {'mode': 'roleta'})
        self.assertNotContains(unselected, 'data-ta-enabled')
        selected = self.client.get(self.url, {
            'mode': 'roleta', 'company': self.company.pk,
        })
        self.assertContains(selected, 'data-ta-enabled', count=1)
        sequential = self.client.get(self.url, {
            'mode': 'sequencial', 'company': self.company.pk,
        })
        self.assertNotContains(sequential, 'data-ta-enabled')
        self.assertNotContains(sequential, 'Equipe para configurar o TA')

    def test_inactive_roulette_shows_start_button_and_inactive_badge(self):
        response = self.client.get(self.url, {'mode': 'roleta'})

        self.assertContains(response, 'value="start_roulette"')
        self.assertNotContains(response, 'value="stop_roulette"')
        self.assertContains(response, 'data-roulette-active="false"')
        self.assertContains(response, 'data-label-inactive="ROLETA PARADA"')
        self.assertNotContains(response, 'distribution-status is-active')

    def test_start_button_is_disabled_without_saved_roulette(self):
        response = self.client.get(self.url, {'mode': 'roleta'})

        self.assertContains(
            response,
            'class="distribution-roulette-button"',
        )
        self.assertContains(response, 'disabled')
        self.assertContains(response, 'Salve as prioridades para liberar a roleta.')

    def test_start_button_is_enabled_with_saved_roulette(self):
        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
        )

        response = self.client.get(self.url, {'mode': 'roleta'})

        self.assertNotContains(response, 'Salve as prioridades para liberar a roleta.')

    def test_save_priorities_does_not_activate_new_roulette(self):
        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1', '2', '3', '4'],
            'priority_users': [str(self.operator.pk), '', '', ''],
        })

        expected_url = self.url + '?mode=roleta&company={}'.format(self.company.pk)
        self.assertRedirects(response, expected_url)

        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        self.assertEqual(roulette.priorities.get(position=1).operator, self.operator)
        self.assertFalse(roulette.is_active)
        self.assertIsNone(roulette.activated_at)

    def test_save_priorities_persists_selected_operator_ids(self):
        second_operator = User.objects.create_user(
            username='corretor2@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        second_operator.groups.add(self.operator_group)

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1', '2', '3', '4'],
            'priority_users': [
                str(self.operator.pk), str(second_operator.pk), '', ''
            ],
        })

        expected_url = self.url + '?mode=roleta&company={}'.format(self.company.pk)
        self.assertRedirects(response, expected_url)

        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        self.assertEqual(roulette.priorities.get(position=1).operator, self.operator)
        self.assertEqual(roulette.priorities.get(position=2).operator, second_operator)
        self.assertFalse(roulette.is_active)
        self.assertIsNone(roulette.activated_at)

    def test_save_priorities_allows_repeated_operator_slots(self):
        second_operator = User.objects.create_user(
            username='corretor2@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        second_operator.groups.add(self.operator_group)

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1', '2', '3', '4'],
            'priority_users': [
                str(self.operator.pk), str(self.operator.pk),
                str(second_operator.pk), str(self.operator.pk),
            ],
        })

        self.assertRedirects(
            response,
            self.url + '?mode=roleta&company={}'.format(self.company.pk),
        )
        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        self.assertEqual(
            list(roulette.priorities.values_list('operator_id', flat=True)),
            [self.operator.pk, self.operator.pk, second_operator.pk, self.operator.pk],
        )

    def test_save_priorities_still_rejects_repeated_positions(self):
        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1', '1'],
            'priority_users': [str(self.operator.pk), str(self.operator.pk)],
        }, follow=True)

        self.assertContains(response, 'As posições não podem ser repetidas.')
        self.assertFalse(
            ManualRouletteDistribution.objects.filter(company=self.company).exists()
        )

    def test_save_priorities_still_rejects_inactive_operator(self):
        inactive_operator = User.objects.create_user(
            username='inativo@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_active=False,
        )
        inactive_operator.groups.add(self.operator_group)

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1'],
            'priority_users': [str(inactive_operator.pk)],
        }, follow=True)

        self.assertContains(
            response,
            'Selecione apenas corretores ativos da company escolhida.',
        )
        self.assertFalse(
            ManualRouletteDistribution.objects.filter(company=self.company).exists()
        )

    def test_save_priorities_resets_next_position_to_one(self):
        activated_at = timezone.now()
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=activated_at,
            next_position=3,
        )

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1', '2', '3'],
            'priority_users': [
                str(self.operator.pk), str(self.operator.pk), str(self.operator.pk),
            ],
        })

        self.assertRedirects(
            response,
            self.url + '?mode=roleta&company={}'.format(self.company.pk),
        )
        roulette.refresh_from_db()
        self.assertEqual(roulette.next_position, 1)
        self.assertTrue(roulette.is_active)
        self.assertEqual(roulette.activated_at, activated_at)

    def test_model_accepts_repeated_operator_slots(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            priority_2=self.operator,
        )

        roulette.full_clean()

    def test_save_priorities_supports_fifteen_operators(self):
        operators = [self.operator]
        for index in range(2, 16):
            operator = User.objects.create_user(
                username='corretor{}@teste.com'.format(index),
                password='senha-teste',
                central=self.central,
                company=self.company,
            )
            operator.groups.add(self.operator_group)
            operators.append(operator)

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': [str(index) for index in range(1, 16)],
            'priority_users': [str(operator.pk) for operator in operators],
        })

        self.assertRedirects(
            response,
            self.url + '?mode=roleta&company={}'.format(self.company.pk),
        )
        roulette = ManualRouletteDistribution.objects.get(company=self.company)
        self.assertEqual(roulette.priorities.count(), 15)
        self.assertEqual(
            list(roulette.priorities.values_list('operator_id', flat=True)),
            [operator.pk for operator in operators],
        )

    def test_roulette_actions_are_sent_as_hidden_inputs(self):
        response = self.client.get(self.url, {'mode': 'roleta'})

        self.assertContains(
            response,
            '<input type="hidden" name="action" value="save_priorities">',
        )
        self.assertContains(
            response,
            '<input type="hidden" name="action" value="start_roulette">',
        )
        self.assertNotContains(response, 'name="action" value="save_priorities" class=')

    def test_saved_priorities_are_preselected_on_next_render(self):
        self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1', '2', '3', '4'],
            'priority_users': [str(self.operator.pk), '', '', ''],
        })

        response = self.client.get(self.url, {'mode': 'roleta'})

        self.assertContains(
            response,
            '<option value="{}" selected>'.format(self.operator.pk),
        )

    def test_unrecognized_roulette_action_does_not_clear_priorities(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
        )

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'priority_1': '',
        })

        self.assertRedirects(
            response,
            self.url + '?mode=roleta&company={}'.format(self.company.pk),
        )
        roulette.refresh_from_db()
        self.assertEqual(roulette.priorities.get(position=1).operator, self.operator)

    def test_start_activates_saved_roulette_without_resubmitting_priorities(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=False,
            next_position=3,
        )

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'start_roulette',
            'roulette_version': '0',
        })

        expected_url = self.url + '?mode=roleta&company={}'.format(self.company.pk)
        self.assertRedirects(response, expected_url)

        roulette.refresh_from_db()
        self.assertTrue(roulette.is_active)
        self.assertIsNotNone(roulette.activated_at)
        self.assertEqual(roulette.priorities.get(position=1).operator, self.operator)
        self.assertEqual(roulette.next_position, 3)

    def test_start_without_saved_roulette_does_not_activate(self):
        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'start_roulette',
            'roulette_version': '0',
        }, follow=True)

        self.assertRedirects(
            response,
            self.url + '?mode=roleta&company={}'.format(self.company.pk),
        )
        self.assertFalse(
            ManualRouletteDistribution.objects.filter(company=self.company).exists()
        )
        self.assertContains(response, 'Salve as prioridades antes de iniciar a roleta.')

    def test_active_state_persists_on_next_request(self):
        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )

        response = self.client.get(self.url, {'mode': 'roleta'})

        self.assertContains(response, 'value="stop_roulette"')
        self.assertNotContains(response, 'value="start_roulette"')
        self.assertContains(response, 'data-roulette-active="true"')
        self.assertContains(response, 'distribution-status is-active')

    def test_stop_only_deactivates_and_preserves_configuration(self):
        activated_at = timezone.now()
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=activated_at,
            next_position=3,
        )

        response = self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'stop_roulette',
            'roulette_version': '0',
        })

        self.assertRedirects(
            response,
            self.url + '?mode=roleta&company={}'.format(self.company.pk),
        )
        roulette.refresh_from_db()
        self.assertFalse(roulette.is_active)
        self.assertEqual(roulette.priorities.get(position=1).operator, self.operator)
        self.assertEqual(roulette.activated_at, activated_at)
        self.assertEqual(roulette.next_position, 3)

    def test_save_priorities_preserves_active_state_and_activation_time(self):
        activated_at = timezone.now()
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=activated_at,
        )

        self.client.post(self.url, {
            'mode': 'roleta',
            'action': 'save_priorities',
            'roulette_version': '0',
            'priority_positions': ['1', '2', '3', '4'],
            'priority_users': [str(self.operator.pk), '', '', ''],
        })

        roulette.refresh_from_db()
        self.assertTrue(roulette.is_active)
        self.assertEqual(roulette.activated_at, activated_at)

    # Domain / orchestrator
    def test_new_meta_lead_uses_active_roulette(self):
        activated_at = timezone.now()
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=activated_at,
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )

        distribution_orchestrator(
            lead,
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        roulette.refresh_from_db()
        self.assertEqual(lead.responsible, self.operator)
        self.assertEqual(roulette.next_position, 2)

    def test_new_meta_lead_creates_one_operator_transfer_log(self):
        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )

        distribution_orchestrator(
            lead,
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        logs = LeadTransferLog.objects.filter(lead=lead)

        self.assertEqual(lead.responsible, self.operator)
        self.assertEqual(logs.count(), 1)

        log = logs.get()
        self.assertEqual(log.central, self.central)
        self.assertEqual(log.company, self.company)
        self.assertEqual(log.lead, lead)
        self.assertIsNone(log.from_user)
        self.assertEqual(log.to_user, self.operator)
        self.assertIsNone(log.performed_by)
        self.assertEqual(log.transfer_type, 'operator')

    def test_each_roulette_assignment_creates_only_one_log(self):
        second_operator = User.objects.create_user(
            username='corretor2@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        second_operator.groups.add(self.operator_group)

        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            priority_2=second_operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        first_lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )
        second_lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )

        distribution_orchestrator(
            first_lead,
            allow_manual_roulette=True,
        )
        distribution_orchestrator(
            second_lead,
            allow_manual_roulette=True,
        )

        first_lead.refresh_from_db()
        second_lead.refresh_from_db()

        self.assertEqual(first_lead.responsible, self.operator)
        self.assertEqual(second_lead.responsible, second_operator)
        self.assertEqual(
            LeadTransferLog.objects.filter(lead=first_lead).count(),
            1,
        )
        self.assertEqual(
            LeadTransferLog.objects.filter(lead=second_lead).count(),
            1,
        )
        self.assertEqual(LeadTransferLog.objects.count(), 2)

    def test_repeated_operator_slots_receive_multiple_leads_in_cycle(self):
        second_operator = User.objects.create_user(
            username='corretor2@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        second_operator.groups.add(self.operator_group)
        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            priority_2=self.operator,
            priority_3=second_operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        leads = [Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        ) for _ in range(3)]

        for lead in leads:
            distribution_orchestrator(lead, allow_manual_roulette=True)
            lead.refresh_from_db()

        self.assertEqual(
            [lead.responsible_id for lead in leads],
            [self.operator.pk, self.operator.pk, second_operator.pk],
        )
        self.assertEqual(LeadTransferLog.objects.count(), 3)
        self.assertEqual(
            LeadTransferLog.objects.filter(to_user=self.operator).count(),
            2,
        )

    def test_dynamic_roulette_cycle_supports_fifteen_positions(self):
        operators = [self.operator]
        for index in range(2, 16):
            operator = User.objects.create_user(
                username='ciclo{}@teste.com'.format(index),
                password='senha-teste',
                central=self.central,
                company=self.company,
            )
            operator.groups.add(self.operator_group)
            operators.append(operator)

        roulette = self._create_roulette(
            company=self.company,
            is_active=True,
            activated_at=timezone.now(),
            next_position=15,
        )
        roulette.priorities.all().delete()
        ManualRoulettePriority.objects.bulk_create([
            ManualRoulettePriority(
                roulette=roulette,
                position=position,
                operator=operator,
            )
            for position, operator in enumerate(operators, start=1)
        ])

        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )

        distribution_orchestrator(lead, allow_manual_roulette=True)

        lead.refresh_from_db()
        roulette.refresh_from_db()
        self.assertEqual(lead.responsible, operators[-1])
        self.assertEqual(roulette.next_position, 1)

    def test_empty_roulette_slot_records_decision_not_transfer(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=None,
            is_active=True,
            activated_at=timezone.now(),
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )

        distribution_orchestrator(
            lead,
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        roulette.refresh_from_db()

        self.assertIsNone(lead.responsible)
        self.assertEqual(roulette.next_position, 2)
        self.assertTrue(LeadTransferLog.objects.filter(
            lead=lead, event_kind='decision', reason_code='empty_or_invalid_slot',
        ).exists())

    def test_new_meta_lead_with_inactive_roulette_stays_with_manager(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=False,
            activated_at=timezone.now(),
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )

        distribution_orchestrator(
            lead,
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        roulette.refresh_from_db()
        self.assertIsNone(lead.responsible)
        self.assertEqual(roulette.next_position, 1)
        self.assertFalse(LeadTransferLog.objects.filter(lead=lead).exists())

    def test_today_meta_lead_created_before_activation_enters_roulette(self):
        activated_at = timezone.now()
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=activated_at,
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )
        lead.created_date = activated_at - timedelta(seconds=5)
        lead.save(update_fields=['created_date'])

        distribution_orchestrator(
            lead,
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        roulette.refresh_from_db()
        self.assertEqual(lead.responsible, self.operator)
        self.assertEqual(roulette.next_position, 2)
        self.assertTrue(LeadTransferLog.objects.filter(lead=lead, event_kind='movement').exists())

    def test_non_meta_provider_does_not_use_roulette(self):
        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='email',
            status='1',
        )

        distribution_orchestrator(
            lead,
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        self.assertIsNone(lead.responsible)
        self.assertFalse(LeadTransferLog.objects.filter(lead=lead).exists())

    def test_meta_lead_with_responsible_is_preserved(self):
        another_operator = User.objects.create_user(
            username='outro@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        another_operator.groups.add(self.operator_group)
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
            responsible=another_operator,
        )

        distribution_orchestrator(
            lead,
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        roulette.refresh_from_db()
        self.assertEqual(lead.responsible, another_operator)
        self.assertEqual(roulette.next_position, 1)
        self.assertFalse(LeadTransferLog.objects.filter(lead=lead).exists())

    def test_active_roulette_takes_precedence_over_campaign(self):
        another_operator = User.objects.create_user(
            username='campanha@teste.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        another_operator.groups.add(self.operator_group)
        campaign = CampaignFacebookDistribution.objects.create(
            central=self.central,
            company=self.company,
            name='Campanha teste',
            fbid='123',
        )
        campaign.base_users.add(another_operator)
        campaign.users.add(another_operator)
        self.company.campaign_on_duty = True
        self.company.save()

        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
            campaign='123',
        )

        distribution_orchestrator(
            lead,
            campaign='123',
            allow_manual_roulette=True,
        )

        lead.refresh_from_db()
        self.assertEqual(lead.responsible, self.operator)

    def test_automatic_call_uses_active_roulette(self):
        self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )

        distribution_orchestrator(lead)

        lead.refresh_from_db()
        self.assertEqual(lead.responsible, self.operator)
        self.assertTrue(LeadTransferLog.objects.filter(lead=lead, event_kind='movement').exists())

    def test_stop_then_start_processes_only_new_leads(self):
        start_time = timezone.now()
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=start_time,
        )
        old_lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )
        Context.objects.filter(pk=old_lead.pk).update(
            created_date=start_time - timedelta(seconds=5),
        )
        old_lead.refresh_from_db()

        distribution_orchestrator(
            old_lead,
            allow_manual_roulette=True,
        )
        self.assertIsNone(old_lead.responsible)

        # Stop and start again
        roulette.is_active = False
        roulette.save()
        new_start = start_time + timedelta(seconds=10)
        roulette.is_active = True
        roulette.activated_at = new_start
        roulette.save()

        new_lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='fb_mkt',
            strategic_origin='meta',
            status='1',
        )
        Context.objects.filter(pk=new_lead.pk).update(
            created_date=new_start + timedelta(seconds=1),
        )
        new_lead.refresh_from_db()
        distribution_orchestrator(
            new_lead,
            allow_manual_roulette=True,
        )
        new_lead.refresh_from_db()
        self.assertEqual(new_lead.responsible, self.operator)
