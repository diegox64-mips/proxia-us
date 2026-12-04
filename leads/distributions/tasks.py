import logging

import requests
from zoneinfo import ZoneInfo
from celery import shared_task
from django.db import OperationalError
from django.db.models import Q
from django.utils import timezone

from clients.models import Company
from chats.automation_protection import sensitive_reasons
from chats.models import Context
from distributions.models import LeadTAState, ManualRouletteDistribution
from distributions.concurrency import DistributionBusy, runtime_policy
from distributions.strategic import (
    first_transfer_is_after_ta_activation, first_transfer_is_today,
    maintain_company, roulette_is_running, ta_schedule_is_open,
)

logger = logging.getLogger(__name__)


@shared_task
def dispatch_ta_companies():
    company_ids = Company.objects.filter(
        Q(active=True) & (
            Q(redistribution__isnull=False) | Q(manual_roulette_enabled=True)
        ) | Q(leadtastate__status="waiting")
        | Q(manualroulettedistribution__is_active=True)
    ).values_list("pk", flat=True).distinct()
    for company_id in company_ids.iterator(chunk_size=100):
        process_ta_company.apply_async(args=[company_id], expires=14)


@shared_task
def process_ta_company(company_id):
    from django_redis import get_redis_connection

    redis = get_redis_connection("default")
    lock = redis.lock(
        f"ta:round:{company_id}", timeout=60, blocking=False,
    )
    try:
        acquired = lock.acquire(blocking=False)
    except Exception:
        logger.exception("Could not acquire TA round lock for company %s", company_id)
        return 0
    if not acquired:
        return 0
    try:
        return maintain_company(company_id, policy=runtime_policy())
    except DistributionBusy:
        logger.info("ta_round_deferred company_id=%s", company_id)
        return 0
    except OperationalError:
        logger.exception("TA database contention for company %s", company_id)
        return 0
    finally:
        try:
            lock.release()
        except Exception:
            logger.exception("Could not release TA round lock for company %s", company_id)


@shared_task(autoretry_for=(requests.RequestException,), retry_backoff=True, retry_kwargs={"max_retries": 3})
def send_assignment_push(lead_id, operator_id, assignment_revision, cycle_id, generation):
    lead = Context.objects.filter(pk=lead_id).first()
    if not lead or lead.responsible_id != operator_id:
        return False
    if lead.assignment_revision != assignment_revision or lead.manual_distribution_protected:
        return False
    state = LeadTAState.objects.filter(lead_id=lead_id).first()
    if not state or (
        str(state.cycle_id) != str(cycle_id)
        or state.generation != generation
        or state.status != "waiting"
    ):
        return False
    now = timezone.now()
    company = state.company
    local_today = timezone.localtime(now, timezone=ZoneInfo(company.time_zone)).date()
    if (
        timezone.localtime(lead.created_date, timezone=ZoneInfo(company.time_zone)).date() != local_today
        or state.admitted_on != local_today
        or not first_transfer_is_today(lead, now)
    ):
        return False
    if state.minutes is not None and (
        not first_transfer_is_after_ta_activation(lead, state.company, now)
        or not ta_schedule_is_open(state.company, now)
    ):
        return False
    manual_cycle = state.authority == "roulette" and state.queue_kind == "manual"
    if state.company.manual_roulette_enabled or state.authority == "roulette":
        roulette = ManualRouletteDistribution.objects.filter(company=state.company).first()
        if manual_cycle:
            if not state.company.manual_roulette_enabled or not roulette:
                return False
        elif not roulette_is_running(state.company, roulette, now) or (
            state.authority == "roulette"
            and state.generation != roulette.control_generation
        ):
            return False
    if sensitive_reasons(lead):
        return False
    from distributions.helper import send_push_notification

    operator = lead.responsible
    if not operator or not operator.is_active:
        return False
    status_code = send_push_notification(operator, lead)
    if status_code == 429 or (status_code is not None and status_code >= 500):
        raise requests.HTTPError("Temporary push delivery failure")
    return status_code is not None and 200 <= status_code < 300
