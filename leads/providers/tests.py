import datetime
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import Group
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from chats.models import Context
from clients.models import AutomaticDistributionUser, Central, Company, User
from distributions.models import (
    LeadTransferLog,
    ManualRouletteDistribution,
    ManualRoulettePriority,
)
import requests
from providers.models import FacebookProvider, ImportLeads
from providers.tasks import (
    CSV_DOWNLOAD_TIMEOUT,
    _download_csv_text,
    base_import_from_csv,
    import_leads_from_csv,
    process_fb_ads_leads,
)

STANDARD_CSV = (
    "nome;telefone;email;campanha;origem;descricao_1;descricao_2;descricao_3\n"
    "Lead Teste;11999999999;lead@example.com;Campanha A;CSV;;;\n"
)


class BaseCsvManualRouletteTests(TestCase):
    """Standard CSV import (basecsv) + manual roulette priorities."""

    def setUp(self):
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

    def _create_import(self, provider='fb_mkt'):
        return ImportLeads.objects.create(
            central=self.central,
            company=self.company,
            name='Import teste',
            csv='http://example.com/test.csv',
            file_type='basecsv',
            provider=provider,
            imported=False,
        )

    def _run_task(self):
        with patch('providers.tasks.requests.get') as mock_get, \
             patch('providers.tasks.webhook_dispatch') as mock_webhook, \
             patch('distributions.helper.send_push_notification') as mock_push:
            mock_get.return_value = SimpleNamespace(text=STANDARD_CSV, raise_for_status=lambda: None)
            base_import_from_csv()
            return mock_get, mock_webhook, mock_push

    def test_active_roulette_assigns_p1_operator(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        self._create_import(provider='fb_mkt')

        self._run_task()

        context = Context.objects.get(provider='fb_mkt', email='lead@example.com')
        self.assertEqual(context.company, self.company)
        self.assertEqual(context.responsible, self.operator)

        logs = LeadTransferLog.objects.filter(lead=context)
        self.assertEqual(logs.count(), 1)
        log = logs.get()
        self.assertEqual(log.transfer_type, 'operator')
        self.assertIsNone(log.from_user)
        self.assertEqual(log.to_user, self.operator)
        self.assertIsNone(log.performed_by)

        roulette.refresh_from_db()
        self.assertEqual(roulette.next_position, 2)
        self.assertTrue(ImportLeads.objects.get().imported)

    def test_stopped_roulette_keeps_sequential_fallback(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=False,
            activated_at=None,
        )
        self.company.on_duty = True
        self.company.save()
        self.operator.on_duty = True
        self.operator.save()
        AutomaticDistributionUser.objects.create(
            central=self.central,
            company=self.company,
        )
        self._create_import(provider='fb_mkt')

        self._run_task()

        context = Context.objects.get(provider='fb_mkt', email='lead@example.com')
        self.assertEqual(context.responsible, self.operator)
        self.assertFalse(LeadTransferLog.objects.filter(lead=context).exists())
        roulette.refresh_from_db()
        self.assertEqual(roulette.next_position, 1)

    def test_import_from_other_provider_uses_active_roulette(self):
        roulette = self._create_roulette(
            company=self.company,
            priority_1=self.operator,
            is_active=True,
            activated_at=timezone.now(),
        )
        self._create_import(provider='email')

        self._run_task()

        context = Context.objects.get(provider='email', email='lead@example.com')
        self.assertEqual(context.responsible, self.operator)
        roulette.refresh_from_db()
        self.assertEqual(roulette.next_position, 2)

    def test_meta_csv_imports_contact_already_present_from_another_source(self):
        Context.objects.create(
            central=self.central,
            company=self.company,
            provider='site',
            status='1',
            name='Lead existente',
            phone='11999999999',
            email='lead@example.com',
        )
        self._create_import(provider='fb_mkt')

        with patch('providers.tasks.requests.get') as mock_get, \
             patch('providers.tasks.distribution_orchestrator'), \
             patch('providers.tasks.webhook_dispatch'):
            mock_get.return_value = SimpleNamespace(
                text=STANDARD_CSV,
                raise_for_status=lambda: None,
            )
            base_import_from_csv()

        self.assertEqual(
            Context.objects.filter(
                central=self.central,
                company=self.company,
                phone='11999999999',
                email='lead@example.com',
            ).count(),
            2,
        )


class CsvDownloadTests(SimpleTestCase):
    @patch('providers.tasks.requests.get')
    def test_download_uses_timeout(self, mock_get):
        mock_get.return_value = MagicMock(text='conteudo')

        self.assertEqual(_download_csv_text('http://example.com/a.csv'), 'conteudo')
        mock_get.assert_called_once_with('http://example.com/a.csv', timeout=CSV_DOWNLOAD_TIMEOUT)

    @patch('providers.tasks.requests.get')
    def test_download_fails_on_http_error(self, mock_get):
        response = MagicMock(text='<html>404</html>')
        response.raise_for_status.side_effect = requests.HTTPError('404')
        mock_get.return_value = response

        with self.assertRaises(requests.HTTPError):
            _download_csv_text('http://example.com/a.csv')


class CsvImportFailureIsolationTests(TestCase):
    """Um arquivo que não baixa não pode impedir os demais nem derrubar a task."""

    def setUp(self):
        self.central = Central.objects.create(name='Central teste')
        self.company = Company.objects.create(central=self.central, name='Company teste', active=True)

    def _import(self, url, file_type='basecsv'):
        return ImportLeads.objects.create(
            central=self.central, company=self.company, name=url, csv=url,
            file_type=file_type, provider='fb_mkt', imported=False,
        )

    @staticmethod
    def _fake_get(url, timeout=None):
        if 'ruim' in url:
            raise requests.Timeout('sem resposta')
        return SimpleNamespace(text=STANDARD_CSV, raise_for_status=lambda: None)

    def test_base_import_continues_after_failed_download(self):
        bad = self._import('http://example.com/ruim.csv')
        good = self._import('http://example.com/bom.csv')

        with patch('providers.tasks.requests.get', side_effect=self._fake_get), \
             patch('providers.tasks.webhook_dispatch'), \
             patch('distributions.helper.send_push_notification'):
            base_import_from_csv()  # não levanta

        bad.refresh_from_db()
        good.refresh_from_db()
        self.assertFalse(bad.imported)
        self.assertTrue(good.imported)
        self.assertTrue(Context.objects.filter(email='lead@example.com').exists())

    def test_base_import_logs_failure(self):
        self._import('http://example.com/ruim.csv')

        with patch('providers.tasks.requests.get', side_effect=self._fake_get), \
             self.assertLogs('providers.tasks', level='ERROR') as logs:
            base_import_from_csv()

        self.assertIn('base_import_from_csv', logs.output[0])

    def test_facebook_csv_import_survives_failed_download(self):
        bad = self._import('http://example.com/ruim.csv', file_type='fbcsv')

        with patch('providers.tasks.requests.get', side_effect=self._fake_get):
            import_leads_from_csv()  # não levanta

        bad.refresh_from_db()
        self.assertFalse(bad.imported)


class ProcessFbAdsLeadsTests(TestCase):
    PAYLOAD = json.dumps({
        'entry': [{'changes': [{'value': {'page_id': '123', 'leadgen_id': '999', 'form_id': '55'}}]}],
    })
    GRAPH_LEAD = {
        'id': '999',
        'campaign_name': 'Campanha Meta',
        'field_data': [
            {'name': 'full_name', 'values': ['Maria Souza']},
            {'name': 'email', 'values': ['maria@example.com']},
            {'name': 'phone_number', 'values': ['+5511999990000']},
        ],
    }

    def setUp(self):
        self.central = Central.objects.create(name='Central teste')
        self.company = Company.objects.create(central=self.central, name='Company teste', active=True)
        FacebookProvider.objects.create(
            central=self.central, company=self.company, token='tok', page_token='ptok', page_id='123',
        )

    def _graph(self, status=200, body=None):
        response = MagicMock(status_code=status, text='corpo')
        response.json.return_value = body if body is not None else self.GRAPH_LEAD
        return response

    def _leads(self):
        return Context.objects.filter(provider='fb_mkt', source='999')

    def test_creates_and_distributes_lead(self):
        with patch('providers.tasks.requests.get', return_value=self._graph()), \
             patch('providers.tasks.distribution_orchestrator') as orchestrator, \
             patch('providers.tasks.webhook_dispatch') as webhook:
            process_fb_ads_leads(self.PAYLOAD)

        lead = self._leads().get()
        self.assertEqual(lead.name, 'Maria Souza')
        self.assertEqual(lead.phone, '11999990000')
        self.assertEqual(lead.status, '1')
        orchestrator.assert_called_once()
        webhook.assert_called_once_with(lead)

    def test_repeated_meta_id_creates_another_lead(self):
        with patch('providers.tasks.requests.get', return_value=self._graph()), \
             patch('providers.tasks.distribution_orchestrator') as orchestrator, \
             patch('providers.tasks.webhook_dispatch') as webhook:
            process_fb_ads_leads(self.PAYLOAD)
            process_fb_ads_leads(self.PAYLOAD)

        self.assertEqual(self._leads().count(), 2)
        self.assertEqual(orchestrator.call_count, 2)
        self.assertEqual(webhook.call_count, 2)

    def test_meta_error_reraises_for_autoretry_and_leaves_no_empty_lead(self):
        with patch('providers.tasks.requests.get', return_value=self._graph(status=500)):
            with self.assertRaises(ValueError):
                process_fb_ads_leads(self.PAYLOAD)

        self.assertFalse(self._leads().exists())

    def test_lead_is_created_on_a_later_attempt_after_meta_failure(self):
        with patch('providers.tasks.requests.get', return_value=self._graph(status=500)):
            with self.assertRaises(ValueError):
                process_fb_ads_leads(self.PAYLOAD)

        with patch('providers.tasks.requests.get', return_value=self._graph()), \
             patch('providers.tasks.distribution_orchestrator'), \
             patch('providers.tasks.webhook_dispatch'):
            process_fb_ads_leads(self.PAYLOAD)

        self.assertEqual(self._leads().count(), 1)

    def test_failure_after_save_keeps_lead_and_does_not_retry(self):
        with patch('providers.tasks.requests.get', return_value=self._graph()), \
             patch('providers.tasks.distribution_orchestrator', side_effect=RuntimeError('falhou')), \
             patch('providers.tasks.webhook_dispatch'), \
             self.assertLogs('providers.tasks', level='ERROR'):
            process_fb_ads_leads(self.PAYLOAD)  # não levanta: não deve reenfileirar

        lead = self._leads().get()
        self.assertEqual(lead.name, 'Maria Souza')

    def test_unknown_page_is_ignored(self):
        payload = self.PAYLOAD.replace('"123"', '"000"')
        with patch('providers.tasks.requests.get') as mock_get:
            process_fb_ads_leads(payload)

        mock_get.assert_not_called()
        self.assertFalse(self._leads().exists())
