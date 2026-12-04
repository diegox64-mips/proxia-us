from datetime import timedelta
from uuid import uuid4

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from clients.models import Central, Company, User

from .models import (
    Context,
    ContextHistory,
    LeadSchedule,
    VisitBookingCredit,
    VisitBookingEvent,
)
from .services import VIEW_LOG_CHANGE, VIEW_LOG_FIELD, mark_lead_as_viewed
from .visit_booking import BookingConflict, save_schedule


class LeadViewHistoryTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Central teste', type='b2b')
        self.user = User.objects.create_user(
            username='operador@teste.com',
            password='senha-teste',
            first_name='Operador Teste',
            central=self.central,
        )
        self.other_user = User.objects.create_user(
            username='outro@teste.com',
            password='senha-teste',
            first_name='Outro Operador',
            central=self.central,
        )
        self.lead = Context.objects.create(
            central=self.central,
            provider='teste',
            status='1',
            responsible=self.user,
            name='Lead 123',
        )

    def test_first_view_changes_status_and_creates_history(self):
        mark_lead_as_viewed(self.lead.pk, self.user)

        self.lead.refresh_from_db()
        history = ContextHistory.objects.get(lead=self.lead, field=VIEW_LOG_FIELD)

        self.assertEqual(self.lead.status, '2')
        self.assertEqual(history.change, VIEW_LOG_CHANGE)
        self.assertEqual(history.responsible, self.user.first_name)
        self.assertIsNotNone(history.created_date)

    def test_repeated_view_does_not_create_duplicate_history(self):
        mark_lead_as_viewed(self.lead.pk, self.user)
        mark_lead_as_viewed(self.lead.pk, self.other_user)

        self.assertEqual(
            ContextHistory.objects.filter(
                lead=self.lead,
                field=VIEW_LOG_FIELD,
                change=VIEW_LOG_CHANGE,
            ).count(),
            1,
        )
        history = ContextHistory.objects.get(lead=self.lead, field=VIEW_LOG_FIELD)
        self.assertEqual(history.responsible, self.user.first_name)

    def test_lead_already_viewed_does_not_create_view_history(self):
        self.lead.status = '2'
        self.lead.save(update_fields=['status'])

        mark_lead_as_viewed(self.lead.pk, self.user)

        self.assertFalse(
            ContextHistory.objects.filter(
                lead=self.lead,
                field=VIEW_LOG_FIELD,
            ).exists()
        )

    def test_mobile_details_marks_first_view_and_returns_history(self):
        token = Token.objects.create(user=self.user)

        response = self.client.get(
            f'/bff-mobile/v1/leads/{self.lead.pk}/',
            HTTP_AUTHORIZATION=f'Bearer {token.key}',
        )

        self.assertEqual(response.status_code, 200)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, '2')
        self.assertEqual(response.json()['history'][0]['field'], VIEW_LOG_FIELD)
        self.assertEqual(response.json()['history'][0]['responsible'], self.user.first_name)


