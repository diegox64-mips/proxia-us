from unittest.mock import patch

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import reverse

from chats.models import Context
from clients.models import Central, Company, User
from distributions.lead_deletion_export import (
    build_lead_deletion_xls,
    deletion_export_rows,
)
from distributions.models import LeadDeletionLog


class LeadDeletionLogTests(TestCase):
    def setUp(self):
        cache.clear()
        self.central = Central.objects.create(name='Central teste')
        self.other_central = Central.objects.create(name='Outra central')
        self.company = Company.objects.create(
            central=self.central, name='Equipe A', active=True,
        )
        self.other_company = Company.objects.create(
            central=self.central, name='Equipe B', active=True,
        )
        self.foreign_company = Company.objects.create(
            central=self.other_central, name='Equipe externa', active=True,
        )
        self.groups = {
            name: Group.objects.create(name=name)
            for name in ('centrais', 'clientes', 'operadores')
        }
        self.manager = self.create_user(
            'gestor@example.com', 'Maria Gestora', 'clientes',
        )
        self.operator = self.create_user(
            'corretor@example.com', 'João Corretor', 'operadores',
        )

    def tearDown(self):
        cache.clear()

    def create_user(self, username, first_name, group, company=None, **kwargs):
        user = User.objects.create_user(
            username=username,
            password='senha-teste',
            first_name=first_name,
            central=self.central,
            company=company if company is not None else self.company,
            **kwargs,
        )
        user.groups.add(self.groups[group])
        cache.delete(f'user.role.{user.pk}')
        return user

    def create_lead(self, company=None, **kwargs):
        defaults = {
            'central': self.central,
            'company': company if company is not None else self.company,
            'provider': 'fb_mkt',
            'status': '1',
            'name': 'Lead teste',
            'phone': '11999990000',
            'email': 'lead@example.com',
            'responsible': self.operator,
        }
        defaults.update(kwargs)
        return Context.objects.create(**defaults)

    def test_chat_delete_creates_audit_log_with_actor_and_lead_snapshot(self):
        lead = self.create_lead(name='Lead individual', phone='11988880000')
        self.client.force_login(self.manager)

        with patch('pages.views.CloudWatchLogs'):
            response = self.client.post(f'/chat/{lead.pk}/?delete=true')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Context.objects.filter(pk=lead.pk).exists())
        log = LeadDeletionLog.objects.get()
        self.assertEqual(log.source, 'chat')
        self.assertEqual(log.lead_id_snapshot, lead.pk)
        self.assertIsNone(log.lead)
        self.assertEqual(log.lead_name, 'Lead individual')
        self.assertEqual(log.phone, '11988880000')
        self.assertEqual(log.email, 'lead@example.com')
        self.assertEqual(log.central, self.central)
        self.assertEqual(log.central_name, 'Central teste')
        self.assertEqual(log.company, self.company)
        self.assertEqual(log.company_name, 'Equipe A')
        self.assertEqual(log.responsible, self.operator)
        self.assertEqual(log.responsible_name, 'João Corretor')
        self.assertEqual(log.deleted_by, self.manager)
        self.assertEqual(log.deleted_by_name, 'Maria Gestora')
        self.assertEqual(log.deleted_by_username, 'gestor@example.com')
        self.assertIsNotNone(log.created_date)

    def test_bulk_delete_logs_only_leads_inside_user_central(self):
        allowed = self.create_lead(name='Lead da central')
        foreign = self.create_lead(
            company=self.foreign_company,
            central=self.other_central,
            name='Lead externo',
            responsible=None,
        )
        central_user = self.create_user(
            'central@example.com', 'Carla Central', 'centrais', company=None,
        )
        central_user.company = None
        central_user.save(update_fields=['company'])
        self.client.force_login(central_user)

        response = self.client.post('/leads/transfer/', {
            'contexts[]': [str(allowed.pk), str(foreign.pk)],
            'type': 'excludeAll',
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Context.objects.filter(pk=allowed.pk).exists())
        self.assertTrue(Context.objects.filter(pk=foreign.pk).exists())
        log = LeadDeletionLog.objects.get()
        self.assertEqual(log.lead_id_snapshot, allowed.pk)
        self.assertEqual(log.source, 'bulk')
        self.assertEqual(log.deleted_by, central_user)
        self.assertEqual(log.central, self.central)

    def test_admin_delete_creates_log_and_resolves_platform_actor(self):
        lead = self.create_lead(name='Lead excluído no admin', source='Facebook')
        admin_user = User.objects.create_user(
            username='admin-delete@example.com',
            password='senha-teste',
            first_name='Admin Geral',
            central=self.central,
            company=self.company,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)

        with override_settings(DEBUG=True, ALLOWED_HOSTS=['localhost']):
            response = self.client.post(
                reverse('admin:chats_context_delete', args=[lead.pk]),
                {'post': 'yes'},
                HTTP_HOST='localhost',
            )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Context.objects.filter(pk=lead.pk).exists())
        log = LeadDeletionLog.objects.get()
        self.assertEqual(log.source, 'admin')
        self.assertEqual(log.deleted_by, admin_user)
        self.assertEqual(log.deleted_by_name, 'Admin Geral')
        self.assertEqual(log.deleted_by_username, 'admin-delete@example.com')

    def test_export_rows_and_xls_response_contain_audit_snapshot(self):
        lead = self.create_lead(name='Lead exportado')
        self.client.force_login(self.manager)
        with patch('pages.views.CloudWatchLogs'):
            self.client.post(f'/chat/{lead.pk}/?delete=true')

        row = next(deletion_export_rows(LeadDeletionLog.objects.all()))
        response = build_lead_deletion_xls(LeadDeletionLog.objects.all())

        self.assertEqual(row[1], 'Central teste')
        self.assertEqual(row[2], 'Equipe A')
        self.assertEqual(row[3], 'Lead exportado')
        self.assertEqual(row[6], 'João Corretor')
        self.assertEqual(row[7], 'Maria Gestora')
        self.assertEqual(row[8], 'gestor@example.com')
        self.assertEqual(row[9], 'Tela do lead')
        self.assertEqual(row[10], lead.pk)
        self.assertEqual(response['Content-Type'], 'application/vnd.ms-excel')
        self.assertEqual(
            response['Content-Disposition'],
            'attachment; filename="exclusoes-leads.xls"',
        )
        self.assertTrue(response.content.startswith(bytes.fromhex('D0CF11E0A1B11AE1')))

    def test_admin_list_is_scoped_to_user_central(self):
        LeadDeletionLog.objects.create(
            central=self.central,
            company=self.company,
            lead_id_snapshot=101,
            central_name='Central teste',
            company_name='Equipe A',
            lead_name='Lead visível',
            source='bulk',
        )
        LeadDeletionLog.objects.create(
            central=self.other_central,
            company=self.foreign_company,
            lead_id_snapshot=102,
            central_name='Outra central',
            company_name='Equipe externa',
            lead_name='Lead oculto',
            source='bulk',
        )
        staff = self.create_user(
            'admin-central@example.com', 'Admin Central', 'centrais',
            company=None, is_staff=True,
        )
        staff.company = None
        staff.save(update_fields=['company'])
        content_type = ContentType.objects.get_for_model(LeadDeletionLog)
        permission = Permission.objects.get(
            content_type=content_type,
            codename='view_leaddeletionlog',
        )
        staff.user_permissions.add(permission)
        cache.delete(f'user.role.{staff.pk}')
        self.client.force_login(staff)

        with override_settings(DEBUG=True, ALLOWED_HOSTS=['localhost']):
            response = self.client.get(
                reverse('admin:distributions_leaddeletionlog_changelist'),
                {'q': '101'},
                HTTP_HOST='localhost',
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Lead visível')
        self.assertNotContains(response, 'Lead oculto')

    def test_admin_export_respects_changelist_filters(self):
        LeadDeletionLog.objects.create(
            central=self.central,
            company=self.company,
            lead_id_snapshot=101,
            central_name='Central teste',
            company_name='Equipe A',
            lead_name='Lead visível',
            source='bulk',
        )
        LeadDeletionLog.objects.create(
            central=self.other_central,
            company=self.foreign_company,
            lead_id_snapshot=102,
            central_name='Outra central',
            company_name='Equipe externa',
            lead_name='Lead filtrado',
            source='bulk',
        )
        admin_user = User.objects.create_user(
            username='super-filter@example.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)
        captured = []

        def export(queryset):
            captured.extend(queryset.values_list('lead_id_snapshot', flat=True))
            return HttpResponse('export')

        with patch('distributions.admin.build_lead_deletion_xls', side_effect=export):
            with override_settings(DEBUG=True, ALLOWED_HOSTS=['localhost']):
                response = self.client.get(
                    reverse('admin:distributions_leaddeletionlog_export'),
                    {'central__id__exact': self.central.pk},
                    HTTP_HOST='localhost',
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured, [101])

    def test_admin_export_is_available_to_authorized_user(self):
        admin_user = User.objects.create_user(
            username='super@example.com',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)

        with override_settings(DEBUG=True, ALLOWED_HOSTS=['localhost']):
            response = self.client.get(
                reverse('admin:distributions_leaddeletionlog_export'),
                HTTP_HOST='localhost',
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/vnd.ms-excel')
