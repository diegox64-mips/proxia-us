from datetime import datetime, timedelta

from django.test import TestCase
from django.utils import timezone

from chats.duplicate_lead import find_active_duplicate_lead, normalize_phone, register_duplicate_entry_log
from chats.models import Condition, Context, ContextHistory
from clients.models import Central, Company


class NormalizePhoneTests(TestCase):
    def test_normalizes_nanp_country_code_and_formatting(self):
        self.assertEqual(normalize_phone("+1 (212) 555-0199"), "2125550199")

    def test_preserves_non_nanp_country_code(self):
        self.assertEqual(normalize_phone("+55 (11) 99999-9999"), "5511999999999")

    def test_returns_none_for_empty(self):
        self.assertIsNone(normalize_phone(""))
        self.assertIsNone(normalize_phone(None))

    def test_accepts_numeric_phone_values(self):
        self.assertEqual(normalize_phone(2125550199), "2125550199")


class FindActiveDuplicateLeadTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Central Teste')
        self.company = Company.objects.create(central=self.central, name='Equipe A', active=True)
        self.other_company = Company.objects.create(central=self.central, name='Equipe B', active=True)

    def test_finds_active_lead_same_company(self):
        lead = Context.objects.create(central=self.central, company=self.company, provider='site', phone='2125550199')
        found = find_active_duplicate_lead(self.company, '+1 (212) 555-0199')
        self.assertEqual(found.pk, lead.pk)

    def test_finds_duplicate_by_email_case_insensitively(self):
        lead = Context.objects.create(
            central=self.central, company=self.company, provider='site',
            email=' Maria@Example.com ',
        )
        found = find_active_duplicate_lead(self.company, email='maria@example.com')
        self.assertEqual(found.pk, lead.pk)

    def test_phone_or_email_can_match_independently(self):
        lead = Context.objects.create(
            central=self.central, company=self.company, provider='site',
            phone='11999999999', email='maria@example.com',
        )
        self.assertEqual(
            find_active_duplicate_lead(self.company, '11999999999', 'other@example.com').pk,
            lead.pk,
        )
        self.assertEqual(
            find_active_duplicate_lead(self.company, 'other', 'maria@example.com').pk,
            lead.pk,
        )

    def test_duplicate_filter_can_be_disabled_per_central(self):
        Context.objects.create(
            central=self.central, company=self.company, provider='site',
            phone='11999999999', email='maria@example.com',
        )
        Central.objects.filter(pk=self.central.pk).update(
            duplicate_lead_filter_enabled=False,
        )
        self.assertIsNone(
            find_active_duplicate_lead(self.company, '11999999999', 'maria@example.com')
        )

    def test_meta_entry_is_exempt(self):
        Context.objects.create(
            central=self.central, company=self.company, provider='site',
            phone='11999999999',
        )
        self.assertIsNone(
            find_active_duplicate_lead(
                self.company, '11999999999', is_meta_ads=True,
            )
        )

    def test_ignores_lead_from_other_company_same_central(self):
        Context.objects.create(central=self.central, company=self.other_company, provider='site', phone='11999999999')
        found = find_active_duplicate_lead(self.company, '11999999999')
        self.assertIsNone(found)

    def test_returns_none_when_company_is_none(self):
        Context.objects.create(central=self.central, company=self.company, provider='site', phone='11999999999')
        found = find_active_duplicate_lead(None, '11999999999')
        self.assertIsNone(found)

    def test_ignores_lead_that_reached_end_of_funnel(self):
        end_condition = Condition.objects.create(name='Comprou', flow='end', status=True)
        Context.objects.create(
            central=self.central, company=self.company, provider='site', phone='11999999999',
            end_condition=end_condition,
        )
        found = find_active_duplicate_lead(self.company, '11999999999')
        self.assertIsNone(found)

    def test_ignores_lead_outside_time_window(self):
        lead = Context.objects.create(central=self.central, company=self.company, provider='site', phone='11999999999')
        old_date = timezone.now() - timedelta(days=200)
        Context.objects.filter(pk=lead.pk).update(created_date=old_date)
        found = find_active_duplicate_lead(self.company, '11999999999')
        self.assertIsNone(found)

    def test_register_duplicate_entry_log_creates_history(self):
        lead = Context.objects.create(central=self.central, company=self.company, provider='site', phone='11999999999')
        register_duplicate_entry_log(lead, "OLX")
        history = ContextHistory.objects.filter(lead=lead, field="Sinal de Interesse").first()
        self.assertIsNotNone(history)
        self.assertIn("OLX", history.change)
