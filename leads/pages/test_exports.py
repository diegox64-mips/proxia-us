import datetime
import os
from unittest.mock import MagicMock, patch

import xlwt
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from chats.models import Context, ContextHistory, LeadSchedule
from clients.models import Central, Company, User
from pages import tasks


class XlsHelpersTests(TestCase):
    COLUMNS = [('A', 1000), ('B', 1000)]

    def test_rolls_over_to_new_sheet_at_row_limit(self):
        wb = xlwt.Workbook(encoding='utf-8')
        with patch('pages.tasks.XLS_MAX_ROWS', 3):  # cabeçalho + 2 linhas por aba
            tasks._write_xls_rows(wb, 'Todo', self.COLUMNS, ([i, i] for i in range(5)))

        self.assertEqual([wb.get_sheet(i).name for i in range(3)], ['Todo', 'Todo 2', 'Todo 3'])
        self.assertEqual([len(wb.get_sheet(i).get_rows()) for i in range(3)], [3, 3, 2])
        with self.assertRaises(IndexError):
            wb.get_sheet(3)

    def test_empty_export_still_has_header_sheet(self):
        wb = xlwt.Workbook(encoding='utf-8')
        tasks._write_xls_rows(wb, 'Todo', self.COLUMNS, iter([]))

        self.assertEqual(wb.get_sheet(0).name, 'Todo')
        self.assertEqual(len(wb.get_sheet(0).get_rows()), 1)

    def test_save_and_upload_removes_temp_file(self):
        seen = {}

        class FakeS3:
            def upload(self, path, mime):
                seen['path'] = path
                seen['existed'] = os.path.exists(path)
                seen['mime'] = mime
                return 'https://s3.example.com/arquivo.xls'

        wb = xlwt.Workbook(encoding='utf-8')
        wb.add_sheet('Todo')
        with patch('pages.tasks.S3Helper', FakeS3):
            url = tasks._save_xls_and_upload(wb)

        self.assertEqual(url, 'https://s3.example.com/arquivo.xls')
        self.assertTrue(seen['existed'])
        self.assertEqual(seen['mime'], 'xls')
        self.assertFalse(os.path.exists(seen['path']))
        self.assertFalse(os.path.exists(os.path.dirname(seen['path'])))


