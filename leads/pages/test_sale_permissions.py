from datetime import datetime
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from chats.models import Context, ContextHistory
from clients.models import Central, Company, User
from salesmanagement.models import SaleStatus


@override_settings(CACHES={
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
})
class SaleDataPermissionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        central = Central.objects.create(name='Central permissoes', type='b2b')
        company = Company.objects.create(central=central, name='Equipe permissoes')
        self.user = User.objects.create_user(
            username='leitor-vendas', email='leitor@example.com', password='senha-teste',
            first_name='Leitor', central=central, company=company,
        )
        self.user.groups.add(Group.objects.get_or_create(name='centrais')[0])
        self.grant('can_view_sale_data')
        self.client.force_login(self.user)
        self.lead = Context.objects.create(
            central=central, company=company, responsible=self.user,
            provider='teste', status='2', name='Venda protegida',
            date_of_sale=datetime(2026, 10, 10), selling_price=300000,
            sale_status='em_analise', sale_broker_name='Corretor original',
        )
        self.url = reverse('save_sale_data')
        self.payload = {
            'lead_id': str(self.lead.pk),
            'venda_id': str(self.lead.pk),
            'tipo_venda': 'simple',
            'cliente': self.lead.name,
            'corretor': 'Corretor alterado',
            'valor_unidade': '400.000,00',
            'data_venda': '20/10/2026',
            'sale_status': 'distrato',
            'new_status': 'DISTRATO',
        }
        self.original_sale = Context.objects.values().get(pk=self.lead.pk)
        self.original_history_count = ContextHistory.objects.filter(lead=self.lead).count()

    def permission(self, codename):
        return Permission.objects.get(
            content_type__app_label='clients', content_type__model='user',
            codename=codename,
        )

    def grant(self, *codenames):
        self.user.user_permissions.add(*(self.permission(name) for name in codenames))

    def assert_denied_without_changes(self, response):
        self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(response.json()['success'])
        self.assertEqual(Context.objects.values().get(pk=self.lead.pk), self.original_sale)
        self.assertEqual(
            ContextHistory.objects.filter(lead=self.lead).count(),
            self.original_history_count,
        )
        self.assertFalse(SaleStatus.objects.filter(sale=self.lead).exists())

    def test_view_only_modal_is_read_only_and_has_no_write_actions(self):
        response = self.client.get(reverse('sales_list'))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['can_view_sale_data'])
        self.assertFalse(response.context['can_approve_sales'])
        self.assertContains(response, 'class="btn btn-dados-venda"')
        self.assertContains(response, 'id="dadosVendaModal"')
        self.assertContains(response, '<fieldset id="saleDataFields" disabled>')
        for element_id in ('btnSalvarDados', 'btnAprovar', 'btnExcluirVenda', 'sale_status'):
            self.assertNotContains(response, f'id="{element_id}"')

    def test_view_only_cannot_save_in_any_mode(self):
        for mode in ({}, {'save_only': 'true'}, {'status_only': 'true'}):
            with self.subTest(mode=mode):
                response = self.client.post(self.url, {**self.payload, **mode})
                self.assert_denied_without_changes(response)

    def test_view_only_cannot_use_other_write_endpoints(self):
        urls = [
            '/sales/update-status/',
            '/bff-internal/salesmanagement/vendas/update_status/',
            *(reverse(name) for name in ('approve_sale', 'delete_sale', 'assign_sale_manager')),
        ]
        for url in urls:
            with self.subTest(endpoint=url):
                response = self.client.post(url, self.payload)
                self.assert_denied_without_changes(response)

    def test_manager_or_restricted_status_permission_does_not_grant_general_write(self):
        self.grant('can_edit_sale_managers', 'can_use_restricted_status')

        self.assert_denied_without_changes(self.client.post(self.url, self.payload))

    def test_approver_can_save_and_has_enabled_controls(self):
        self.grant('can_approve_sales')
        response = self.client.get(reverse('sales_list'))
        self.assertContains(response, '<fieldset id="saleDataFields">')
        self.assertContains(response, 'id="btnSalvarDados"')

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 200, response.content)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.sale_broker_name, 'Corretor alterado')
        self.assertEqual(self.lead.sale_status, 'distrato')
        self.assertEqual(self.lead.date_of_sale, datetime(2026, 10, 20))
        self.assertEqual(self.lead.selling_price, 400000)

    def test_group_approval_permission_allows_status_only_save(self):
        group = Group.objects.create(name='aprovadores-vendas')
        group.permissions.add(self.permission('can_approve_sales'))
        self.user.groups.add(group)

        response = self.client.post(self.url, {**self.payload, 'status_only': 'true'})

        self.assertEqual(response.status_code, 200, response.content)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.sale_status, 'distrato')
        self.assertEqual(self.lead.sale_status_updated_by_id, self.user.pk)
        self.assertEqual(self.lead.sale_broker_name, 'Corretor original')

    def test_restricted_status_requires_its_permission_in_all_save_modes(self):
        self.grant('can_approve_sales')
        for status in ('editar', 'devolvida'):
            for mode in ({}, {'save_only': 'true'}, {'status_only': 'true'}):
                with self.subTest(status=status, mode=mode):
                    response = self.client.post(self.url, {
                        **self.payload, **mode, 'sale_status': status,
                    })
                    self.assert_denied_without_changes(response)

    def test_restricted_status_allowed_with_both_write_permissions(self):
        self.grant('can_approve_sales', 'can_use_restricted_status')
        for status in ('editar', 'devolvida'):
            with self.subTest(status=status):
                response = self.client.post(self.url, {
                    **self.payload, 'status_only': 'true', 'sale_status': status,
                })
                self.assertEqual(response.status_code, 200, response.content)
                self.lead.refresh_from_db()
                self.assertEqual(self.lead.sale_status, status)

    def test_email_and_username_do_not_bypass_granular_permissions(self):
        for username, email in (
            ('gestor', 'leitor@example.com'),
            ('leitor-vendas', 'diego@proxia.local'),
            ('leitor-vendas', 'adm@proxia.local'),
        ):
            with self.subTest(username=username, email=email):
                self.user.username = username
                self.user.email = email
                self.user.save(update_fields=['username', 'email'])
                response = self.client.get(reverse('sales_list'))
                self.assertFalse(response.context['can_approve_sales'])
                self.assertFalse(response.context['can_edit_managers'])
                self.assertFalse(response.context['can_use_restricted_status'])
                self.assertNotContains(response, 'id="btnSalvarDados"')
                for url in (
                    self.url, '/sales/update-status/',
                    '/bff-internal/salesmanagement/vendas/update_status/',
                ):
                    self.assert_denied_without_changes(self.client.post(url, self.payload))

    def test_revoked_approval_is_not_restored_by_cached_user(self):
        self.grant('can_approve_sales')
        cached_user = User.getUser_by_id(self.user.pk)
        self.assertTrue(cached_user.has_perm('clients.can_approve_sales'))
        cache.set(f'user.{self.user.pk}', cached_user, timeout=None)
        self.user.user_permissions.remove(self.permission('can_approve_sales'))

        response = self.client.get(reverse('sales_list'))
        self.assertFalse(response.context['can_approve_sales'])
        self.assertNotContains(response, 'id="btnSalvarDados"')
        for url in (
            self.url, '/sales/update-status/',
            '/bff-internal/salesmanagement/vendas/update_status/',
            reverse('approve_sale'), reverse('delete_sale'),
        ):
            with self.subTest(endpoint=url):
                self.assert_denied_without_changes(
                    self.client.post(url, self.payload),
                )

    def test_status_endpoints_enforce_restricted_permission_and_allow_authorized_user(self):
        self.grant('can_approve_sales')
        urls = (
            '/sales/update-status/',
            '/bff-internal/salesmanagement/vendas/update_status/',
        )
        payload = {**self.payload, 'sale_status': 'devolvida', 'new_status': 'DEVOLVIDO'}
        for url in urls:
            with self.subTest(denied_endpoint=url):
                self.assert_denied_without_changes(self.client.post(url, payload))

        self.grant('can_use_restricted_status')
        for url in urls:
            with self.subTest(allowed_endpoint=url):
                response = self.client.post(url, payload)
                self.assertEqual(response.status_code, 200, response.content)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.sale_status, 'devolvida')
        status_record = SaleStatus.objects.get(sale=self.lead)
        self.assertEqual(status_record.status, 'DEVOLVIDO')
        self.assertEqual(status_record.updated_by_id, self.user.pk)

    def test_superuser_can_still_save(self):
        self.user.is_superuser = True
        self.user.save(update_fields=['is_superuser'])

        response = self.client.post(self.url, self.payload)

        self.assertEqual(response.status_code, 200, response.content)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.sale_status, 'distrato')
