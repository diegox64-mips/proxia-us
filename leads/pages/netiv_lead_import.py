import logging

from django.core.exceptions import ValidationError
from django.db import (
    DataError, IntegrityError, InterfaceError, InternalError,
    NotSupportedError, OperationalError, ProgrammingError, transaction,
)
from django.utils import timezone

from chats.duplicate_lead import find_active_duplicate_lead, normalize_phone, register_duplicate_entry_log
from chats.lead_entry_filters import should_reject_netiv_entry
from chats.models import Context
from clients.models import NetivEnterprise
from pages import netiv_api_client, netiv_utils
from pages.models import NetivSyncIssue, NetivSyncLog
from pages.netiv_identity import InvalidNetivRecord, optional_contact_id, parse_netiv_id

logger = logging.getLogger(__name__)
SYSTEM_DATABASE_ERRORS = (
    OperationalError, InterfaceError, ProgrammingError, InternalError, NotSupportedError,
)
COUNTERS = (
    'created_count', 'skipped_duplicates', 'skipped_no_map', 'processed_count',
    'failed_count', 'warning_count', 'skipped_invalid_name', 'skipped_other_central',
)


class SyncAborted(Exception):
    pass


def import_conversation(conv, central, enterprise_filter=None):
    if not isinstance(conv, dict):
        raise InvalidNetivRecord('INVALID_RECORD')
    conversation_id = parse_netiv_id(conv.get('id'), required=True)
    enterprise_id = parse_netiv_id(conv.get('enterprise_id'))
    if enterprise_filter and enterprise_id != enterprise_filter:
        return 'filtered', ''
    if should_reject_netiv_entry(central.pk, conv.get('customer_name')):
        return 'skipped_invalid_name', ''
    existing = Context.objects.filter(netiv_conversation_id=conversation_id).first()
    if existing:
        return (
            'skipped_duplicates' if existing.central_id == central.pk else 'skipped_other_central',
            '',
        )
    raw_phone = conv.get('contact_phone')
    if not isinstance(raw_phone, str):
        raise InvalidNetivRecord('INVALID_PHONE')
    phone = normalize_phone(raw_phone)
    if not phone or not phone.isascii() or not phone.isdecimal():
        raise InvalidNetivRecord('INVALID_PHONE')
    name = conv.get('customer_name') or raw_phone
    email = conv.get('email')
    for field, value in [('name', name), ('phone', phone), ('email', email)]:
        max_length = Context._meta.get_field(field).max_length
        if value is not None and (
            not isinstance(value, str) or (max_length and len(value) > max_length)
        ):
            raise InvalidNetivRecord('INVALID_LEAD_DATA')
    mapping = None
    if enterprise_id:
        mapping = NetivEnterprise.objects.filter(netiv_id=enterprise_id).select_related('company').first()
        if mapping and mapping.central_id != central.pk:
            return 'skipped_other_central', ''
    company = mapping.company if mapping and mapping.company_id else central.default_netiv_company
    if not company:
        return 'skipped_no_map', ''
    if company.central_id != central.pk:
        raise InvalidNetivRecord('INVALID_TEAM_CENTRAL')
    duplicate = find_active_duplicate_lead(company, phone, email)
    if duplicate:
        register_duplicate_entry_log(duplicate, 'Netiv IA (sync)')
        return 'skipped_duplicates', ''
    contact_id, warning = optional_contact_id(conv.get('contact_id'))
    Context.objects.create(
        central=central,
        company=company,
        provider='netiv_ia',
        strategic_origin='netiv',
        status='1',
        responsible=None,
        source='Netiv IA',
        name=name,
        phone=phone,
        email=email,
        enterprise=str(enterprise_id) if enterprise_id else None,
        campaign=f'Meta-ads-{conversation_id}',
        netiv_conversation_id=conversation_id,
        netiv_contact_id=contact_id,
        do_not_redistribute=True,
    )
    return 'created_count', warning


def _conversation_id(conv):
    try:
        return parse_netiv_id(conv.get('id')) if isinstance(conv, dict) else None
    except InvalidNetivRecord:
        return None


def _issue(log, conv, page, index, code, severity='error', exception_type=''):
    NetivSyncIssue.objects.create(
        sync_log=log, conversation_id=_conversation_id(conv),
        page=page, record_index=index, code=code, severity=severity,
        message=f'Registro rejeitado ({exception_type}); consulte o codigo tecnico.' if severity == 'error'
        else 'Lead recebido sem vinculo numerico de contato NETIV.',
    )
    logger.warning(
        '[Netiv Sync] log=%s page=%s item=%s code=%s severity=%s',
        log.pk, page, index, code, severity,
    )


