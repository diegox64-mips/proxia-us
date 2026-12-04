import hashlib
import json
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.utils import timezone

from chats.models import (
    Context,
    LeadSchedule,
    ScheduleOutcome,
    VisitBookingCredit,
    VisitBookingEvent,
)


VISIT_TYPES = {'common', 'netiv_ia'}
SOURCES = {'crm', 'mobile', 'admin', 'legacy_api', 'netiv_api', 'netiv_webhook'}
HUMAN_SOURCES = {'crm', 'mobile', 'admin'}


class BookingConflict(Exception):
    pass


def audit_start_at():
    try:
        result = datetime.fromisoformat(settings.VISIT_BOOKING_AUDIT_START_AT)
    except (TypeError, ValueError):
        raise ImproperlyConfigured('Configure VISIT_BOOKING_AUDIT_START_AT.') from None
    if timezone.is_naive(result):
        result = timezone.make_aware(result, timezone.get_default_timezone())
    return result


def local_datetime(value):
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise ValidationError('Data inválida.')
    if timezone.is_aware(value):
        return value
    return timezone.make_aware(value)


def person_name(user):
    return (user.get_full_name() or user.username)[:255] if user else ''


def schedule_values(schedule):
    return {
        'publish_at': schedule.publish_at,
        'schedule_type': schedule.schedule_type or 'common',
        'finished': schedule.finished,
        'outcome': schedule.outcome,
        'completion_recorded_at': schedule.completion_recorded_at,
        'creator_user_id': schedule.creator_user_id,
        'creator_name': schedule.creator_name,
        'creator_central_id': schedule.creator_central_id,
        'creator_company_id': schedule.creator_company_id,
        'creator_is_operator': schedule.creator_is_operator,
        'creator_source': schedule.creator_source,
        'creator_confidence': schedule.creator_confidence,
    }


def schedule_snapshot(schedule):
    values = schedule_values(schedule)
    values['schedule_id'] = schedule.pk
    values['lead_id'] = schedule.lead_id
    values['central_id'] = schedule.central_id
    values['company_id'] = schedule.company_id
    for field in ('publish_at', 'completion_recorded_at'):
        if values[field] is not None:
            values[field] = values[field].isoformat()
    return values


def ticket_snapshot(lead, schedule, extra=None):
    from salesmanagement.models import Empreendimento

    enterprise_value = (lead.enterprise or '').strip()
    enterprise = None
    if enterprise_value:
        enterprises = Empreendimento.objects.filter(
            central_id=lead.central_id,
            is_deleted=False,
        )
        if enterprise_value.isascii() and enterprise_value.isdecimal():
            enterprise_id = int(enterprise_value)
            if 0 < enterprise_id <= 2147483647:
                enterprises = enterprises.filter(netiv_id=enterprise_id)
            else:
                enterprises = enterprises.none()
        else:
            enterprises = enterprises.filter(name__iexact=enterprise_value)
        matches = list(enterprises.order_by('pk')[:2])
        if len(matches) == 1:
            enterprise = matches[0]

    snapshot = {
        'lead_name': lead.name or '',
        'phone': lead.phone or '',
        'email': lead.email or '',
        'condition_name': str(lead.condition) if lead.condition_id else '',
        'responsible_name': (
            lead.responsible.first_name
            if lead.responsible_id else ''
        ),
        'enterprise_name': enterprise.name if enterprise else enterprise_value,
        'enterprise_logo': enterprise.logo or '' if enterprise else '',
        'publish_at': schedule.publish_at.isoformat() if schedule.publish_at else None,
        'outcome': schedule.outcome,
        'schedule_type': schedule.schedule_type or 'common',
        'finished': schedule.finished,
        'completion_recorded_at': (
            schedule.completion_recorded_at.isoformat()
            if schedule.completion_recorded_at else None
        ),
        'creator_user_id': schedule.creator_user_id,
        'creator_name': schedule.creator_name,
        'creator_source': schedule.creator_source,
        'lead_id': lead.pk,
        'schedule_id': schedule.pk,
        'central_id': lead.central_id,
        'company_id': lead.company_id,
    }
    if extra:
        snapshot.update(extra)
    return snapshot


