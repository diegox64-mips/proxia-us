from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from zoneinfo import ZoneInfo

from clients.models import Central, Company
from distributions.concurrency import distribution_transaction
from distributions.models import (
    CentralRouletteSchedule,
    ManualRouletteDistribution,
)


WEEKDAY_LABELS = (
    'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo',
)


class ScheduleConflict(Exception):
    pass


def validate_schedule(starts_at, ends_at, weekdays):
    if starts_at is None and ends_at is None and weekdays == []:
        return
    valid_days = (
        isinstance(weekdays, list)
        and bool(weekdays)
        and all(type(day) is int and 0 <= day <= 6 for day in weekdays)
        and len(set(weekdays)) == len(weekdays)
    )
    if (
        starts_at is None or ends_at is None
        or ends_at <= starts_at or not valid_days
    ):
        raise ValidationError(
            'Informe início, parada posterior e ao menos um dia válido.'
        )


def _local_clock(clock, time_zone=None):
    target_zone = ZoneInfo(time_zone) if time_zone else timezone.get_current_timezone()
    if timezone.is_naive(clock):
        return timezone.make_aware(clock, target_zone)
    return timezone.localtime(clock, target_zone)


def schedule_state(schedule, clock, time_zone=None):
    if schedule is None:
        return 'unrestricted'
    try:
        validate_schedule(schedule.starts_at, schedule.ends_at, schedule.weekdays)
    except (ValidationError, TypeError):
        return 'invalid'
    if schedule.starts_at is None:
        return 'unrestricted'
    local_clock = _local_clock(clock, time_zone)
    if (
        local_clock.weekday() in schedule.weekdays
        and schedule.starts_at <= local_clock.time() < schedule.ends_at
    ):
        return 'inside'
    return 'outside'


def can_adjust(schedule, clock, time_zone=None):
    return schedule_state(schedule, clock, time_zone) in ('unrestricted', 'inside')


def schedule_display(schedule, clock, time_zone=None):
    state = schedule_state(schedule, clock, time_zone)
    return {
        'state': state,
        'starts_at': schedule.starts_at if state in ('inside', 'outside') else None,
        'ends_at': schedule.ends_at if state in ('inside', 'outside') else None,
        'days': (
            ', '.join(WEEKDAY_LABELS[day] for day in sorted(schedule.weekdays))
            if state in ('inside', 'outside') else ''
        ),
        'can_adjust': can_adjust(schedule, clock, time_zone),
    }


def central_schedule(central_id, *, using='default'):
    return CentralRouletteSchedule.objects.using(using).filter(
        central_id=central_id,
    ).first()


def update_central_schedule(
    *, central_id, actor, starts_at, ends_at, weekdays, expected_version,
):
    validate_schedule(starts_at, ends_at, weekdays)
    weekdays = sorted(weekdays)

    with distribution_transaction(
        'central_schedule', central_id=central_id,
    ):
        central = Central.objects.select_for_update().get(pk=central_id)
        companies = list(
            Company.objects.filter(central=central)
            .order_by('pk').select_for_update(of=('self',))
        )
        roulettes = list(
            ManualRouletteDistribution.objects.filter(company__central=central)
            .select_related('company__central').order_by('company_id')
            .select_for_update(of=('self',))
        )
        schedule = CentralRouletteSchedule.objects.filter(
            central=central,
        ).first()
        current_version = schedule.version if schedule else 0
        if current_version != expected_version:
            raise ScheduleConflict
        clock = timezone.now()

        old_values = (
            (schedule.starts_at, schedule.ends_at, schedule.weekdays)
            if schedule else (None, None, [])
        )
        new_values = (starts_at, ends_at, weekdays)
        if old_values == new_values:
            if schedule is None:
                schedule = CentralRouletteSchedule.objects.create(
                    central=central,
                )
            return schedule

        from distributions.roulette_audit import record_roulette_event

        old_schedule_states = {
            roulette.company_id: schedule_state(
                schedule, clock, roulette.company.time_zone,
            )
            for roulette in roulettes
        }
        if schedule is None:
            schedule = CentralRouletteSchedule(central=central)
        schedule.starts_at = starts_at
        schedule.ends_at = ends_at
        schedule.weekdays = weekdays
        schedule.version = current_version + 1
        schedule.save()

        before = {
            'schedule': {
                'starts_at': old_values[0].isoformat() if old_values[0] else None,
                'ends_at': old_values[1].isoformat() if old_values[1] else None,
                'weekdays': old_values[2],
            },
        }
        after = {
            'schedule': {
                'starts_at': starts_at.isoformat() if starts_at else None,
                'ends_at': ends_at.isoformat() if ends_at else None,
                'weekdays': weekdays,
            },
        }
        for roulette in roulettes:
            old_schedule_state = old_schedule_states[roulette.company_id]
            audit_schedule = old_schedule_state in ('inside', 'unrestricted')
            if audit_schedule:
                record_roulette_event(
                    roulette, actor,
                    roulette.control_events.model.Action.SCHEDULE,
                    before, after, source='admin',
                )
            new_schedule_state = schedule_state(
                schedule, clock, roulette.company.time_zone,
            )
            if roulette.is_active and (
                old_schedule_state in ('outside', 'invalid')
                or new_schedule_state in ('outside', 'invalid')
            ):
                roulette.is_active = False
                roulette.active_day = None
                roulette.version += 1
                roulette.control_generation += 1
                roulette.save(update_fields=[
                    'is_active', 'active_day', 'version', 'control_generation',
                ])
        return schedule