class ExportTestBase(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Central teste')
        self.company = Company.objects.create(central=self.central, name='Equipe A', active=True)
        self.groups = {name: Group.objects.create(name=name) for name in ('centrais', 'clientes', 'vendas')}

    def make_user(self, username, group=None):
        user = User.objects.create_user(
            username=username, password='x', first_name=username.split('@')[0],
            central=self.central, company=self.company,
        )
        if group:
            user.groups.add(self.groups[group])
        cache.delete(f"user.role.{user.pk}")  # role é cacheado por pk entre execuções
        return user

    def make_lead(self, **kwargs):
        defaults = dict(central=self.central, company=self.company, provider='fb_mkt',
                        name='Lead', phone='11999990000', email='l@example.com')
        defaults.update(kwargs)
        return Context.objects.create(**defaults)

    @staticmethod
    def payload(user, **extra):
        import json
        data = {'user': user.pk, 'email': 'dest@example.com',
                'range_from': '01/01/2020 00:00', 'range_to': '31/12/2099 23:59'}
        data.update(extra)
        return json.dumps(data)


class ObservationsTests(ExportTestBase):
    def test_groups_observations_per_lead_newest_first(self):
        lead = self.make_lead()
        other = self.make_lead(name='Outro')
        old = ContextHistory.objects.create(lead=lead, field='Obs.', change='Adicionou: primeira')
        new = ContextHistory.objects.create(lead=lead, field='Obs.', change='Adicionou: segunda')
        ContextHistory.objects.filter(pk=old.pk).update(created_date=timezone.now() - datetime.timedelta(days=1))
        ContextHistory.objects.create(lead=lead, field='Status', change='ignorado')

        result = tasks._observations_by_lead([lead.pk, other.pk])

        self.assertEqual(result, {lead.pk: '; segunda; primeira'})

    def test_null_change_does_not_break_export(self):
        lead = self.make_lead()
        ContextHistory.objects.create(lead=lead, field='Obs.', change=None)

        self.assertEqual(tasks._observations_by_lead([lead.pk]), {lead.pk: '; '})


class ExportReportsTests(ExportTestBase):
    def test_rows_have_expected_content(self):
        lead = self.make_lead(provider='site', campaign='Camp X')
        ContextHistory.objects.create(lead=lead, field='Obs.', change='Adicionou: ligar amanhã')

        rows = list(tasks._report_rows(Context.objects.select_related(
            'central', 'company', 'condition', 'responsible')))

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row[0], 'Central teste')
        self.assertEqual(row[1], 'Equipe A')
        self.assertEqual(row[2], 'Site')
        self.assertEqual(row[5], 'Camp X')
        self.assertEqual(row[13], '; ligar amanhã')

    def test_query_count_does_not_grow_with_number_of_leads(self):
        """Regressão do N+1: antes havia uma consulta de ContextHistory por lead."""
        def count_queries(n):
            Context.objects.all().delete()
            for i in range(n):
                lead = self.make_lead(name=f'Lead {i}')
                ContextHistory.objects.create(lead=lead, field='Obs.', change='Adicionou: x')
            qs = Context.objects.select_related('central', 'company', 'condition', 'responsible')
            with CaptureQueriesContext(connection) as ctx:
                list(tasks._report_rows(qs))
            return len(ctx)

        self.assertEqual(count_queries(2), count_queries(12))

    def _run(self, user, **extra):
        with patch('pages.tasks._save_xls_and_upload', return_value='https://s3/x.xls') as upload, \
             patch('pages.tasks.SESHelper') as ses:
            tasks.export_reports(self.payload(user, **extra))
        return upload, ses

    def test_central_user_exports_and_emails(self):
        user = self.make_user('central@example.com', 'centrais')
        self.make_lead()

        upload, ses = self._run(user)

        upload.assert_called_once()
        ses.return_value.export.assert_called_once_with('central', 'dest@example.com', 'https://s3/x.xls', 'leads')

    def test_role_without_export_rule_exports_empty_sheet(self):
        """Regressão: perfis como vendas davam UnboundLocalError('queryset')."""
        user = self.make_user('vendas@example.com', 'vendas')
        self.make_lead()

        with self.assertLogs('pages.tasks', level='WARNING'):
            upload, ses = self._run(user)

        wb = upload.call_args.args[0]
        self.assertEqual(len(wb.get_sheet(0).get_rows()), 1)  # só o cabeçalho
        ses.return_value.export.assert_called_once()


class ExportScheduleTests(ExportTestBase):
    def test_rows_have_expected_content(self):
        lead = self.make_lead(name='Maria', phone='11888880000')
        LeadSchedule.objects.create(central=self.central, company=self.company, lead=lead,
                                    publish_at=timezone.now(), finished=True, schedule_type='return_call')

        rows = list(tasks._schedule_rows(LeadSchedule.objects.select_related(
            'central', 'company', 'lead', 'lead__responsible')))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], 'Central teste')
        self.assertEqual(rows[0][2], 'Maria')
        self.assertEqual(rows[0][3], 'Sem nome')   # lead sem responsável
        self.assertEqual(rows[0][7], 'Sim')
        self.assertEqual(rows[0][8], 'Retorno de Ligação')

    def test_user_without_client_or_central_profile_exports_empty_sheet(self):
        """Regressão: operadores davam UnboundLocalError('queryset')."""
        user = self.make_user('op@example.com')
        lead = self.make_lead()
        LeadSchedule.objects.create(central=self.central, company=self.company, lead=lead,
                                    publish_at=timezone.now())

        with patch('pages.tasks._save_xls_and_upload', return_value='https://s3/x.xls') as upload, \
             patch('pages.tasks.SESHelper') as ses, \
             self.assertLogs('pages.tasks', level='WARNING'):
            tasks.export_schedule(self.payload(user))

        self.assertEqual(len(upload.call_args.args[0].get_sheet(0).get_rows()), 1)
        ses.return_value.export.assert_called_once_with('op', 'dest@example.com', 'https://s3/x.xls', 'agendamentos')
