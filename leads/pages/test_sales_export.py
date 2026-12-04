from datetime import datetime
import re
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from chats.models import Context
from clients.models import Central, Company, User
from pages.sales_export import build_sales_xls_response
from salesmanagement.models import Block, Contract, Empreendimento, Proposal, Reservation, Unit


@override_settings(CACHES={
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
})
class SalesExportViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.central = Central.objects.create(name="Central XLS", type="b2b")
        self.company = Company.objects.create(central=self.central, name="Equipe XLS")
        self.user = User.objects.create_superuser(
            username="exportador", email="exportador@example.com", password="senha-teste",
            first_name="Exportador", central=self.central, company=self.company,
        )
        self.user.groups.add(Group.objects.get_or_create(name="centrais")[0])
        self.client.force_login(self.user)
        self.development = Empreendimento.objects.create(
            central=self.central, name="Empreendimento XLS", social_reason="Teste",
            address="Rua Teste", address_number="1", neighborhood="Centro",
            city="São Paulo", state="SP"
        )
        block = Block.objects.create(empreendimento=self.development, name="Bloco A")
        unit = Unit.objects.create(
            empreendimento=self.development, block=block, name="Apartamento",
            number=24, floor="2", total_area=50, price=300000,
        )
        self.lead = Context.objects.create(
            central=self.central, company=self.company, responsible=self.user,
            provider="teste", status="2", name="Cliente XLS",
            date_of_sale=datetime(2026, 9, 15), selling_price=300000,
            sale_status="em_analise", sale_commission_percent=5,
            sale_commission_value=15000,
        )
        reservation = Reservation.objects.create(lead=self.lead, unit=unit)
        proposal = Proposal.objects.create(reservation=reservation, valor_total_venda=300000)
        self.contract = Contract.objects.create(proposal=proposal, status="signed")
        self.url = reverse("sales_list")

    def export_params(self, **overrides):
        return {
            "export": "xls",
            "mes": "2026-09",
            "empreendimento": str(self.development.pk),
            **overrides,
        }

    def test_approver_downloads_xls_for_selected_filters(self):
        with patch(
            "pages.views.build_sales_xls_response",
            wraps=build_sales_xls_response,
        ) as build_response:
            response = self.client.get(self.url, self.export_params())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/vnd.ms-excel")
        self.assertIn(".xls", response["Content-Disposition"])
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertTrue(response.content.startswith(bytes.fromhex("D0CF11E0A1B11AE1")))
        sales = build_response.call_args.args[0]
        self.assertEqual(len(sales), 1)
        self.assertEqual(sales[0]["lead_id"], self.lead.pk)

    def test_export_without_month_or_development_downloads_the_full_visible_list(self):
        with patch(
            "pages.views.build_sales_xls_response",
            wraps=build_sales_xls_response,
        ) as build_response:
            response = self.client.get(self.url, {"export": "xls"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("vendas_todos_empreendimento_todos.xls", response["Content-Disposition"])
        sales = build_response.call_args.args[0]
        self.assertEqual([sale["lead_id"] for sale in sales], [self.lead.pk])

    def test_export_accepts_month_or_development_independently(self):
        for params in (
            {"export": "xls", "mes": "2026-09"},
            {"export": "xls", "empreendimento": str(self.development.pk)},
        ):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 200)

    def test_export_reuses_status_and_month_filtered_sales(self):
        with patch(
            "pages.views.build_sales_xls_response",
            wraps=build_sales_xls_response,
        ) as build_response:
            response = self.client.get(self.url, self.export_params(status="aprovada"))

        self.assertEqual(response.status_code, 200)
        sales = build_response.call_args.args[0]
        self.assertEqual(sales, [])

    def test_export_rejects_missing_or_invalid_filters(self):
        invalid_params = (
            {"export": "xls", "mes": "invalid"},
            self.export_params(mes="2026-13"),
            self.export_params(empreendimento="-1"),
            self.export_params(empreendimento="9999999999999999999"),
        )
        for params in invalid_params:
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 400)

    def test_export_rejects_lists_above_the_safe_row_limit(self):
        with patch("pages.views.MAX_XLS_SALES", 0):
            response = self.client.get(self.url, {"export": "xls"})

        self.assertEqual(response.status_code, 413)
        self.assertContains(
            response,
            "Aplique filtros de mes, empreendimento ou status.",
            status_code=413,
        )

    def test_export_rejects_unknown_or_out_of_scope_development(self):
        response = self.client.get(self.url, self.export_params(empreendimento="999999"))
        self.assertEqual(response.status_code, 404)

    def test_export_requires_approval_permission(self):
        reader = User.objects.create_user(
            username="leitor-xls", email="leitor-xls@example.com", password="senha-teste",
            central=self.central, company=self.company,
        )
        reader.groups.add(Group.objects.get_or_create(name="centrais")[0])
        self.client.force_login(reader)

        response = self.client.get(self.url, self.export_params())

        self.assertEqual(response.status_code, 403)

    def test_button_is_hidden_without_permission_and_available_without_filters(self):
        reader = User.objects.create_user(
            username="leitor-xls-ui", email="leitor-xls-ui@example.com", password="senha-teste",
            central=self.central, company=self.company,
        )
        reader.groups.add(Group.objects.get_or_create(name="centrais")[0])
        self.client.force_login(reader)
        response = self.client.get(self.url)
        self.assertNotContains(response, 'id="btnExportSales"')

        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, 'id="btnExportSales"')
        self.assertRegex(
            response.content.decode(),
            r'<button\b(?=[^>]*id="btnExportSales")(?![^>]*\bdisabled\b)[^>]*>',
        )
        self.assertContains(response, '<form id="salesFilters" method="GET" action="/sales/">')
        self.assertContains(response, "<span>Baixar XLS</span>")
        self.assertContains(response, 'class="glyphicon glyphicon-floppy-disk"')
        self.assertNotContains(response, 'id="salesExportHint"')

    def test_button_is_enabled_when_month_and_development_are_selected(self):
        response = self.client.get(self.url, {
            "mes": "2026-09",
            "empreendimento": str(self.development.pk),
        })

        html = response.content.decode()
        self.assertIn('id="btnExportSales"', html)
        self.assertLess(html.index("Filtrar por Mês:"), html.index('id="btnExportSales"'))

    def test_clear_filters_uses_blue_outline_and_inline_broom_icon(self):
        response = self.client.get(self.url, {"mes": "2026-09"})

        self.assertContains(response, 'class="btn btn-sm btn-clear-filters"')
        self.assertContains(response, "<svg width=\"16\" height=\"16\"")
        self.assertContains(response, '<path d="M16.5 3.5 8.2 14.1"')
        self.assertNotContains(response, 'class="fa fa-refresh"')
