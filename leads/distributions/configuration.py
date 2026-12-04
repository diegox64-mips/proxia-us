from django.utils import timezone

from clients.models import Company
from distributions.concurrency import (
    distribution_transaction,
    lock_central_shared,
)
from distributions.models import ManualRouletteDistribution, RouletteControlEvent
from distributions.roulette_audit import record_roulette_event
from distributions.schedule import can_adjust, central_schedule
from distributions.ta_rules import validate_minutes


class TAConfigurationConflict(Exception):
    pass


class TAWindowClosed(Exception):
    pass


def update_ta_configuration(company_id, expected_version, minutes, actor):
    if minutes is not None:
        validate_minutes(minutes)
    company_id_lookup = Company.objects.filter(pk=company_id).values(
        'central_id',
    ).first()
    if not company_id_lookup:
        raise Company.DoesNotExist
    with distribution_transaction(
        'ta_configuration',
        company_id=company_id,
        central_id=company_id_lookup['central_id'],
    ):
        lock_central_shared(company_id_lookup['central_id'])
        company = Company.objects.select_for_update(of=('self',)).get(pk=company_id)
        if company.central_id != company_id_lookup['central_id']:
            raise TAConfigurationConflict
        schedule = central_schedule(company.central_id)
        now = timezone.now()
        if not can_adjust(schedule, now, company.time_zone):
            raise TAWindowClosed
        if company.redistribution_version != expected_version:
            raise TAConfigurationConflict
        starting = minutes is not None and (
            company.redistribution is None or company.redistribution_activated_at is None
        )
        if company.redistribution != minutes or starting:
            roulette = ManualRouletteDistribution.objects.select_for_update(
                of=('self',),
            ).filter(
                company=company,
            ).first()
            before = {
                'minutes': company.redistribution,
                'activated_at': (
                    company.redistribution_activated_at.isoformat()
                    if company.redistribution_activated_at else None
                ),
            }
            company.redistribution = minutes
            if starting:
                company.redistribution_activated_at = now
            elif minutes is None:
                company.redistribution_activated_at = None
            company.redistribution_version += 1
            company.save(
                update_fields=[
                    "redistribution", "redistribution_version", "redistribution_activated_at",
                ],
                _ta_configuration=True,
            )
            if roulette is not None:
                record_roulette_event(
                    roulette, actor,
                    RouletteControlEvent.Action.TA_CONFIGURATION,
                    before, {
                        'minutes': minutes,
                        'activated_at': (
                            company.redistribution_activated_at.isoformat()
                            if company.redistribution_activated_at else None
                        ),
                    },
                )
        return company
