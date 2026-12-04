import json
from unittest.mock import Mock, patch

from django.db import OperationalError, connection
from django.test import RequestFactory, SimpleTestCase, TestCase

from chats.models import Context
from clients.models import Central, Company, NetivEnterprise
from pages import netiv_lead_import
from pages.models import NetivSyncLog
from pages.netiv_lead_import import run_netiv_lead_sync
from pages.netiv_identity import InvalidNetivRecord, optional_contact_id, parse_netiv_id
from pages.netiv_webhook import netiv_lead_webhook
from pages.tasks import sync_netiv_leads_daily, sync_netiv_leads_on_demand


class ResilientNetivImportTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='NETIV')
        self.company = Company.objects.create(name='Team', central=self.central)
        self.central.default_netiv_company = self.company
        self.central.save(update_fields=['default_netiv_company'])
        self.api = Mock()
        self.enterContext(patch(
            'pages.netiv_api_client.get_netiv_api_client', return_value=self.api,
        ))
        self.enterContext(patch('pages.netiv_utils.get_netiv_central', return_value=self.central))

    def record(self, number, **extra):
        return {
            'id': number, 'customer_name': f'Client {number}',
            'contact_phone': f'119{number:08d}', 'contact_id': 100 + number,
            'external_contact_id': 'private-phone:opaque-suffix', **extra,
        }

    def run_sync(self, records):
        self.api.get_conversations.side_effect = None
        self.api.get_conversations.return_value = {'conversations': records}
        return run_netiv_lead_sync('2026-11-01', '2026-11-09')

    def test_bad_record_does_not_block_next_leads_and_replay_is_idempotent(self):
        records = [self.record(1), self.record(2, customer_name={'private': 'sensitive'}), self.record(3)]
        log = self.run_sync(records)
        self.assertEqual((log.status, log.created_count, log.failed_count, log.processed_count), ('partial', 2, 1, 3))
        self.assertEqual(set(Context.objects.values_list('netiv_conversation_id', flat=True)), {1, 3})
        issue = log.issues.get()
        self.assertEqual((issue.conversation_id, issue.page, issue.record_index), (2, 1, 2))
        self.assertNotIn('sensitive', issue.message + log.error_message)
        replay = self.run_sync(records)
        self.assertEqual((replay.created_count, replay.skipped_duplicates, replay.failed_count), (0, 2, 1))
        self.assertEqual(Context.objects.count(), 2)

    def test_only_real_contact_id_is_stored_and_legacy_missing_id_is_optional(self):
        log = self.run_sync([
            self.record(1, contact_id='123'),
            self.record(2, contact_id=None),
            self.record(3, contact_id='private-phone:opaque-suffix'),
        ])
        self.assertEqual((log.status, log.created_count, log.warning_count), ('success', 3, 2))
        self.assertEqual(Context.objects.get(netiv_conversation_id=1).netiv_contact_id, 123)
        self.assertIsNone(Context.objects.get(netiv_conversation_id=2).netiv_contact_id)
        self.assertIsNone(Context.objects.get(netiv_conversation_id=3).netiv_contact_id)
        self.assertEqual(set(log.issues.values_list('code', flat=True)), {'MISSING_CONTACT_ID', 'INVALID_CONTACT_ID'})
        self.assertNotIn('private-phone', str(list(log.issues.values())))

    def test_actual_database_error_rolls_back_only_one_record(self):
        original = netiv_lead_import.import_conversation

        def fail_after_insert(conv, *args):
            outcome = original(conv, *args)
            if conv['id'] == 2:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT CAST('invalid-number' AS BIGINT)")
            return outcome

        with patch('pages.netiv_lead_import.import_conversation', side_effect=fail_after_insert):
            log = self.run_sync([self.record(1), self.record(2), self.record(3)])
        self.assertEqual((log.created_count, log.failed_count, log.status), (2, 1, 'partial'))
        self.assertFalse(Context.objects.filter(netiv_conversation_id=2).exists())
        self.assertTrue(Context.objects.filter(netiv_conversation_id=3).exists())
        self.assertEqual(log.issues.get().code, 'RECORD_DATABASE_ERROR')

    def test_progress_survives_api_failure_on_next_page(self):
        def page(filters):
            if filters['page'] == '1':
                return {'conversations': [self.record(1)], 'pagination': {'total_pages': 2}}
            progress = NetivSyncLog.objects.latest('pk')
            self.assertEqual((progress.status, progress.created_count, progress.last_page), ('running', 1, 1))
            return {'error': 'private-response-token', 'status': 401}

        self.api.get_conversations.side_effect = page
        log = run_netiv_lead_sync('2026-11-01', '2026-11-09')
        self.assertEqual((log.status, log.created_count, log.last_page), ('error', 1, 1))
        self.assertEqual(log.error_message, 'API_ERROR_HTTP_401')
        self.assertTrue(Context.objects.filter(netiv_conversation_id=1).exists())

    def test_database_unavailability_aborts_without_falsely_marking_success(self):
        original = netiv_lead_import.import_conversation

        def unavailable(conv, *args):
            if conv['id'] == 2:
                raise OperationalError('private-database-details')
            return original(conv, *args)

        with patch('pages.netiv_lead_import.import_conversation', side_effect=unavailable):
            log = self.run_sync([self.record(1), self.record(2), self.record(3)])
        self.assertEqual((log.status, log.created_count, log.error_message), ('error', 1, 'DATABASE_UNAVAILABLE'))
        self.assertEqual(Context.objects.count(), 1)

    def test_unexpected_record_exception_is_sanitized_and_does_not_abort(self):
        original = netiv_lead_import.import_conversation

        def unexpected(conv, *args):
            if conv['id'] == 2:
                raise RuntimeError('secret phone payload')
            return original(conv, *args)

        with patch('pages.netiv_lead_import.import_conversation', side_effect=unexpected):
            log = self.run_sync([self.record(1), self.record(2), self.record(3)])
        self.assertEqual((log.created_count, log.failed_count), (2, 1))
        self.assertEqual(log.issues.get().code, 'RECORD_PROCESSING_ERROR')
        self.assertNotIn('secret', str(list(log.issues.values())) + log.error_message)

    def test_daily_and_manual_tasks_share_partial_failure_behavior(self):
        self.api.get_conversations.return_value = {
            'conversations': [self.record(1), self.record(2, contact_phone={}), self.record(3)],
        }
        sync_netiv_leads_daily()
        daily = NetivSyncLog.objects.get(triggered_source='beat')
        self.assertEqual((daily.created_count, daily.failed_count, daily.status), (2, 1, 'partial'))
        manual = NetivSyncLog.objects.create(sync_type='leads', triggered_source='admin')
        sync_netiv_leads_on_demand(manual.pk, '2026-11-01', '2026-11-09')
        manual.refresh_from_db()
        self.assertEqual((manual.skipped_duplicates, manual.failed_count, manual.status), (2, 1, 'partial'))
        calls = self.api.get_conversations.call_count
        sync_netiv_leads_on_demand(manual.pk, '2026-11-01', '2026-11-09')
        self.assertEqual(self.api.get_conversations.call_count, calls)

    def test_other_central_mapping_is_not_imported_into_fallback_team(self):
        other = Central.objects.create(name='Other')
        company = Company.objects.create(name='Other team', central=other)
        NetivEnterprise.objects.create(central=other, company=company, netiv_id=77, name='Other development')
        log = self.run_sync([self.record(1, enterprise_id=77)])
        self.assertEqual(log.skipped_other_central, 1)
        self.assertFalse(Context.objects.exists())

    def test_invalid_api_shape_is_not_success(self):
        self.api.get_conversations.return_value = {'unexpected': []}
        log = run_netiv_lead_sync('2026-11-01', '2026-11-09')
        self.assertEqual((log.status, log.error_message), ('error', 'INVALID_API_RESPONSE'))

    def test_primary_key_conflict_is_infrastructure_error_not_a_bad_lead(self):
        existing = Context.objects.create(
            central=self.central, company=self.company, name='Existing',
            phone='11999999999', provider='netiv_ia', status='1',
        )
        original = Context.objects.create

        def conflicting_insert(**kwargs):
            if kwargs['netiv_conversation_id'] == 2:
                kwargs['pk'] = existing.pk
            return original(**kwargs)

        with patch.object(Context.objects, 'create', side_effect=conflicting_insert):
            log = self.run_sync([self.record(1), self.record(2), self.record(3)])
        self.assertEqual((log.status, log.created_count, log.failed_count), ('error', 1, 0))
        self.assertEqual(log.error_message, 'CONTEXT_SEQUENCE_CONFLICT')
        self.assertTrue(Context.objects.filter(pk=existing.pk).exists())
        self.assertFalse(Context.objects.filter(netiv_conversation_id=3).exists())

    def test_many_bad_records_do_not_prevent_valid_records_on_either_side(self):
        records = [self.record(1)] + [
            self.record(number, contact_phone=[]) for number in range(10, 50)
        ] + [self.record(2)]
        log = self.run_sync(records)
        self.assertEqual((log.created_count, log.failed_count, log.processed_count), (2, 40, 42))
        self.assertEqual(log.issues.count(), 40)
        self.assertEqual(log.status, 'partial')

    def test_webhook_accepts_invalid_optional_contact_without_corrupting_identity(self):
        request = RequestFactory().post(
            '/api/webhook/netiv-lead/',
            data=json.dumps({
                'phone': '11999999999', 'name': 'Client', 'netiv_conversation_id': 7,
                'contact_id': 'phone:opaque-suffix',
            }), content_type='application/json',
        )
        with patch('pages.netiv_webhook._validate_webhook_secret', return_value=True):
            response = netiv_lead_webhook(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['action'], 'created')
        self.assertIsNone(Context.objects.get(netiv_conversation_id=7).netiv_contact_id)


class NetivIdentityTests(SimpleTestCase):
    def test_ids_are_exact_positive_int64_not_phone_or_float_coercions(self):
        self.assertEqual(parse_netiv_id(str(2**63 - 1)), 2**63 - 1)
        for value in [True, False, 1.5, '1.5', 'phone:suffix', 0, -1, 2**63, {}, []]:
            with self.subTest(value=value), self.assertRaises(InvalidNetivRecord):
                parse_netiv_id(value, required=True)
        self.assertEqual(optional_contact_id('phone:suffix'), (None, 'INVALID_CONTACT_ID'))
