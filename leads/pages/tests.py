import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.test import TestCase
from django.test import override_settings
from django.utils import timezone
from django.urls import reverse

from chats.models import (
    Condition,
    Context,
    ContextHistory,
    LeadSchedule,
    VisitBookingCredit,
)
from clients.models import (
    Central,
    Company,
    User,
)
from salesmanagement.models import Block, Contract, Empreendimento, Proposal, Reservation, Unit


@override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
})
class SaleDateTests(TestCase):
    @staticmethod
    def local_datetime(year, month, day):
        return timezone.make_aware(
            datetime(year, month, day), timezone.get_default_timezone(),
        )

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.enterContext(patch(
            'salesmanagement.signals.sync_empreendimento_to_netiv_task.delay',
        ))
        self.central = Central.objects.create(name='Central datas', type='b2b')
        self.company = Company.objects.create(central=self.central, name='Equipe datas')
        self.user = User.objects.create_superuser(
            username='datas@teste.com', email='datas@teste.com', password='senha-teste',
            first_name='Gestor', central=self.central, company=self.company,
        )
        self.user.groups.add(Group.objects.get_or_create(name='centrais')[0])
        self.client.force_login(self.user)
        self.development = Empreendimento.objects.create(
            central=self.central, name='Empreendimento datas', social_reason='Teste',
            address='Rua Teste', address_number='24', neighborhood='Centro',
            city='São Paulo', state='SP',
        )
        block = Block.objects.create(empreendimento=self.development, name='Bloco A')
        self.unit = Unit.objects.create(
            empreendimento=self.development, block=block, name='Apartamento', number=24,
            floor='2', total_area=50, price=300000,
        )
        self.lead = self.create_lead()
        reservation = Reservation.objects.create(lead=self.lead, unit=self.unit)
        proposal = Proposal.objects.create(reservation=reservation, valor_total_venda=300000)
        self.contract = Contract.objects.create(proposal=proposal, status='signed')
        self.original_date = self.local_datetime(2026, 9, 15)
        Contract.objects.filter(pk=self.contract.pk).update(created_date=self.original_date)
        self.payload = {
            'venda_id': str(self.contract.pk),
            'lead_id': str(self.lead.pk),
            'tipo_venda': 'contract',
            'cliente': self.lead.name,
        }

    def create_lead(self, **fields):
        return Context.objects.create(**{
            'central': self.central,
            'company': self.company,
            'responsible': self.user,
            'provider': 'teste',
            'status': '2',
            'name': 'Cliente datas',
            'date_of_sale': self.local_datetime(2026, 9, 15),
            'selling_price': 300000,
            'sale_status': 'em_analise',
            **fields,
        })

    def sales(self, view_name='sales_list', **params):
        response = self.client.get(reverse(view_name), params)
        self.assertEqual(response.status_code, 200)
        return response.context['sales_list']

    def save_date(self, date, **fields):
        return self.client.post(reverse('save_sale_data'), {
            **self.payload, 'data_venda': date, **fields,
        })

    def test_contract_date_edit_moves_sale_and_preserves_contract_creation(self):
        response = self.save_date('10/10/2026')

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        self.lead.refresh_from_db()
        self.contract.refresh_from_db()
        self.assertEqual(self.lead.date_of_sale, self.local_datetime(2026, 10, 10))
        self.assertEqual(self.contract.created_date, self.original_date)
        self.assertEqual(self.sales(mes='2026-09'), [])
        sale, = self.sales(mes='2026-10')
        self.assertEqual(sale['type'], 'contract')
        self.assertEqual(sale['sale_date'], self.lead.date_of_sale)
        response = self.client.get(reverse('sales_list'), {'mes': '2026-10'})
        self.assertContains(response, 'data-sale-date="10/10/2026"')
        self.assertTrue(ContextHistory.objects.filter(
            lead=self.lead, field='DATA DA VENDA',
            change__contains="'15/09/2026' → '10/10/2026'",
        ).exists())

    def test_first_contract_date_edit_records_missing_previous_date(self):
        Context.objects.filter(pk=self.lead.pk).update(date_of_sale=None)

        response = self.save_date('10/10/2026')

        self.assertEqual(response.status_code, 200)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.date_of_sale, self.local_datetime(2026, 10, 10))
        self.assertTrue(ContextHistory.objects.filter(
            lead=self.lead, field='DATA DA VENDA',
            change__contains="'N/A' → '10/10/2026'",
        ).exists())

    def test_simple_date_edit_moves_sale(self):
        lead = self.create_lead()
        response = self.save_date(
            '10/10/2026', venda_id=str(lead.pk), lead_id=str(lead.pk), tipo_venda='simple',
        )

        self.assertEqual(response.status_code, 200)
        lead.refresh_from_db()
        self.assertEqual(lead.date_of_sale, self.local_datetime(2026, 10, 10))
        self.assertNotIn(lead.pk, [sale['lead_id'] for sale in self.sales(mes='2026-09')])
        sale, = self.sales(mes='2026-10')
        self.assertEqual(sale['type'], 'simple')
        self.assertEqual(sale['sale_date'], lead.date_of_sale)

    def test_both_lists_use_commercial_date_without_simple_duplicates(self):
        for view, status in [('sales_list', 'em_analise'), ('sales_distrato_list', 'distrato')]:
            with self.subTest(view=view):
                Context.objects.filter(pk=self.lead.pk).update(
                    date_of_sale=self.local_datetime(2026, 10, 10), sale_status=status,
                )
                self.assertEqual(self.sales(view, mes='2026-09'), [])
                for params in ({'mes': '2026-10'}, {}):
                    sale, = self.sales(view, **params)
                    self.assertEqual(sale['type'], 'contract')
                    self.assertEqual(sale['id'], self.contract.pk)
                    self.assertEqual(sale['sale_date'], self.local_datetime(2026, 10, 10))

    def test_both_lists_fall_back_to_contract_creation_without_commercial_date(self):
        for view, status in [('sales_list', 'em_analise'), ('sales_distrato_list', 'distrato')]:
            with self.subTest(view=view):
                Context.objects.filter(pk=self.lead.pk).update(
                    date_of_sale=None, sale_status=status,
                )
                sale, = self.sales(view, mes='2026-09')
                self.assertEqual(sale['type'], 'contract')
                self.assertEqual(sale['sale_date'], self.original_date)
                self.assertEqual(self.sales(view, mes='2026-10'), [])

    def test_both_lists_sort_contracts_by_commercial_date(self):
        for view, status in [('sales_list', 'em_analise'), ('sales_distrato_list', 'distrato')]:
            with self.subTest(view=view):
                Context.objects.filter(pk=self.lead.pk).update(
                    date_of_sale=self.local_datetime(2026, 10, 20), sale_status=status,
                )
                other_lead = self.create_lead(
                    date_of_sale=self.local_datetime(2026, 10, 10), sale_status=status,
                )
                sales = self.sales(view)
                self.assertEqual([sale['lead_id'] for sale in sales], [
                    self.lead.pk, other_lead.pk,
                ])

    def test_invalid_date_rejects_all_normal_save_changes(self):
        for kind in ('simple', 'contract'):
            with self.subTest(kind=kind):
                response = self.save_date(
                    '31/02/2026', tipo_venda=kind, corretor='Não deve salvar',
                )
                self.assertEqual(response.status_code, 400)
                self.assertFalse(response.json()['success'])
                self.assertIn('Data da venda inválida', response.json()['error'])
                self.lead.refresh_from_db()
                self.assertEqual(self.lead.date_of_sale, self.original_date)
                self.assertFalse(self.lead.sale_broker_name)
                self.assertFalse(ContextHistory.objects.filter(lead=self.lead).exists())

    def test_empty_date_preserves_existing_date_for_both_types(self):
        for kind in ('simple', 'contract'):
            with self.subTest(kind=kind):
                response = self.save_date('', tipo_venda=kind)
                self.assertEqual(response.status_code, 200)
                self.lead.refresh_from_db()
                self.assertEqual(self.lead.date_of_sale, self.original_date)
                self.assertFalse(ContextHistory.objects.filter(
                    lead=self.lead, field='DATA DA VENDA',
                ).exists())

    def test_unchanged_date_does_not_create_date_history(self):
        response = self.save_date('15/09/2026')

        self.assertEqual(response.status_code, 200)
        self.assertFalse(ContextHistory.objects.filter(
            lead=self.lead, field='DATA DA VENDA',
        ).exists())

    def test_save_only_still_requires_date(self):
        fields = {
            'save_only': 'true',
            'corretor': 'Corretor teste',
            'cpf_corretor': '529.982.247-25',
            'telefone_cliente': '11999999999',
            'email_cliente': 'cliente@example.com',
            'empreendimento': self.development.name,
            'unidade': 'Apartamento 24',
            'valor_unidade': '300.000,00',
        }
        response = self.save_date('', **fields)

        self.assertEqual(response.status_code, 400)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.date_of_sale, self.original_date)
        self.assertEqual(self.save_date('10/10/2026', **fields).status_code, 200)

    def test_status_only_ignores_invalid_date(self):
        response = self.save_date(
            '31/02/2026', status_only='true', sale_status='distrato',
        )

        self.assertEqual(response.status_code, 200)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.sale_status, 'distrato')
        self.assertEqual(self.lead.date_of_sale, self.original_date)
        self.assertFalse(ContextHistory.objects.filter(
            lead=self.lead, field='DATA DA VENDA',
        ).exists())

    def test_invalid_date_does_not_bypass_save_permission(self):
        self.user.is_superuser = False
        self.user.save(update_fields=['is_superuser'])

        response = self.save_date('31/02/2026')

        self.assertEqual(response.status_code, 403)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.date_of_sale, self.original_date)

    def test_month_filter_preserves_role_and_development_scopes(self):
        other_central = Central.objects.create(name='Outra central', type='b2b')
        other_company = Company.objects.create(central=self.central, name='Outra equipe')
        outside_company = Company.objects.create(central=other_central, name='Equipe externa')
        self.create_lead(central=other_central, company=outside_company, responsible=None)
        self.create_lead(company=other_company, responsible=None)
        self.create_lead(responsible=None)

        for view, status in [('sales_list', 'em_analise'), ('sales_distrato_list', 'distrato')]:
            Context.objects.update(sale_status=status)
            for role, expected_count in [('centrais', 3), ('clientes', 2), ('operadores', 1)]:
                with self.subTest(view=view, role=role):
                    self.user.groups.set([Group.objects.get_or_create(name=role)[0]])
                    cache.delete(f'user.{self.user.pk}')
                    cache.delete(f'user.role.{self.user.pk}')
                    sales = self.sales(view, mes='2026-09')
                    self.assertEqual(len(sales), expected_count)
                    self.assertIn(self.lead.pk, [sale['lead_id'] for sale in sales])
                    filtered = self.sales(
                        view, mes='2026-09', empreendimento=str(self.development.pk),
                    )
                    self.assertEqual([sale['lead_id'] for sale in filtered], [self.lead.pk])


@override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
})
class LeadChatViewHistoryTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Central chat teste', type='b2b')
        self.user = User.objects.create_superuser(
            username='chat@teste.com',
            email='chat@teste.com',
            password='senha-teste',
            first_name='Usuário Web',
            central=self.central,
        )
        self.client.force_login(self.user)
        self.lead = Context.objects.create(
            central=self.central,
            provider='teste',
            source='teste-source',
            status='1',
            responsible=self.user,
            name='Lead Web',
        )

    def test_opening_lead_marks_first_view_and_records_user(self):
        response = self.client.get(f'/chat/{self.lead.pk}/')

        self.assertEqual(response.status_code, 200)
        self.lead.refresh_from_db()
        history = self.lead.contexthistory_set.get(field='Visualização')

        self.assertEqual(self.lead.status, '2')
        self.assertEqual(history.responsible, self.user.first_name)