def capture_schedule_creator(schedule, actor, source):
    if schedule.pk is not None or schedule.creator_confidence != 'unknown':
        return
    schedule.creator_user_id = actor.pk if actor else None
    schedule.creator_name = person_name(actor)
    schedule.creator_central_id = schedule.central_id
    schedule.creator_company_id = schedule.company_id
    schedule.creator_source = source
    schedule.creator_confidence = 'recorded' if actor else 'unknown'
    schedule.creator_is_operator = bool(
        actor
        and actor.central_id == schedule.central_id
        and actor.groups.filter(name='operadores').exists()
    ) if actor else None


def normalize_outcome(values, source):
    values = dict(values)
    if 'outcome' not in values and 'finished' in values:
        values['outcome'] = (
            ScheduleOutcome.COMPLETED
            if values['finished'] else ScheduleOutcome.PENDING
        )
    if source in {'netiv_api', 'netiv_webhook'} and values.get('finished') is True:
        values['outcome'] = ScheduleOutcome.CANCELLED
    if 'outcome' in values:
        allowed = {choice.value for choice in ScheduleOutcome}
        if values['outcome'] not in allowed:
            raise ValidationError('Resultado de agendamento inválido.')
        values['finished'] = values['outcome'] == ScheduleOutcome.COMPLETED
    return values


def credit_person(lead, actor):
    if actor and actor.central_id == lead.central_id and actor.groups.filter(
        name='operadores'
    ).exists():
        return actor
    responsible = lead.responsible
    return responsible if responsible and responsible.central_id == lead.central_id else None


def save_without_audit(*, lead_id, values, schedule_id=None, create_new=False, delete=False):
    lead = Context.objects.get(pk=lead_id)
    if schedule_id is not None:
        schedule = LeadSchedule.objects.get(pk=schedule_id, lead_id=lead.pk)
    elif create_new:
        schedule = LeadSchedule(lead=lead)
    else:
        schedule, _ = LeadSchedule.objects.active().get_or_create(
            lead=lead,
            schedule_type=values.get('schedule_type', 'common'),
        )
    if schedule.is_history:
        raise ValidationError('Agendamentos históricos são somente leitura.')
    if delete:
        schedule.delete()
        return None
    for field, value in values.items():
        if field == 'publish_at':
            value = local_datetime(value)
        setattr(schedule, field, value)
    schedule.central_id = lead.central_id
    schedule.company_id = lead.company_id
    schedule.save()
    return schedule


