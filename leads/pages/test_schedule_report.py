from datetime import datetime
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import QueryDict
from django.test import TestCase, override_settings
from django.urls import reverse

from chats.models import CampaignFilterOption, Context, LeadSchedule
from clients.models import Central, Company, User
from pages.schedule_metrics import (
    build_schedule_report,
    parse_schedule_filters,
)
from salesmanagement.models import (
    Block,
    Contract,
    Empreendimento,
    Proposal,
    Reservation,
    Unit,
)


@override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
})
class ScheduleReportTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.enterContext(patch('django_user_agents.utils.cache', None))
        self.enterContext(patch(
            'salesmanagement.signals.sync_empreendimento_to_netiv_task.delay',
        ))
        self.enterContext(patch(
            'salesmanagement.signals.update_empreendimento_to_netiv_task.delay',
        ))
        self.enterContext(patch(
            'chats.automation_protection.protect_sensitive_write',
        ))
        self.central = Central.objects.create(name='Central relatório', type='b2b')
        self.company = Company.objects.create(
            central=self.central, name='Montaresa', active=True,
        )
        self.other_company = Company.objects.create(
            central=self.central, name='Outra equipe', active=True,
        )
        self.external_central = Central.objects.create(
            name='Central externa', type='b2b',
        )
        self.external_company = Company.objects.create(
            central=self.external_central, name='Fora', active=True,
        )
        self.user = User.objects.create_user(
            username='central-relatorio', password='senha-teste',
            central=self.central, company=self.company, is_active=True,
        )
        self.user.groups.add(Group.objects.get_or_create(name='centrais')[0])
        self.client.force_login(self.user)
        self.filters = parse_schedule_filters(QueryDict(
            'from=2026-11-01&to=2026-11-30',
        ))

    def create_lead(self, company=None, **fields):
        return Context.objects.create(
            central=company.central if company else self.central,
            company=company or self.company,
            provider='teste',
            status='2',
            name='Lead de teste',
            **fields,
        )

    def create_schedule(
        self, lead, day, outcome='pending', archived_at=None,
        schedule_type='common',
    ):
        return LeadSchedule.objects.create(
            central=lead.central,
            company=lead.company,
            lead=lead,
            schedule_type=schedule_type,
            publish_at=datetime.fromisoformat(f'{day} 12:00:00'),
            outcome=outcome,
            finished=outcome == 'completed',
            archived_at=archived_at,
            ticket_snapshot={} if archived_at else None,
        )

    def create_signed_contract(self, lead):
        development = Empreendimento.objects.create(
            central=lead.central,
            name='Empreendimento independente',
            social_reason='Razão social',
        )
        block = Block.objects.create(empreendimento=development, name='Bloco A')
        unit = Unit.objects.create(
            empreendimento=development,
            block=block,
            name='Unidade A',
            number=1,
            floor='1',
            total_area=50,
            price=300000,
        )
        reservation = Reservation.objects.create(lead=lead, unit=unit)
        proposal = Proposal.objects.create(reservation=reservation)
        return Contract.objects.create(proposal=proposal, status='signed')

    def create_campaign_option(
        self, label, any_terms, required_terms='', central=None, **fields,
    ):
        return CampaignFilterOption.objects.create(
            central=central or self.central,
            label=label,
            any_terms=any_terms,
            required_terms=required_terms,
            **fields,
        )

    def test_report_counts_schedules_and_sales_in_selected_period(self):
        completed_history = self.create_schedule(
            self.create_lead(), '2026-11-05', outcome='completed',
            archived_at=datetime(2026, 11, 10),
        )
        self.create_schedule(
            completed_history.lead, '2026-11-12', outcome='no_show',
        )
        self.create_schedule(
            self.create_lead(), '2026-11-20', outcome='completed',
            schedule_type='netiv_ia',
        )
        self.create_schedule(
            self.create_lead(), '2026-10-31', outcome='completed',
            archived_at=datetime(2026, 11, 2),
        )

        self.create_lead(date_of_sale=datetime(2026, 8, 1))
        self.create_lead(date_of_sale=datetime(2026, 11, 1))
        contract_lead = self.create_lead(date_of_sale=datetime(2026, 9, 1))
        self.create_signed_contract(contract_lead)
        self.create_lead(
            date_of_sale=datetime(2026, 11, 1), sale_status='distrato',
        )

        cards = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )

        self.assertEqual(cards, [{
            'company_id': self.company.pk,
            'company_name': 'Montaresa',
            'total': 3,
            'effective': 2,
            'returns': 1,
            'effective_returned': 1,
            'sales': 1,
            'effective_rate': 67,
            'return_rate': 50,
            'sales_rate': 100,
        }])

    def test_legacy_effective_returned_does_not_drive_return_rate(self):
        returned_lead = self.create_lead()
        self.create_schedule(returned_lead, '2026-11-10', outcome='completed')
        self.create_schedule(returned_lead, '2026-12-15', outcome='pending')

        transferred_lead = self.create_lead()
        self.create_schedule(transferred_lead, '2026-11-11', outcome='completed')
        later = self.create_schedule(transferred_lead, '2026-11-20')
        LeadSchedule.objects.filter(pk=later.pk).update(company=self.other_company)

        earlier_only = self.create_lead()
        self.create_schedule(earlier_only, '2026-10-01')
        self.create_schedule(earlier_only, '2026-11-12', outcome='completed')
        self.create_schedule(
            earlier_only, '2026-12-01', schedule_type='return_call',
        )

        card, = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )

        self.assertEqual(card['effective'], 3)
        self.assertEqual(card['effective_returned'], 2)
        self.assertEqual(card['return_rate'], 0)

    def test_return_rate_counts_archived_visits_and_can_exceed_hundred(self):
        for index in range(3):
            self.create_schedule(
                self.create_lead(), '2026-11-05',
                outcome='completed' if index < 2 else 'no_show',
                archived_at=datetime(2026, 11, 8),
            )
        card, = build_schedule_report(self.central.pk, [self.company], self.filters)
        self.assertEqual(card['return_rate'], 150)
        self.assertEqual(card['effective_returned'], 0)

    def test_rates_use_zero_for_empty_base_and_sales_can_exceed_hundred(self):
        for day in ('2026-11-02', '2026-11-03'):
            self.create_lead(date_of_sale=datetime.fromisoformat(f'{day} 10:00'))
        lead = self.create_lead()
        self.create_schedule(
            lead, '2026-11-05', archived_at=datetime(2026, 11, 6),
        )

        card, = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )
        empty, = build_schedule_report(
            self.central.pk, [self.other_company], self.filters,
        )

        self.assertEqual(card['effective_rate'], 0)
        self.assertEqual(card['return_rate'], 0)
        self.assertEqual(card['sales_rate'], 200)
        self.assertEqual(
            (empty['effective_rate'], empty['return_rate'], empty['sales_rate']),
            (0, 0, 0),
        )

    def test_report_aggregates_with_fixed_query_count(self):
        for company in (self.company, self.other_company):
            lead = self.create_lead(company=company)
            self.create_schedule(lead, '2026-11-15')

        with self.assertNumQueries(3):
            cards = build_schedule_report(
                self.central.pk, [self.company, self.other_company], self.filters,
            )

        self.assertEqual([card['total'] for card in cards], [1, 1])

    def test_sales_count_rows_not_leads_and_include_null_status(self):
        simple_lead = self.create_lead(
            date_of_sale=datetime(2026, 11, 1), sale_status=None,
        )
        contract_lead = self.create_lead(
            date_of_sale=datetime(2026, 11, 1), sale_status=None,
        )
        self.create_signed_contract(contract_lead)
        self.create_signed_contract(contract_lead)

        cards = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )

        self.assertEqual(cards[0]['sales'], 3)
        self.assertIsNotNone(simple_lead.date_of_sale)

    def test_sales_use_commercial_date_and_contract_creation_fallback(self):
        commercial_lead = self.create_lead(
            date_of_sale=datetime(2026, 10, 31),
        )
        commercial_contract = self.create_signed_contract(commercial_lead)
        Contract.objects.filter(pk=commercial_contract.pk).update(
            created_date=datetime(2026, 11, 15),
        )

        fallback_lead = self.create_lead(date_of_sale=None)
        fallback_contract = self.create_signed_contract(fallback_lead)
        Contract.objects.filter(pk=fallback_contract.pk).update(
            created_date=datetime(2026, 11, 15),
        )

        simple_inside = self.create_lead(
            date_of_sale=datetime(2026, 11, 1),
        )
        self.create_lead(date_of_sale=datetime(2026, 10, 31))

        cards = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )

        self.assertEqual(cards[0]['sales'], 2)
        self.assertIsNotNone(simple_inside.date_of_sale)

    def test_empty_selection_does_not_query(self):
        with self.assertNumQueries(0):
            self.assertEqual(
                build_schedule_report(self.central.pk, [], self.filters),
                [],
            )

    def test_report_respects_schedule_company_and_excludes_non_visits(self):
        lead = self.create_lead()
        self.create_schedule(lead, '2026-11-15', schedule_type='return_call')
        self.create_schedule(lead, '2026-11-15', schedule_type='marked_signature')
        self.create_schedule(lead, '2026-11-15', schedule_type='common')
        other_central_lead = self.create_lead(company=self.external_company)
        self.create_schedule(other_central_lead, '2026-11-15')

        cards = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )

        self.assertEqual(cards[0]['total'], 1)

    def test_schedule_date_boundaries_and_legacy_finished_flag(self):
        lead = self.create_lead()
        self.create_schedule(
            lead, '2026-11-01', outcome='completed',
        )
        end_of_period = LeadSchedule.objects.create(
            central=self.central,
            company=self.company,
            lead=lead,
            schedule_type='common',
            publish_at=datetime(2026, 11, 30, 23, 59, 59, 999999),
            outcome='unknown',
            finished=True,
        )
        self.create_schedule(
            lead, '2026-12-01', outcome='completed',
        )

        cards = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )

        self.assertEqual(cards[0]['total'], 2)
        self.assertEqual(cards[0]['effective'], 1)
        self.assertEqual(cards[0]['returns'], 0)
        self.assertTrue(end_of_period.finished)

    def test_parse_filters_requires_valid_inclusive_range_and_at_most_five(self):
        parsed = parse_schedule_filters(QueryDict(
            'from=2026-11-01&to=2026-11-30&company=1&company=1',
        ))
        self.assertEqual(parsed['range_from'], datetime(2026, 11, 1))
        self.assertEqual(parsed['range_to_exclusive'], datetime(2026, 12, 1))
        self.assertEqual(parsed['company_ids'], [1])

        invalid_queries = (
            'from=2026-11-01',
            'from=2026-11-31&to=2026-11-30',
            'from=2026-12-01&to=2026-11-30',
            'from=9999-12-31&to=9999-12-31',
            'from=2026-11-01&to=2026-11-30&company=abc',
            'from=2026-11-01&to=2026-11-30&company=0',
            'from=2026-11-01&to=2026-11-30&company=1&company=2&company=3&company=4&company=5&company=6',
            'from=2026-11-01&to=2026-11-30&channel=tiktok',
        )
        for query in invalid_queries:
            with self.subTest(query=query), self.assertRaises(ValueError):
                parse_schedule_filters(QueryDict(query))

    def test_view_renders_cards_and_json_aggregates_without_personal_data(self):
        lead = self.create_lead(date_of_sale=datetime(2026, 11, 1))
        self.create_schedule(lead, '2026-11-15', outcome='completed')
        url = reverse('schedule_report')

        page = self.client.get(url, {
            'from': '2026-11-01',
            'to': '2026-11-30',
            'company': self.company.pk,
        })
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'schedule-report__summary-period')
        self.assertContains(page, 'Período Filtrado:')
        self.assertContains(page, '01/11/2026 a 30/11/2026')
        self.assertContains(page, 'Agendamentos efetivos')
        self.assertContains(page, 'Vendas de 01/11/2026 a 30/11/2026 (meses inteiros) · exceto distratos')
        self.assertContains(page, 'EMPREENDIMENTOS')
        self.assertContains(page, 'APLICAR FILTRO')
        self.assertContains(page, 'CANAL DE AQUISIÇÃO')
        self.assertContains(page, 'name="channel"')
        self.assertContains(page, 'Todos os canais')
        self.assertNotContains(page, 'schedule-report__channel-select is-selected')
        self.assertContains(page, 'type="checkbox" name="company"')
        self.assertContains(page, 'schedule-report__info')
        self.assertContains(page, 'role="tooltip"')
        self.assertContains(page, 'Selecione até cinco empreendimentos.')
        self.assertEqual(page.content.count(b'data-tv-toggle'), 1)
        self.assertContains(page, 'schedule-report__rate', count=3)
        self.assertContains(page, 'Como a porcentagem dos indicadores é calculada')
        self.assertContains(
            page, 'o número grande e a porcentagem são cálculos diferentes',
        )
        self.assertContains(
            page, 'Porcentagem: vendas ÷ número de retornos. Pode passar de 100%.',
        )

        empty_page = self.client.get(url, {
            'from': '2026-11-01',
            'to': '2026-11-30',
        })
        self.assertContains(
            empty_page,
            'Selecione até cinco Empreendimentos para visualizar no relatorio.',
        )
        self.assertContains(
            empty_page,
            'Os agendamentos usam as datas exatas do período e as vendas usam os meses inteiros do período escolhido',
        )

        data = self.client.get(url, {
            'format': 'json',
            'from': '2026-11-01',
            'to': '2026-11-30',
            'company': self.company.pk,
        })
        self.assertEqual(data.status_code, 200)
        self.assertIsNone(data.json()['acquisition_channel'])
        self.assertEqual(data.json()['cards'][0]['effective'], 1)
        self.assertEqual(data.json()['cards'][0]['effective_rate'], 100)
        self.assertEqual(
            data.json()['sales_scope'],
            'selected_months_except_distrato',
        )
        self.assertNotIn('lead_name', data.json()['cards'][0])
        self.assertNotIn('phone', data.json()['cards'][0])

    def test_new_lead_receives_immutable_acquisition_channel(self):
        lead = Context.objects.create(
            central=self.central,
            company=self.company,
            provider='netiv_ia',
            status='1',
            name='Lead NETIV',
        )
        self.assertEqual(lead.acquisition_channel, 'netiv')

        lead.provider = 'site'
        lead.save()
        lead.refresh_from_db()
        self.assertEqual(lead.acquisition_channel, 'netiv')

        lead.acquisition_channel = 'manual'
        with self.assertRaises(ValidationError):
            lead.save()
        with self.assertRaises(ValidationError):
            Context.objects.filter(pk=lead.pk).update(
                acquisition_channel='manual',
            )

    def test_parse_filters_accepts_known_acquisition_channel(self):
        parsed = parse_schedule_filters(QueryDict('channel=landing_page'))

        self.assertEqual(parsed['channel'], 'landing_page')
        self.assertEqual(parse_schedule_filters(QueryDict(''))['channel'], '')

    def test_acquisition_channel_filters_schedules_and_sales(self):
        meta_lead = self.create_lead(
            strategic_origin='meta',
            date_of_sale=datetime(2026, 11, 2),
        )
        manual_lead = self.create_lead(
            strategic_origin='manual',
            date_of_sale=datetime(2026, 11, 3),
        )
        self.create_signed_contract(self.create_lead(
            strategic_origin='meta',
            date_of_sale=datetime(2026, 11, 4),
        ))
        self.create_schedule(meta_lead, '2026-11-10', outcome='completed')
        self.create_schedule(manual_lead, '2026-11-11', outcome='completed')
        filters = parse_schedule_filters(QueryDict(
            'from=2026-11-01&to=2026-11-30&channel=meta',
        ))

        with self.assertNumQueries(3):
            cards = build_schedule_report(
                self.central.pk, [self.company], filters,
            )

        self.assertEqual(cards[0]['total'], 1)
        self.assertEqual(cards[0]['effective'], 1)
        self.assertEqual(cards[0]['sales'], 2)

        all_cards = build_schedule_report(
            self.central.pk, [self.company], self.filters,
        )
        self.assertEqual(all_cards[0]['total'], 2)
        self.assertEqual(all_cards[0]['sales'], 3)

    def test_report_preserves_selected_channel_and_rejects_unknown_channel(self):
        url = reverse('schedule_report')
        page = self.client.get(url, {
            'from': '2026-11-01',
            'to': '2026-11-30',
            'company': self.company.pk,
            'channel': 'meta',
        })
        self.assertContains(page, '<option value="meta" selected>')
        self.assertContains(page, 'schedule-report__channel-select is-selected')
        self.assertContains(page, '30/11/2026 · Meta Ads')
        self.assertEqual(
            self.client.get(url, {'channel': 'tiktok'}).status_code,
            400,
        )
        data = self.client.get(url, {
            'format': 'json',
            'from': '2026-11-01',
            'to': '2026-11-30',
            'company': self.company.pk,
            'channel': 'meta',
        })
        self.assertEqual(data.json()['acquisition_channel'], 'meta')

    def test_sales_use_whole_months_of_selected_period(self):
        for day in ('2026-10-31', '2026-11-01', '2026-11-30', '2026-12-01'):
            self.create_lead(date_of_sale=datetime.fromisoformat(f'{day} 10:00'))
        lead = self.create_lead()
        self.create_schedule(lead, '2026-11-10')
        self.create_schedule(lead, '2026-11-25')

        narrow = parse_schedule_filters(QueryDict('from=2026-11-05&to=2026-11-20'))
        card, = build_schedule_report(self.central.pk, [self.company], narrow)
        self.assertEqual((card['total'], card['sales']), (1, 2))
        self.assertEqual(
            (narrow['sales_from'], narrow['sales_to']),
            ('2026-11-01', '2026-11-30'),
        )

        crossing = parse_schedule_filters(QueryDict('from=2026-10-15&to=2026-12-02'))
        card, = build_schedule_report(self.central.pk, [self.company], crossing)
        self.assertEqual(card['sales'], 4)
        self.assertEqual(
            (crossing['sales_from'], crossing['sales_to']),
            ('2026-10-01', '2026-12-31'),
        )

    def test_campaign_option_filters_schedules_and_sales_by_lead_campaign(self):
        options = {
            'panfleto': self.create_campaign_option('Panfleto', 'panflet, folheto'),
            'abordagem': self.create_campaign_option('Abordagem', 'abordagem'),
            'abordagem_rua': self.create_campaign_option(
                'Abordagem de Rua', 'abordagem', 'rua',
            ),
            'panfletagem': self.create_campaign_option('Panfletagem', 'panfletagem'),
        }
        campaigns = (
            'Panfleto corretor', 'FOLHETO', 'Panfletagem',
            'Abordagem fone', 'abordagem rua', 'Motoboy', None,
        )
        for campaign in campaigns:
            lead = self.create_lead(
                campaign=campaign, strategic_origin='imported',
            )
            self.create_schedule(lead, '2026-11-10', outcome='completed')
        self.create_lead(
            campaign='Panfleto', date_of_sale=datetime(2026, 11, 2),
        )
        self.create_signed_contract(self.create_lead(
            campaign='Folheto', date_of_sale=datetime(2026, 11, 3),
        ))
        self.create_lead(
            campaign='Motoboy', date_of_sale=datetime(2026, 11, 4),
        )

        expected = {
            'panfleto': (3, 2),
            'panfletagem': (1, 0),
            'abordagem': (2, 0),
            'abordagem_rua': (1, 0),
        }
        for key, (total, sales) in expected.items():
            filters = parse_schedule_filters(
                QueryDict(
                    'from=2026-11-01&to=2026-11-30'
                    f'&channel={options[key].filter_value}',
                ),
                central_id=self.central.pk,
            )
            with self.subTest(option=key), self.assertNumQueries(3):
                card, = build_schedule_report(
                    self.central.pk, [self.company], filters,
                )
                self.assertEqual(
                    (card['total'], card['effective'], card['sales']),
                    (total, total, sales),
                )

    def test_campaign_option_must_be_active_and_from_user_central(self):
        inactive = self.create_campaign_option('Antiga', 'antiga', active=False)
        external = self.create_campaign_option(
            'Externa', 'externa', central=self.external_central,
        )
        for option in (inactive, external):
            with self.subTest(option=option.label), self.assertRaises(ValueError):
                parse_schedule_filters(
                    QueryDict(f'channel={option.filter_value}'),
                    central_id=self.central.pk,
                )
        with self.assertRaises(ValueError):
            parse_schedule_filters(QueryDict('channel=campanha_abc'))
        self.assertEqual(
            self.client.get(
                reverse('schedule_report'), {'channel': external.filter_value},
            ).status_code,
            400,
        )

    def test_campaign_option_requires_at_least_one_term(self):
        option = CampaignFilterOption(
            central=self.central, label='Vazia', any_terms=' , ',
        )
        with self.assertRaises(ValidationError):
            option.full_clean()

    def test_report_renders_campaign_options_after_channels_and_keeps_selection(self):
        rua = self.create_campaign_option(
            'Abordagem de Rua', 'abordagem', 'rua', order=30,
        )
        self.create_campaign_option('Panfleto', 'panflet, folheto', order=10)
        oculta = self.create_campaign_option('Oculta', 'oculta', active=False)
        externa = self.create_campaign_option(
            'Externa', 'externa', central=self.external_central,
        )
        url = reverse('schedule_report')
        params = {
            'from': '2026-11-01',
            'to': '2026-11-30',
            'company': self.company.pk,
            'channel': rua.filter_value,
        }

        page = self.client.get(url, params)
        self.assertContains(page, '<optgroup label="Campanha informada no lead">')
        self.assertContains(page, f'<option value="{rua.filter_value}" selected>')
        self.assertContains(page, 'schedule-report__channel-select is-selected')
        self.assertContains(page, '30/11/2026 · Abordagem de Rua')
        self.assertNotContains(page, f'value="{oculta.filter_value}"')
        self.assertNotContains(page, f'value="{externa.filter_value}"')
        content = page.content.decode()
        self.assertLess(content.index('value="outros"'), content.index('>Panfleto<'))
        self.assertLess(
            content.index('>Panfleto<'), content.index('>Abordagem de Rua<'),
        )

        data = self.client.get(url, {**params, 'format': 'json'}).json()
        self.assertIsNone(data['acquisition_channel'])
        self.assertEqual(
            data['campaign_option'], {'id': rua.pk, 'label': 'Abordagem de Rua'},
        )
        self.assertEqual(
            data['sales_period'], {'from': '2026-11-01', 'to': '2026-11-30'},
        )

    def test_view_checks_group_and_company_scope(self):
        url = reverse('schedule_report')
        params = {
            'from': '2026-11-01',
            'to': '2026-11-30',
            'company': self.external_company.pk,
        }
        self.assertEqual(self.client.get(url, params).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 405)

        central_group = Group.objects.get(name='centrais')
        self.user.groups.remove(central_group)
        self.assertEqual(self.client.get(url, params).status_code, 403)

    def test_receptionist_is_denied_even_if_also_in_central_group(self):
        self.user.groups.add(Group.objects.get_or_create(name='recepcionistas')[0])

        self.assertEqual(
            self.client.get(reverse('schedule_report')).status_code,
            403,
        )

    def test_inactive_company_is_not_selectable(self):
        self.company.active = False
        self.company.save(update_fields=['active'])

        response = self.client.get(reverse('schedule_report'), {
            'from': '2026-11-01',
            'to': '2026-11-30',
            'company': self.company.pk,
        })

        self.assertEqual(response.status_code, 404)

    def test_date_inputs_stay_iso_when_filters_are_changed_in_tv_mode(self):
        url = reverse('schedule_report')
        for start, end in (('2026-11-02', '2026-11-20'), ('2026-10-03', '2026-10-18')):
            page = self.client.get(url, {
                'from': start, 'to': end, 'company': self.company.pk, 'tv': '1',
            })
            self.assertContains(page, f'value="{start}" required')
            self.assertContains(page, f'value="{end}" required')
            self.assertContains(page, 'name="tv" value="1"')
            self.assertNotContains(page, 'data-fullscreen')

    def test_refresh_is_opt_in_and_reads_current_central_setting(self):
        url = reverse('schedule_report')
        params = {'format': 'results', 'company': self.company.pk}
        self.assertContains(self.client.get(url, params), 'data-refresh-seconds="0"')
        self.central.schedule_report_refresh_enabled = True
        self.central.schedule_report_refresh_seconds = 86400
        self.central.save()
        self.external_central.refresh_from_db()
        self.assertFalse(self.external_central.schedule_report_refresh_enabled)
        result = self.client.get(url, params)
        self.assertContains(result, 'data-refresh-seconds="86400"')
        self.assertNotContains(result, 'name="from"')
        self.assertIn('no-store', result.headers['Cache-Control'])

        field = Central._meta.get_field('schedule_report_refresh_seconds')
        for interval in (4, 86401):
            with self.subTest(interval=interval), self.assertRaises(ValidationError):
                field.clean(interval, self.central)
        for interval in (5, 86400):
            self.assertEqual(field.clean(interval, self.central), interval)

    def test_detail_reuses_counts_and_does_not_show_leads_from_other_centrals(self):
        lead = self.create_lead(campaign='Campanha do card', responsible=self.user)
        self.create_schedule(lead, '2026-11-07', 'completed', datetime(2026, 11, 8))
        self.create_schedule(lead, '2026-11-10')
        external_lead = self.create_lead(company=self.external_company, campaign='Não mostrar')
        stale = self.create_schedule(external_lead, '2026-11-10')
        LeadSchedule.objects.filter(pk=stale.pk).update(central=self.central, company=self.company)
        params = {'from': '2026-11-01', 'to': '2026-11-30', 'metric': 'returns'}
        url = reverse('schedule_report_detail', args=[self.company.pk])
        page = self.client.get(url, params)
        self.assertContains(page, 'Campanha do card', count=4)
        self.assertNotContains(page, 'Não mostrar')
        totals = [2, 1, 1]
        self.assertEqual([panel['total'] for panel in page.context['panels']], totals)
        self.assertEqual([sum(item['total'] for item in chart) for chart in page.context['charts']], totals[:2])
        report = self.client.get(reverse('schedule_report'), {
            **params, 'company': self.company.pk, 'format': 'json',
        }).json()['cards'][0]
        self.assertEqual([report[key] for key in ('total', 'effective', 'returns')], totals)
        external = self.client.get(
            reverse('schedule_report_detail', args=[self.external_company.pk]), params,
        )
        self.assertEqual(external.status_code, 404)
        self.user.groups.add(Group.objects.get_or_create(name='recepcionistas')[0])
        self.assertEqual(self.client.get(url, params).status_code, 403)

    def test_scoped_sales_match_card_without_matching_development_name(self):
        self.create_lead(date_of_sale=datetime(2026, 11, 1), strategic_origin='manual')
        buyer = self.create_lead(date_of_sale=datetime(2026, 12, 15), strategic_origin='manual')
        self.create_signed_contract(buyer)
        self.create_lead(date_of_sale=datetime(2026, 12, 15), sale_status='distrato', strategic_origin='manual')
        self.create_lead(date_of_sale=datetime(2026, 12, 15), strategic_origin='meta')
        self.create_lead(company=self.other_company, date_of_sale=datetime(2026, 12, 15), strategic_origin='manual')
        filters = {'from': '2026-11-20', 'to': '2026-12-02', 'channel': 'manual'}
        report_url = reverse('schedule_report')
        report_params = {
            **filters, 'company': [self.company.pk, self.other_company.pk], 'tv': '1',
        }
        report = self.client.get(report_url, report_params)
        card = next(card for card in report.context['report']['cards'] if card['company_id'] == self.company.pk)
        self.assertEqual(card['sales'], 2)
        sales = self.client.get(card['sales_url'])
        self.assertEqual(sales.status_code, 200)
        self.assertEqual(sales.context['total_filtered_sales'], 2)
        self.assertEqual(sales.context['schedule_scope']['company'], self.company)
        self.assertContains(sales, '01/11/2026 a 31/12/2026', html=False)
        back = self.client.get(sales.context['schedule_scope']['back_url'])
        self.assertEqual(set(back.context['selected_company_ids']), {self.company.pk, self.other_company.pk})
        self.assertTrue(back.context['tv_mode'])
        self.assertIn('no-store', sales.headers['Cache-Control'])

        sales_url = reverse('sales_list')
        self.assertEqual(self.client.get(sales_url, {'schedule_company': ''}).status_code, 400)
        self.assertEqual(self.client.get(sales_url, {
            'schedule_company': self.external_company.pk,
        }).status_code, 404)
        self.assertEqual(self.client.get(sales_url, {
            'schedule_company': self.company.pk, 'export': 'xls',
        }).status_code, 400)