@override_settings(VISIT_BOOKING_AUDIT_START_AT='2000-01-01T00:00:00')
class VisitBookingTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Central Auditoria')
        self.company = Company.objects.create(
            central=self.central,
            name='Company Auditoria',
        )
        operators = Group.objects.create(name='operadores')
        self.ana = User.objects.create_user(
            username='ana-auditoria',
            central=self.central,
            company=self.company,
        )
        self.bruno = User.objects.create_user(
            username='bruno-auditoria',
            central=self.central,
            company=self.company,
        )
        self.ana.groups.add(operators)
        self.bruno.groups.add(operators)
        self.lead = Context.objects.create(
            central=self.central,
            company=self.company,
            responsible=self.ana,
            provider='test',
            status='3',
        )

    def book(self, actor, date, revision, operation_id=None):
        return save_schedule(
            lead_id=self.lead.pk,
            source='crm',
            actor=actor,
            operation_id=operation_id or uuid4(),
            expected_revision=revision,
            values={
                'schedule_type': 'common',
                'publish_at': date,
            },
        )

    def test_reschedule_moves_credit_but_preserves_history(self):
        first_date = timezone.now() + timedelta(days=2)
        self.book(self.ana, first_date, 0)
        self.book(self.bruno, first_date + timedelta(days=1), 1)
        state = VisitBookingCredit.objects.get(lead_id=self.lead.pk)
        self.assertEqual(state.current_event.credited_user_id, self.bruno.pk)
        self.assertEqual(
            VisitBookingEvent.objects.filter(affects_credit=True).count(),
            2,
        )
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.responsible_id, self.ana.pk)

    def test_reschedule_creates_new_schedule_and_freezes_previous_ticket(self):
        receptionist_group = Group.objects.get_or_create(
            name='recepcionistas',
        )[0]
        receptionist = User.objects.create_user(
            username='recepcionista-booking@example.test',
            password='senha-teste',
            central=self.central,
            company=self.company,
        )
        receptionist.groups.add(receptionist_group)
        original_date = timezone.now() + timedelta(days=2)
        original, _, revision, _ = self.book(self.ana, original_date, 0)
        self.lead.name = 'Nome original'
        self.lead.save(update_fields=['name'])
        operation_id = uuid4()

        replacement, _, revision, replayed = save_schedule(
            lead_id=self.lead.pk,
            schedule_id=original.pk,
            source='crm',
            actor=receptionist,
            operation_id=operation_id,
            expected_revision=revision,
            values={'publish_at': original_date + timedelta(days=2)},
            snapshot_data={'enterprise_name': 'Empreendimento original'},
        )

        original.refresh_from_db()
        self.assertNotEqual(replacement.pk, original.pk)
        self.assertEqual(original.archived_at is not None, True)
        self.assertEqual(original.ticket_snapshot['lead_name'], 'Nome original')
        self.assertEqual(
            original.ticket_snapshot['enterprise_name'],
            'Empreendimento original',
        )
        self.assertEqual(original.ticket_snapshot['publish_at'], original_date.isoformat())
        self.assertEqual(replacement.outcome, 'pending')
        self.assertFalse(replacement.finished)
        self.assertEqual(
            LeadSchedule.objects.active().filter(lead=self.lead).count(),
            1,
        )
        self.assertEqual(
            LeadSchedule.objects.historical().filter(lead=self.lead).count(),
            1,
        )
        self.assertFalse(replayed)

        replay, _, replay_revision, replayed = save_schedule(
            lead_id=self.lead.pk,
            schedule_id=original.pk,
            source='crm',
            actor=receptionist,
            operation_id=operation_id,
            expected_revision=revision - 1,
            values={'publish_at': original_date + timedelta(days=2)},
            snapshot_data={'enterprise_name': 'Empreendimento original'},
        )
        self.assertTrue(replayed)
        self.assertEqual(replay.pk, replacement.pk)
        self.assertEqual(replay_revision, revision)

    def test_reschedule_preserves_completed_outcome_in_historical_ticket(self):
        visit_date = timezone.now() - timedelta(days=1)
        original, _, revision, _ = self.book(self.ana, visit_date, 0)
        original, _, revision, _ = save_schedule(
            lead_id=self.lead.pk,
            schedule_id=original.pk,
            source='crm',
            actor=self.ana,
            operation_id=uuid4(),
            expected_revision=revision,
            values={'outcome': 'completed'},
            booking_action=False,
        )

        replacement, _, _, _ = save_schedule(
            lead_id=self.lead.pk,
            schedule_id=original.pk,
            source='crm',
            actor=self.ana,
            operation_id=uuid4(),
            expected_revision=revision,
            values={'publish_at': timezone.now() + timedelta(days=2)},
        )

        original.refresh_from_db()
        self.assertEqual(original.outcome, 'completed')
        self.assertTrue(original.finished)
        self.assertEqual(original.ticket_snapshot['outcome'], 'completed')
        self.assertEqual(replacement.outcome, 'pending')

    @override_settings(VISIT_BOOKING_AUDIT_START_AT='')
    def test_completion_is_recorded_without_optional_booking_audit(self):
        visit_date = timezone.now() - timedelta(days=1)
        schedule, event, revision, _ = self.book(self.ana, visit_date, 0)

        save_schedule(
            lead_id=self.lead.pk,
            schedule_id=schedule.pk,
            source='crm',
            actor=self.bruno,
            operation_id=uuid4(),
            expected_revision=revision,
            values={'outcome': 'completed'},
            booking_action=False,
        )

        schedule.refresh_from_db()
        self.assertEqual(schedule.outcome, 'completed')
        self.assertTrue(schedule.finished)
        self.assertEqual(event.schema_version, 2)

    def test_same_date_does_not_move_credit(self):
        visit_date = timezone.now() + timedelta(days=2)
        self.book(self.ana, visit_date, 0)
        self.book(self.bruno, visit_date, 1)
        state = VisitBookingCredit.objects.get(lead_id=self.lead.pk)
        self.assertEqual(state.current_event.credited_user_id, self.ana.pk)

    def test_old_revision_is_rejected(self):
        visit_date = timezone.now() + timedelta(days=2)
        self.book(self.ana, visit_date, 0)
        with self.assertRaises(BookingConflict):
            self.book(self.bruno, visit_date + timedelta(days=1), 0)
        self.assertEqual(VisitBookingEvent.objects.count(), 1)

    def test_retry_does_not_restore_previous_credit(self):
        visit_date = timezone.now() + timedelta(days=2)
        operation_id = uuid4()
        self.book(self.ana, visit_date, 0, operation_id)
        self.book(self.bruno, visit_date + timedelta(days=1), 1)
        self.book(self.ana, visit_date, 0, operation_id)
        state = VisitBookingCredit.objects.get(lead_id=self.lead.pk)
        self.assertEqual(state.current_event.credited_user_id, self.bruno.pk)
        self.assertEqual(VisitBookingEvent.objects.count(), 2)
