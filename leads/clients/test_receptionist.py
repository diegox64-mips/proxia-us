from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.forms.models import model_to_dict
from rest_framework.authtoken.models import Token

from clients.models import Central, Company, User
from clients.admin import AdminUserForm


class ReceptionistProfileTests(TestCase):
    def setUp(self):
        cache.clear()
        self.central = Central.objects.create(
            name='Central Recepcionista',
            type='b2b',
            max_user=100,
        )
        self.company = Company.objects.create(
            central=self.central,
            name='Equipe Recepcionista',
            active=True,
            max_user=100,
        )
        self.manager = User.objects.create_user(
            username='gestor-recepcionista@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        self.manager.groups.add(Group.objects.create(name='clientes'))
        self.receiver_group, _ = Group.objects.get_or_create(name='recepcionistas')
        self.operator_group, _ = Group.objects.get_or_create(name='operadores')
        self.client.force_login(self.manager)

    def test_role_and_cached_role_change_when_group_is_added(self):
        receiver = User.objects.create_user(
            username='recepcionista@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        self.assertEqual(receiver.role, 'operadores')
        receiver.groups.add(self.receiver_group)
        self.assertEqual(User.getUser_by_id(receiver.pk).role, 'recepcionistas')
        receiver.groups.clear()
        self.assertEqual(User.getUser_by_id(receiver.pk).role, 'operadores')

    @patch('pages.views.active_user_mail.delay')
    def test_manager_can_create_receptionist_in_own_company(self, send_email):
        response = self.client.post('/api/internal/companies/', {
            'create_user': 'create_user',
            'full_name': 'Nova Recepcionista',
            'email': 'nova-recepcionista@example.test',
            'company': self.company.pk,
            'role': 'recepcionistas',
        })

        receiver = User.objects.get(username='nova-recepcionista@example.test')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(receiver.role, 'recepcionistas')
        self.assertEqual(receiver.company_id, self.company.pk)
        send_email.assert_called_once()

    def test_receptionist_cannot_be_changed_to_another_role_in_crm(self):
        receiver = User.objects.create_user(
            username='bloqueada@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        receiver.groups.add(self.receiver_group)

        response = self.client.post('/api/internal/companies/', {
            'edit_user': 'edit_user',
            'editUser': receiver.pk,
            'role': 'operadores',
            'full_name': 'Nome não deve ser salvo',
        })

        receiver.refresh_from_db()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(receiver.role, 'recepcionistas')
        self.assertNotEqual(receiver.full_name, 'Nome não deve ser salvo')

    def test_receptionist_details_can_be_edited_without_changing_profile(self):
        receiver = User.objects.create_user(
            username='dados@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        receiver.groups.add(self.receiver_group)

        response = self.client.post('/api/internal/companies/', {
            'edit_user': 'edit_user',
            'editUser': receiver.pk,
            'full_name': 'Dados atualizados',
        })

        receiver.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(receiver.role, 'recepcionistas')
        self.assertEqual(receiver.full_name, 'Dados atualizados')

    def test_group_edit_api_cannot_add_a_second_role_to_receptionist(self):
        receiver = User.objects.create_user(
            username='grupo-duplo@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        receiver.groups.add(self.receiver_group)

        response = self.client.post('/api/internal/companies/', {
            'edit_user': 'edit_user',
            'editUser': receiver.pk,
            'role': 'recepcionistas',
        })

        receiver.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(receiver.groups.values_list('name', flat=True)),
            ['recepcionistas'],
        )

    def test_admin_add_form_does_not_offer_receptionist_group(self):
        form = AdminUserForm()

        self.assertFalse(
            form.fields['groups'].queryset.filter(
                name='recepcionistas',
            ).exists(),
        )
        with self.assertRaises(ValidationError):
            form.fields['groups'].clean([self.receiver_group.pk])

    def test_admin_edit_form_allows_removing_receptionist_group(self):
        receiver = User.objects.create_user(
            username='admin-alteracao@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        receiver.groups.add(self.receiver_group)
        data = model_to_dict(receiver)
        data['groups'] = [self.operator_group.pk]
        data['user_permissions'] = []

        form = AdminUserForm(data=data, instance=receiver)

        self.assertTrue(form.fields['groups'].queryset.filter(
            name='recepcionistas',
        ).exists())
        self.assertTrue(form.is_valid(), form.errors)
        changed = form.save()
        self.assertEqual(
            list(changed.groups.values_list('name', flat=True)),
            ['operadores'],
        )

    def test_receptionist_cannot_receive_a_mobile_token(self):
        receiver = User.objects.create_user(
            username='sem-mobile@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
            is_active=True,
        )
        receiver.groups.add(self.receiver_group)

        response = self.client.post('/bff-mobile/v1/auth/', {
            'username': receiver.username,
            'password': 'senha-teste',
        })

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Token.objects.filter(user=receiver).exists())