def _checkpoint(log, counts, last_page, **extra):
    values = dict(counts, last_page=last_page, heartbeat_at=timezone.now(), **extra)
    NetivSyncLog.objects.filter(pk=log.pk).update(**values)
    for key, value in values.items():
        setattr(log, key, value)


def run_netiv_lead_sync(date_from, date_to, enterprise_filter=None, *, log=None, source='beat'):
    if log is None:
        log = NetivSyncLog.objects.create(
            sync_type='leads', triggered_source=source, date_from=date_from, date_to=date_to,
        )
    claimed = NetivSyncLog.objects.filter(
        pk=log.pk, status='running', heartbeat_at__isnull=True,
    ).update(heartbeat_at=timezone.now())
    if not claimed:
        log.refresh_from_db()
        return log
    counts = {field: 0 for field in COUNTERS}
    last_page = 0
    page = 1
    try:
        client = netiv_api_client.get_netiv_api_client()
        central = netiv_utils.get_netiv_central()
        if not central:
            raise SyncAborted('CENTRAL_NOT_CONFIGURED')
        while True:
            result = client.get_conversations({
                'created_from': date_from, 'created_to': date_to,
                'page': str(page), 'page_size': '100',
            })
            if not isinstance(result, dict):
                raise SyncAborted('INVALID_API_RESPONSE')
            if 'error' in result:
                status = result.get('status')
                raise SyncAborted(f'API_ERROR_HTTP_{status}' if type(status) is int else 'API_ERROR')
            conversations = result.get('conversations')
            pagination = result.get('pagination', {})
            if not isinstance(conversations, list) or not isinstance(pagination, dict):
                raise SyncAborted('INVALID_API_RESPONSE')
            total_pages = pagination.get('total_pages', 1)
            if type(total_pages) is not int or total_pages < 0:
                raise SyncAborted('INVALID_PAGINATION')
            for index, conv in enumerate(conversations, 1):
                counts['processed_count'] += 1
                try:
                    with transaction.atomic():
                        outcome, warning = import_conversation(conv, central, enterprise_filter)
                except SYSTEM_DATABASE_ERRORS:
                    raise
                except Exception as exc:
                    constraint = getattr(getattr(exc.__cause__, 'diag', None), 'constraint_name', None)
                    if isinstance(exc, IntegrityError) and constraint == f'{Context._meta.db_table}_pkey':
                        raise SyncAborted('CONTEXT_SEQUENCE_CONFLICT') from exc
                    existing = None
                    if isinstance(exc, IntegrityError) and _conversation_id(conv):
                        existing = Context.objects.filter(
                            netiv_conversation_id=_conversation_id(conv),
                        ).first()
                    if existing:
                        key = 'skipped_duplicates' if existing.central_id == central.pk else 'skipped_other_central'
                        counts[key] += 1
                        continue
                    if isinstance(exc, InvalidNetivRecord):
                        code = exc.code
                    elif isinstance(exc, (IntegrityError, DataError)):
                        code = 'RECORD_DATABASE_ERROR'
                    elif isinstance(exc, (ValidationError, ValueError, TypeError)):
                        code = 'INVALID_LEAD_DATA'
                    else:
                        code = 'RECORD_PROCESSING_ERROR'
                    counts['failed_count'] += 1
                    _issue(log, conv, page, index, code, exception_type=type(exc).__name__)
                    continue
                if outcome != 'filtered':
                    counts[outcome] += 1
                if warning:
                    counts['warning_count'] += 1
                    _issue(log, conv, page, index, warning, 'warning')
            last_page = page
            _checkpoint(log, counts, last_page)
            if not conversations or page >= total_pages:
                break
            page += 1
        _checkpoint(
            log, counts, last_page,
            status='partial' if counts['failed_count'] else 'success',
            finished_at=timezone.now(),
            error_message=f"Falhas individuais: {counts['failed_count']}." if counts['failed_count'] else '',
        )
    except Exception as exc:
        code = str(exc) if isinstance(exc, SyncAborted) else (
            'DATABASE_UNAVAILABLE' if isinstance(exc, SYSTEM_DATABASE_ERRORS) else 'SYNC_INTERRUPTED'
        )
        logger.error('[Netiv Sync] log=%s page=%s code=%s', log.pk, page, code)
        try:
            _checkpoint(
                log, counts, last_page, status='error',
                finished_at=timezone.now(), error_message=code,
            )
        except Exception:
            logger.error('[Netiv Sync] log=%s: checkpoint indisponivel; verificar ultima pagina persistida', log.pk)
            raise
    return log