@transaction.atomic
def save_schedule(
    *, lead_id, values, source, actor=None, operation_id=None,
    expected_revision=None, schedule_id=None, create_new=False,
    booking_action=True, delete=False, snapshot_data=None,
):
    if source not in SOURCES:
        raise ValidationError('Origem inválida.')
    if actor is not None and (not actor.pk or not actor.is_authenticated):
        raise ValidationError('Autor inválido.')
    if source in HUMAN_SOURCES and actor is None:
        raise ValidationError('Autor autenticado obrigatório.')
    if set(values) - {'publish_at', 'schedule_type', 'finished', 'outcome'}:
        raise ValidationError('Campos não permitidos.')
    values = normalize_outcome(values, source)
    if create_new and schedule_id is not None:
        raise ValidationError('Criação e edição são operações distintas.')
    if delete and (schedule_id is None or values or create_new):
        raise ValidationError('Exclusão exige apenas o ID da agenda.')
    if operation_id is not None:
        try:
            operation_id = UUID(str(operation_id))
        except (TypeError, ValueError, AttributeError):
            raise ValidationError('operation_id deve ser um UUID.') from None
    if expected_revision is not None and (
        type(expected_revision) is not int or expected_revision < 0
    ):
        raise ValidationError('expected_revision deve ser inteiro não negativo.')
    verified = operation_id is not None and expected_revision is not None

    values = dict(values)
    if 'publish_at' in values:
        values['publish_at'] = local_datetime(values['publish_at'])
    if 'schedule_type' in values:
        values['schedule_type'] = values['schedule_type'] or 'common'
    fingerprint = hashlib.sha256(json.dumps({
        'lead_id': lead_id,
        'actor_id': actor.pk if actor else None,
        'schedule_id': schedule_id,
        'create_new': create_new,
        'booking_action': booking_action,
        'delete': delete,
        'expected_revision': expected_revision,
        'values': values,
        'snapshot_data': snapshot_data,
    }, sort_keys=True, default=str).encode()).hexdigest()

    lead = Context.objects.select_related(
        'company', 'responsible'
    ).select_for_update(of=('self',)).get(pk=lead_id)
    moment = timezone.now()
    audit_enabled = bool(settings.VISIT_BOOKING_AUDIT_START_AT)
    if audit_enabled and moment < audit_start_at():
        raise ValidationError('Captura ainda não ativada.')
    state, _ = VisitBookingCredit.objects.select_for_update().get_or_create(
        lead_id=lead.pk, defaults={'central_id': lead.central_id},
    )
    if state.central_id != lead.central_id or state.merged_into_lead_id:
        raise BookingConflict('A identidade do lead precisa ser reconciliada.')

    if operation_id is not None:
        replay = VisitBookingEvent.objects.filter(
            central_id=lead.central_id,
            source=source,
            operation_id=operation_id,
        ).first()
        if replay:
            if replay.payload_hash != fingerprint:
                raise BookingConflict('Chave já utilizada com outro conteúdo.')
            schedule = LeadSchedule.objects.filter(
                pk=replay.schedule_id, lead_id=lead.pk
            ).first()
            return schedule, replay, state.revision, True
    if verified and expected_revision != state.revision:
        raise BookingConflict('A agenda mudou; recarregue antes de confirmar.')

    if schedule_id is not None:
        schedule = LeadSchedule.objects.get(pk=schedule_id, lead_id=lead.pk)
        if schedule.is_history:
            raise BookingConflict('Agendamentos históricos são somente leitura.')
    elif create_new:
        schedule = LeadSchedule(lead=lead)
    else:
        matches = list(LeadSchedule.objects.active().filter(
            lead=lead,
            schedule_type=values.get('schedule_type', 'common'),
        ).order_by('pk')[:2])
        if len(matches) > 1:
            raise ValidationError('Agendas duplicadas; selecione o registro correto.')
        schedule = matches[0] if matches else LeadSchedule(lead=lead)

    schedule_created = schedule.pk is None
    before = schedule_values(schedule) if schedule.pk else None
    before_snapshot = schedule_snapshot(schedule) if schedule.pk else None
    previous_date = before['publish_at'] if before else None
    previous_outcome = before['outcome'] if before else ScheduleOutcome.UNKNOWN
    current = state.current_event
    archived_schedule = None
    if schedule_created and 'outcome' not in values:
        values['outcome'] = ScheduleOutcome.PENDING
        values['finished'] = False
    if schedule_created:
        schedule.central_id = lead.central_id
        schedule.company_id = lead.company_id
        capture_schedule_creator(schedule, actor, source)
    if delete:
        stored_schedule_id = schedule.pk
        schedule.delete()
        after = None
        new_date = None
        changed = True
    else:
        new_date = values.get('publish_at', schedule.publish_at)
        target_type = values.get('schedule_type', schedule.schedule_type or 'common')
        reschedule_existing = bool(
            booking_action
            and previous_date is not None
            and new_date is not None
            and new_date != previous_date
            and target_type in VISIT_TYPES
        )
        if reschedule_existing:
            archived_schedule = schedule
            archived_schedule.ticket_snapshot = ticket_snapshot(
                lead,
                archived_schedule,
                snapshot_data,
            )
            archived_schedule.archived_at = moment
            archived_schedule.save(update_fields=[
                'ticket_snapshot', 'archived_at', 'modified_date',
            ])
            schedule = LeadSchedule(
                lead=lead,
                central_id=lead.central_id,
                company_id=lead.company_id,
                schedule_type=target_type,
                previous_schedule=archived_schedule,
                publish_at=new_date,
                outcome=values.get('outcome', ScheduleOutcome.PENDING),
            )
            capture_schedule_creator(schedule, actor, source)
            new_date = schedule.publish_at
            if schedule.outcome == ScheduleOutcome.COMPLETED:
                schedule.completion_recorded_at = moment
            schedule.finished = schedule.outcome == ScheduleOutcome.COMPLETED
            schedule.save()
            schedule_created = True
            after = schedule_values(schedule)
            changed = True
            stored_schedule_id = schedule.pk
        else:
            for field, value in values.items():
                setattr(schedule, field, value)
            new_date = schedule.publish_at
            if (
                booking_action and 'publish_at' in values
                and new_date is not None and new_date != previous_date
                and new_date > moment and schedule.schedule_type in VISIT_TYPES
                and 'outcome' not in values
            ):
                schedule.outcome = ScheduleOutcome.PENDING
                schedule.finished = False
            if schedule.outcome == ScheduleOutcome.COMPLETED:
                if schedule.completion_recorded_at is None:
                    schedule.completion_recorded_at = moment
            else:
                schedule.completion_recorded_at = None
            schedule.finished = schedule.outcome == ScheduleOutcome.COMPLETED
            schedule.central_id = lead.central_id
            schedule.company_id = lead.company_id
            after = schedule_values(schedule)
            changed = before != after
            if changed:
                schedule.save()
            stored_schedule_id = schedule.pk

    same_credit_date = current is not None and current.scheduled_after == new_date
    eligible = bool(
        audit_enabled and verified and not delete and booking_action and changed
        and 'publish_at' in values and new_date is not None
        and new_date > moment and new_date != previous_date
        and after['schedule_type'] in VISIT_TYPES and not after['finished']
        and not same_credit_date
    )
    if delete:
        kind, reason = 'deleted', 'not_booking_action'
    elif not changed:
        kind, reason = 'unchanged', 'same_state'
    elif not verified:
        kind, reason = 'changed', 'unverified_delivery'
    elif eligible:
        kind = 'rescheduled' if previous_date is not None or current or state.has_legacy else 'booked'
        reason = 'future_date_changed'
    else:
        kind, reason = 'changed', 'not_credit_eligible'

    beneficiary = credit_person(lead, actor) if eligible else None
    responsible = lead.responsible
    if responsible and responsible.central_id != lead.central_id:
        responsible = None
    if changed:
        state.revision += 1
    event = VisitBookingEvent.objects.create(
        lead_id=lead.pk,
        schedule_id=stored_schedule_id,
        central_id=lead.central_id,
        company_id=lead.company_id,
        company_name=lead.company.name if lead.company else '',
        actor_user_id=actor.pk if actor else None,
        actor_name=person_name(actor),
        responsible_user_id=responsible.pk if responsible else None,
        responsible_name=person_name(responsible),
        credited_user_id=beneficiary.pk if beneficiary else None,
        credited_name=person_name(beneficiary),
        source=source,
        kind=kind,
        reason=reason,
        scheduled_before=previous_date,
        scheduled_after=new_date,
        affects_credit=eligible,
        reactivation=bool(
            eligible and previous_date is not None and previous_date < moment
        ),
        operation_id=operation_id,
        payload_hash=fingerprint,
        resulting_revision=state.revision,
        schema_version=2,
        schedule_created=schedule_created,
        outcome_before=previous_outcome,
        outcome_after=after['outcome'] if after else '',
        snapshot_before=(
            {**before_snapshot, 'ticket': archived_schedule.ticket_snapshot}
            if archived_schedule else before_snapshot
        ),
        snapshot_after=schedule_snapshot(schedule) if not delete else None,
    )
    if eligible:
        state.current_event = event
    state.save(update_fields=['revision', 'current_event'])


    return schedule, event, state.revision, False
