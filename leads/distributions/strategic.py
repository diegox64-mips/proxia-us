import uuid
import logging
from datetime import datetime, timedelta
from itertools import zip_longest
from time import monotonic
from zoneinfo import ZoneInfo

from django.db import OperationalError, transaction
from django.db.models import F, Q
from django.utils import timezone

from chats.automation_protection import sensitive_candidates, sensitive_reasons
from chats.lead_entry_filters import is_invalid_netiv_name
from chats.models import Context
from clients.models import (
    AutomaticDistributionUser,
    Central,
    Company,
    User,
)
from distributions.concurrency import (
    DistributionBusy,
    distribution_transaction,
    lock_central_shared,
    runtime_policy,
)
from distributions.models import (
    CampaignFacebookDistribution,
    LeadTAState,
    LeadTransferLog,
    ManualRouletteDistribution,
    ManualRoulettePriority,
    StrategicRouletteAttempt,
    WhatsappDistributionUser,
    LandingPageDistribution,
)
from distributions.ta_rules import (
    MAX_DELIVERIES,
    TAAction,
    deadline,
    decide_ta,
    next_slot,
)
from distributions.ta_audit import (
    close_replaced_ta_audit,
    sync_ta_audit,
)

logger = logging.getLogger(__name__)


def _team_clock(company, instant):
    return timezone.localtime(instant, ZoneInfo(company.time_zone))


def current_origin(lead):
    if lead.strategic_origin == "netiv" and lead.provider == "netiv_ia" and (
        lead.netiv_conversation_id or lead.netiv_contact_id
    ):
        return "netiv"
    if lead.provider in ("netiv_ia", "netiv_sync"):
        return "unknown"
    return lead.strategic_origin


def origin_is_allowed(lead):
    origin = current_origin(lead)
    if origin == "netiv":
        return not is_invalid_netiv_name(lead.name)
    return origin in {"meta", "imported", "manual"} and not lead.do_not_redistribute


def roulette_is_running(company, roulette, now):
    if not (
        roulette and company.active and company.manual_roulette_enabled
        and roulette.is_active
    ):
        return False
    local_now = _team_clock(company, now)
    active_day = roulette.active_day or (
        _team_clock(company, roulette.activated_at).date() if roulette.activated_at else None
    )
    if active_day != local_now.date():
        return False
    from distributions.schedule import central_schedule, schedule_state

    schedule = central_schedule(company.central_id)
    state = schedule_state(schedule, now, company.time_zone)
    if state in ('outside', 'invalid'):
        return False
    if state == 'unrestricted':
        return bool(
            roulette.activated_at
            and _team_clock(company, roulette.activated_at).date() == local_now.date()
        )
    return state == 'inside'


def first_transfer_is_today(lead, now, *, allow_first=False):
    company = lead.company
    local_today = _team_clock(company, now).date() if company else timezone.localtime(now).date()
    first = lead.transfers.filter(event_kind="movement").order_by(
        "created_date", "pk",
    ).values_list("created_date", flat=True).first()
    if first is not None:
        return (timezone.localtime(first, ZoneInfo(company.time_zone)).date()
                if company else timezone.localtime(first).date()) == local_today
    # Missing history must not turn an existing portfolio into today's leads.
    return bool(
        allow_first and lead.responsible_id is None
        and not lead.strategic_transferred and lead.assigned_at is None
    )


def ta_is_enabled_since(company, now):
    activated_at = company.redistribution_activated_at
    return bool(
        company.redistribution is not None and company.redistribution >= 5
        and activated_at is not None and activated_at <= now
    )


def ta_schedule_is_open(company, now):
    from distributions.schedule import central_schedule, schedule_state

    return schedule_state(central_schedule(company.central_id), now, company.time_zone) == "inside"


def first_transfer_is_after_ta_activation(lead, company, now, *, allow_first=False):
    if not ta_is_enabled_since(company, now):
        return False
    first = lead.transfers.filter(event_kind="movement").order_by(
        "created_date", "pk",
    ).values_list("created_date", flat=True).first()
    if first is not None:
        today = _team_clock(company, now).date()
        first_local = _team_clock(company, first)
        return first_local.date() == today and company.redistribution_activated_at <= first <= now
    return first_transfer_is_today(lead, now, allow_first=allow_first)


def _eligible_initial(lead, company, now):
    local_today = _team_clock(company, now).date()
    return bool(
        lead.company_id == company.pk
        and lead.central_id == company.central_id
        and company.active
        and lead.responsible_id is None
        and _team_clock(company, lead.created_date).date() == local_today
        and lead.status == "1"
        and lead.first_response is None
        and lead.condition_id is None
        and lead.end_condition_id is None
        and not lead.strategic_transferred
        and not lead.manual_distribution_protected
        and first_transfer_is_today(lead, now, allow_first=True)
        and origin_is_allowed(lead)
        and not sensitive_reasons(lead)
    )


def _candidate_ids(company_id, limit=100):
    company = Company.objects.filter(pk=company_id).first()
    if not company:
        return []
    now = timezone.now()
    local_now = _team_clock(company, now)
    day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    netiv = Q(strategic_origin="netiv", provider="netiv_ia") & (
        Q(netiv_conversation_id__isnull=False) | Q(netiv_contact_id__isnull=False)
    )
    eligible_netiv = (
        netiv & Q(name__isnull=False)
        & ~Q(name__regex=r"^[0-9[:space:]+()./-]*$")
    )
    eligible_other = (
        ~Q(provider__in=["netiv_ia", "netiv_sync"])
        & Q(do_not_redistribute=False)
        & Q(strategic_origin__in=["meta", "imported", "manual"])
    )
    queryset = sensitive_candidates(Context.objects.filter(
        eligible_netiv | eligible_other,
        company_id=company_id,
        responsible__isnull=True,
        created_date__gte=day_start,
        created_date__lt=day_end,
        status="1",
        first_response__isnull=True,
        condition__isnull=True,
        end_condition__isnull=True,
        strategic_transferred=False,
        manual_distribution_protected=False,
        ta_state__isnull=True,
    ))
    return list(
        queryset.order_by("created_date", "pk")
        .values_list("pk", flat=True)[:limit]
    )


def _next_user(queue, company):
    valid = {"is_active": True, "company": company, "groups__name": "operadores"}
    user = queue.users.filter(**valid).order_by("pk").first()
    if user:
        queue.users.remove(user)
        return user
    base_users = list(queue.base_users.filter(**valid).order_by("pk"))
    if not base_users:
        return None
    queue.users.add(*base_users)
    user = base_users[0]
    queue.users.remove(user)
    return user


def _legacy_target_locked(lead, company):
    """Select a destination without mutating Context or triggering side effects."""
    queue = None
    kind = ""
    if lead.provider == "fb_mkt" and company.campaign_on_duty:
        queue = CampaignFacebookDistribution.objects.filter(
            central_id=company.central_id,
            company=company,
        ).filter(Q(fbid=lead.campaign) | Q(name=lead.campaign)).order_by("pk").first()
        kind = "facebook_campaign"
    elif lead.provider == "site" and company.landingpages_on_duty:
        queue = LandingPageDistribution.objects.filter(
            central_id=company.central_id,
            company=company,
        ).filter(Q(url=lead.campaign) | Q(name=lead.campaign)).order_by("pk").first()
        kind = "landing_page"
    elif lead.provider == "whatsapp-bot" and company.whatsapp_on_duty:
        queue = WhatsappDistributionUser.objects.filter(
            central_id=company.central_id,
            company=company,
        ).order_by("pk").first()
        kind = "whatsapp"

    if queue:
        user = _next_user(queue, company)
        return user, kind, queue.pk

    if not company.on_duty:
        return None, "", None
    queue = AutomaticDistributionUser.objects.filter(
        company=company,
    ).order_by("pk").first()
    if not queue:
        return None, "", None
    eligible = User.objects.filter(
        company=company, is_active=True, groups__name="operadores",
        on_duty=True,
    ).order_by("pk")
    user = eligible.exclude(pk__in=queue.users.all()).first()
    if not user:
        queue.users.clear()
        user = eligible.first()
    if user:
        queue.users.add(user)
    return user, "sequential", queue.pk


def _record_event(
    lead, *, event_kind, source, reason_code="", reason="",
    to_user=None, to_user_id=None, to_company=None, actor=None, transfer_type="operator",
    operation_key=None, cycle_id=None, deliveries=None, generation=None,
    from_user_id=None,
):
    return LeadTransferLog.objects.create(
        central_id=lead.central_id,
        company_id=lead.company_id,
        lead=lead,
        from_user_id=from_user_id,
        to_user_id=to_user_id if to_user_id is not None else getattr(to_user, "pk", None),
        to_company=to_company,
        performed_by=actor,
        transfer_type=transfer_type,
        event_kind=event_kind,
        source=source,
        reason_code=reason_code,
        reason=reason[:255],
        cycle_id=cycle_id,
        round_number=deliveries,
        control_generation=generation,
        operation_key=operation_key,
    )


def _cancel_state_locked(lead, state, *, source, code, description):
    if not state or state.status != "waiting":
        return False
    key = f"stop:{state.cycle_id}:{state.generation}:{state.revision}"
    _record_event(
        lead,
        event_kind="decision",
        source=source,
        reason_code=code,
        reason=description,
        to_user_id=lead.responsible_id,
        from_user_id=lead.responsible_id,
        transfer_type="operator" if lead.responsible_id else "pool",
        operation_key=key,
        cycle_id=state.cycle_id,
        deliveries=state.deliveries,
        generation=state.generation,
    )
    state.status = "cancelled"
    state.closed_at = timezone.now()
    state.revision += 1
    state.save(update_fields=["status", "closed_at", "revision"])
    sync_ta_audit(lead, state, reason=description)
    return True


def _register_attempt(
    *, roulette, lead, state, key, now, result, log=None,
    position=None, operator=None,
):
    business_day = _team_clock(state.company, now).date() if state else timezone.localtime(now).date()
    return StrategicRouletteAttempt.objects.create(
        roulette=roulette,
        lead=lead,
        operation_key=key,
        cycle_id=state.cycle_id,
        state_revision=state.revision,
        generation=state.generation,
        business_day=business_day,
        priorities_revision=roulette.priorities_revision if roulette else 0,
        position=position,
        operator=operator,
        operator_name=operator.get_full_name() if operator else "",
        result=result,
        transfer_log=log,
    )


def _set_owner_locked(lead, operator):
    lead.responsible = operator
    lead.strategic_transferred = True
    lead.assignment_revision += 1
    lead.assigned_at = timezone.now()
    lead.save(update_fields=[
        "responsible", "strategic_transferred", "assignment_revision", "assigned_at",
    ])


def manual_assign_operator_locked(lead, company, roulette, state, user, actor):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("A transferencia manual exige uma transacao.")
    previous_owner = lead.responsible_id
    if previous_owner == user.pk:
        _record_event(
            lead, event_kind="decision", source="manual",
            reason_code="same_owner",
            reason="Transferencia sem troca de corretor; prazo TA preservado.",
            to_user=user, from_user_id=previous_owner, actor=actor,
        )
        return

    now = timezone.now()
    local_today = _team_clock(company, now).date()
    schedule_open = ta_schedule_is_open(company, now)
    created_today = _team_clock(company, lead.created_date).date() == local_today
    today = (
        created_today
        and first_transfer_is_today(lead, now, allow_first=True)
        and (state is None or state.admitted_on == local_today)
    )
    after_activation = first_transfer_is_after_ta_activation(
        lead, company, now, allow_first=True,
    )
    admitted = bool(
        company.active and company.manual_roulette_enabled and roulette is not None
        and after_activation and schedule_open and today
        and lead.status == "1" and lead.first_response is None
        and lead.condition_id is None and lead.end_condition_id is None
        and not lead.do_not_redistribute and not sensitive_reasons(lead)
    )
    _cancel_state_locked(
        lead, state, source="manual", code="manual_transfer",
        description="Transferencia manual; ciclo TA anterior encerrado.",
    )
    lead.responsible = user
    lead.status = "1"
    lead.manual_distribution_protected = not admitted
    lead.strategic_transferred = True
    lead.save(
        update_fields=[
            "responsible", "status", "manual_distribution_protected",
            "strategic_transferred",
        ],
        _manual_ta_admission=admitted,
    )
    now = lead.assigned_at
    if admitted:
        position = roulette.priorities.filter(
            is_current=True, operator=user,
        ).order_by("position").values_list("position", flat=True).first()
        state, _ = LeadTAState.objects.update_or_create(
            lead=lead,
            defaults={
                "company": company, "cycle_id": uuid.uuid4(),
                "revision": state.revision + 1 if state else 0,
                "authority": "roulette",
                "generation": roulette.control_generation,
                "deliveries": 1, "status": "waiting",
                "admitted_on": local_today, "origin_snapshot": current_origin(lead),
                "owner_id_snapshot": user.pk,
                "assignment_revision": lead.assignment_revision,
                "position": position,
                "priorities_revision": roulette.priorities_revision,
                "queue_kind": "manual", "queue_id": roulette.pk,
                "minutes": company.redistribution, "delivered_at": now,
                "due_at": deadline(now, company.redistribution), "closed_at": None,
            },
        )
        sync_ta_audit(lead, state, start=True, delivery_user=user)
    reason_code = "manual_transfer"
    reason = "Transferencia manual para corretor; primeira entrega TA."
    if not created_today:
        reason_code = "outside_business_day"
        reason = "Lead criado antes do dia atual; transferencia manual nao o inclui no TA."
    elif not after_activation:
        reason_code = "ta_activation_cutoff"
        reason = (
            "Primeira entrega anterior a ativacao do TA, fora do dia atual "
            "ou com historico incompleto; transferencia nao reabre o ciclo."
        )
    elif not today:
        reason_code = "outside_business_day"
        reason = "Ciclo TA anterior ao dia atual; transferencia manual nao o reabre."
    elif not company.manual_roulette_enabled or roulette is None:
        reason_code = "roulette_stopped"
        reason = "Configuracao de prioridades da roleta indisponivel; transferencia manual fora do TA."
    elif not schedule_open:
        reason_code = "schedule_ended"
        reason = "Fora do horario programado da Central; transferencia manual fora do TA."
    elif not admitted:
        reason = "Transferencia manual para corretor ja atendido ou protegido; fora do TA."
    _record_event(
        lead, event_kind="movement", source="manual",
        reason_code=reason_code, reason=reason,
        to_user=user, from_user_id=previous_owner, actor=actor,
        cycle_id=state.cycle_id if admitted else None,
        deliveries=1 if admitted else None,
        generation=state.generation if admitted else None,
    )


def manual_transfer_context_to_pool(lead_id, actor, *, expected_company_id=None):
    preview = Context.objects.filter(pk=lead_id).values(
        "company_id", "central_id",
    ).first()
    if not preview:
        return False
    company_ids = [preview["company_id"]] if preview["company_id"] else []
    with distribution_transaction(
        'manual_transfer_to_pool',
        company_id=preview['company_id'],
        central_id=preview['central_id'],
    ):
        lock_central_shared(preview["central_id"])
        list(
            Company.objects.filter(pk__in=company_ids)
            .order_by("pk").select_for_update(of=('self',))
        )
        roulette = None
        if company_ids:
            roulette = ManualRouletteDistribution.objects.select_for_update(
                of=('self',),
            ).filter(
                company_id=company_ids[0],
            ).first()
        lead = Context.objects.select_for_update().filter(
            pk=lead_id, central_id=preview["central_id"],
            company_id=preview["company_id"],
        ).first()
        if not lead or (
            expected_company_id is not None
            and lead.company_id != expected_company_id
        ):
            return False
        state = LeadTAState.objects.select_for_update().filter(lead=lead).first()
        now = timezone.now()
        previous_owner = lead.responsible_id
        previous_company = lead.company_id
        changed = previous_owner is not None
        lead.responsible = None
        lead.manual_distribution_protected = True
        lead.strategic_transferred = True
        if changed:
            lead.assignment_revision += 1
            lead.assigned_at = now
        lead.status = "1"
        lead.save(update_fields=[
            "responsible", "manual_distribution_protected",
            "strategic_transferred", "status", "assignment_revision",
            "assigned_at",
        ])
        if state and state.status == "waiting":
            state.status = "cancelled"
            state.closed_at = now
            state.revision += 1
            state.save(update_fields=["status", "closed_at", "revision"])
            sync_ta_audit(
                lead, state,
                reason="Transferencia manual para o gestor.",
            )
        key = f"manual-pool:{lead.pk}:{lead.assignment_revision}:{now.timestamp()}"
        _record_event(
            lead, event_kind="movement" if changed else "decision",
            source="manual", reason_code="manual_transfer",
            reason="Transferência manual para a carteira do gestor.",
            to_user_id=None, actor=actor, transfer_type="pool",
            operation_key=key, from_user_id=previous_owner,
        )
        return True


def _initial_locked(company, roulette, lead, now, *, send_notification):
    local_today = _team_clock(company, now).date()
    if LeadTAState.objects.filter(lead=lead).exists():
        return True
    if not _eligible_initial(lead, company, now):
        return False
    if company.redistribution is not None and company.redistribution < 5:
        return True
    running = roulette_is_running(company, roulette, now)
    ta_minutes = (
        company.redistribution
        if ta_is_enabled_since(company, now) and ta_schedule_is_open(company, now)
        else None
    )
    if running:
        slots = list(
            roulette.priorities.filter(is_current=True)
            .select_related("operator").order_by("position")
        )
        if not slots:
            return True
        positions = [slot.position for slot in slots]
        position = roulette.next_position
        slot = next((item for item in slots if item.position == position), slots[0])
        roulette.next_position = slots[(slots.index(slot) + 1) % len(slots)].position
        roulette.save(update_fields=["next_position"])
        user = slot.operator if (
            slot.operator_id and slot.operator.is_active
            and slot.operator.company_id == company.pk
            and slot.operator.groups.filter(name="operadores").exists()
        ) else None
        if not roulette_is_running(company, roulette, timezone.now()):
            transaction.set_rollback(True)
            return True
        cycle_id = uuid.uuid4()
        state = LeadTAState.objects.create(
            lead=lead, company=company, cycle_id=cycle_id,
            authority="roulette", generation=roulette.control_generation,
            deliveries=1 if user else 0, admitted_on=local_today,
            origin_snapshot=current_origin(lead), owner_id_snapshot=user.pk if user else None,
            assignment_revision=lead.assignment_revision,
            position=slot.position, priorities_revision=roulette.priorities_revision,
            queue_kind="roulette", queue_id=roulette.pk,
            minutes=ta_minutes,
            delivered_at=now if user else None,
            due_at=deadline(now, ta_minutes) if user and ta_minutes else None,
            status="waiting",
        )
        key = f"initial:{roulette.pk}:{lead.pk}:{local_today}:{roulette.priorities_revision}"
        if user:
            _set_owner_locked(lead, user)
            state.assignment_revision = lead.assignment_revision
            state.save(update_fields=["assignment_revision"])
            log = _record_event(
                lead, event_kind="movement", source="roulette",
                to_user=user, cycle_id=state.cycle_id, deliveries=1,
                generation=state.generation, operation_key=key,
            )
            _register_attempt(
                roulette=roulette, lead=lead, state=state, key=key,
                now=now, result="assigned", log=log,
                position=slot.position, operator=user,
            )
            sync_ta_audit(
                lead, state, start=True, delivery_user=user,
            )
            if send_notification:
                _enqueue_push(lead, user, state)
        else:
            log = _record_event(
                lead, event_kind="decision", source="roulette",
                reason_code="empty_or_invalid_slot",
                reason="O próximo slot está vazio ou indisponível.",
                transfer_type="pool", cycle_id=state.cycle_id,
                deliveries=0, generation=state.generation,
                operation_key=key,
            )
            state.status = "cancelled"
            state.closed_at = now
            state.save(update_fields=["status", "closed_at"])
            _register_attempt(
                roulette=roulette, lead=lead, state=state, key=key,
                now=now, result="empty", log=log, position=slot.position,
            )
            sync_ta_audit(
                lead, state, start=True,
                reason="Slot vazio ou corretor indisponivel.",
            )
        return True

    if company.manual_roulette_enabled:
        return True
    if not company.redistribution:
        return False
    user, kind, queue_id = _legacy_target_locked(lead, company)
    cycle_id = uuid.uuid4()
    state = LeadTAState.objects.create(
        lead=lead, company=company, cycle_id=cycle_id,
        authority="legacy", generation=0, deliveries=1 if user else 0,
        admitted_on=local_today, origin_snapshot=current_origin(lead),
        owner_id_snapshot=user.pk if user else None,
        assignment_revision=lead.assignment_revision,
        queue_kind=kind, queue_id=queue_id,
        minutes=ta_minutes,
        delivered_at=now if user else None,
        due_at=deadline(now, ta_minutes) if user and ta_minutes else None,
        status="waiting" if user else "cancelled",
        closed_at=None if user else now,
    )
    key = f"initial:legacy:{lead.pk}:{local_today}"
    if not user:
        _record_event(
            lead, event_kind="decision", source="ta_legacy",
            reason_code="no_valid_destination",
            reason="Nenhuma distribuição habilitada tem destinatário válido.",
            transfer_type="pool", operation_key=key, cycle_id=state.cycle_id,
        )
        sync_ta_audit(
            lead, state, start=True,
            reason="Nenhum destinatario valido.",
        )
        return True
    _set_owner_locked(lead, user)
    state.assignment_revision = lead.assignment_revision
    state.save(update_fields=["assignment_revision"])
    log = _record_event(
        lead, event_kind="movement", source=f"ta_{kind}",
        to_user=user, cycle_id=state.cycle_id, deliveries=1,
        operation_key=key,
    )
    _register_attempt(
        roulette=None, lead=lead, state=state, key=key,
        now=now, result="assigned", log=log, operator=user,
    )
    sync_ta_audit(lead, state, start=True, delivery_user=user)
    if send_notification:
        _enqueue_push(lead, user, state)
    return True


def _enqueue_push(lead, user, state):
    arguments = (
        lead.pk, user.pk, lead.assignment_revision,
        str(state.cycle_id), state.generation,
    )

    def enqueue():
        try:
            from distributions.tasks import send_assignment_push
            send_assignment_push.delay(*arguments)
        except Exception:
            import logging
            logging.getLogger(__name__).exception(
                "Could not enqueue assignment push for lead %s", lead.pk,
            )

    transaction.on_commit(enqueue)


def route_initial_lead(
    context_id, *, send_notification=True, background=False, policy=None,
):
    preview = Context.objects.filter(pk=context_id).values(
        "company_id", "central_id",
    ).first()
    if not preview:
        return True
    if not preview["company_id"]:
        scope = (
            distribution_transaction(
                'route_initial_lead', central_id=preview['central_id'],
                background=True, policy=policy,
            )
            if background else transaction.atomic()
        )
        with scope:
            lock_central_shared(preview["central_id"])
            lead = Context.objects.select_for_update().filter(pk=context_id).first()
            if not lead:
                return True
            if lead.company_id is not None:
                return True
            reasons = sensitive_reasons(lead)
            if reasons or lead.manual_distribution_protected:
                state = LeadTAState.objects.select_for_update().filter(
                    lead=lead, status="waiting",
                ).first()
                _cancel_state_locked(
                    lead, state, source="distribution",
                    code="sensitive_case" if reasons else "manual_transfer",
                    description=(
                        "Automação bloqueada por reserva, anexo ou COMPROU."
                        if reasons else "Automação bloqueada por transferência manual."
                    ),
                )
                return True
        return False
    scope = (
        distribution_transaction(
            'route_initial_lead', company_id=preview['company_id'],
            central_id=preview['central_id'], background=True, policy=policy,
        )
        if background else transaction.atomic()
    )
    with scope:
        lock_central_shared(preview["central_id"])
        company = Company.objects.select_for_update(of=('self',)).filter(
            pk=preview["company_id"], central_id=preview["central_id"],
        ).first()
        if not company:
            return True
        roulette = ManualRouletteDistribution.objects.select_for_update(
            of=('self',),
        ).filter(
            company_id=company.pk,
        ).first()
        lead = Context.objects.select_for_update().filter(
            pk=context_id, company_id=company.pk, central_id=company.central_id,
        ).first()
        if not lead:
            return True
        state = LeadTAState.objects.select_for_update().filter(lead=lead).first()
        now = timezone.now()
        reasons = sensitive_reasons(lead)
        if reasons:
            _cancel_state_locked(
                lead, state, source="ta",
                code="sensitive_case",
                description="Automação bloqueada por reserva, anexo ou COMPROU.",
            )
            return True
        if lead.manual_distribution_protected:
            _cancel_state_locked(
                lead, state, source="ta", code="manual_transfer",
                description="Automação bloqueada por transferência manual.",
            )
            return True
        handled = _initial_locked(
            company, roulette, lead, now, send_notification=send_notification,
        )
        if handled:
            return True
        if (
            roulette_is_running(company, roulette, now)
            or company.redistribution is not None
        ):
            return True
        return False


def handle_automatic_distribution(context, *, send_notification=True):
    """Return True when an automatic caller must stop or was handled here."""
    if not context or not context.pk:
        return False
    return route_initial_lead(context.pk, send_notification=send_notification)


def process_due_state(lead_id, *, background=False, policy=None):
    preview = Context.objects.filter(pk=lead_id).values(
        "company_id", "central_id",
    ).first()
    if not preview or not preview["company_id"]:
        return False
    scope = (
        distribution_transaction(
            'process_due_state', company_id=preview['company_id'],
            central_id=preview['central_id'], background=True, policy=policy,
        )
        if background else transaction.atomic()
    )
    with scope:
        lock_central_shared(preview["central_id"])
        company = Company.objects.select_for_update(of=('self',)).filter(
            pk=preview["company_id"], central_id=preview["central_id"],
        ).first()
        if not company:
            return False
        roulette = ManualRouletteDistribution.objects.select_for_update(
            of=('self',),
        ).filter(
            company_id=company.pk,
        ).first()
        lead = Context.objects.select_for_update().filter(
            pk=lead_id, company_id=company.pk, central_id=company.central_id,
        ).first()
        if not lead:
            return False
        state = LeadTAState.objects.select_for_update().filter(lead=lead).first()
        if not state or state.status != "waiting":
            return False
        manual_cycle = (
            state.authority == "roulette" and state.queue_kind == "manual"
        )
        now = timezone.now()
        local_today = _team_clock(company, now).date()
        if not company.active:
            return _cancel_state_locked(
                lead, state, source="ta", code="company_inactive",
                description="Automação encerrada porque a equipe foi desativada.",
            )
        if _team_clock(company, lead.created_date).date() != local_today:
            return _cancel_state_locked(
                lead, state, source="ta", code="outside_business_day",
                description="Lead criado fora do dia atual; ciclo TA encerrado sem mover o responsavel.",
            )
        if state.admitted_on != local_today or not first_transfer_is_today(lead, now):
            return _cancel_state_locked(
                lead, state, source="ta", code="outside_business_day",
                description="Primeira transferencia fora do dia atual ou sem historico seguro; carteira preservada.",
            )
        if not first_transfer_is_after_ta_activation(lead, company, now):
            return _cancel_state_locked(
                lead, state, source="ta", code="ta_activation_cutoff",
                description="Entrega anterior a ativacao atual do TA ou TA sem ativacao valida; carteira preservada.",
            )
        if sensitive_reasons(lead):
            return _cancel_state_locked(
                lead, state, source="ta", code="sensitive_case",
                description="Automação bloqueada por reserva, anexo ou COMPROU.",
            )
        if lead.manual_distribution_protected:
            return _cancel_state_locked(
                lead, state, source="ta", code="manual_transfer",
                description="Automação bloqueada por transferência manual.",
            )
        if (
            lead.responsible_id != state.owner_id_snapshot
            or lead.assignment_revision != state.assignment_revision
            or lead.status != "1" or lead.first_response
            or lead.condition_id or lead.end_condition_id
        ):
            return _cancel_state_locked(
                lead, state, source="ta", code="state_changed",
                description="O lead foi visualizado, atendido ou alterado.",
            )

        from distributions.schedule import central_schedule, schedule_state

        schedule = central_schedule(company.central_id)
        if (
            schedule_state(schedule, now, company.time_zone) != "inside"
        ):
            return _cancel_state_locked(
                lead, state, source="ta", code="schedule_ended",
                description=(
                    "Janela da roleta encerrada; lead mantido com o corretor."
                ),
            )

        if company.redistribution is not None and company.redistribution < 5:
            return False
        running = roulette_is_running(company, roulette, now)
        if manual_cycle and (
            not company.manual_roulette_enabled or roulette is None
        ):
            return _cancel_state_locked(
                lead, state, source="ta", code="roulette_unavailable",
                description="As prioridades da roleta foram removidas; carteira preservada.",
            )
        if (
            state.authority == "roulette" and not manual_cycle
            and (
                not running or state.generation != roulette.control_generation
            )
        ):
            return _cancel_state_locked(
                lead, state, source="ta", code="roulette_stopped",
                description="Roleta parada ou geracao encerrada; carteira preservada.",
            )
        roulette_continues = (
            manual_cycle or (
                running and state.authority == "roulette"
                and state.generation == roulette.control_generation
            )
        )
        takeover = running and state.authority == "legacy"
        if takeover:
            if company.redistribution is None:
                return False
            close_replaced_ta_audit(state, now)
            # The current owner becomes delivery one of the new roulette cycle.
            state.cycle_id = uuid.uuid4()
            state.authority = "roulette"
            state.generation = roulette.control_generation
            state.deliveries = 1
            state.revision += 1
            state.minutes = company.redistribution
            state.delivered_at = now
            state.due_at = deadline(state.delivered_at, state.minutes)
            slots = list(
                roulette.priorities.filter(is_current=True).order_by("position")
            )
            matches = [slot for slot in slots if slot.operator_id == lead.responsible_id]
            state.position = matches[0].position if len(matches) == 1 else None
            state.priorities_revision = roulette.priorities_revision
            state.owner_id_snapshot = lead.responsible_id
            state.assignment_revision = lead.assignment_revision
            state.save()
            key = f"takeover:{state.cycle_id}:{roulette.control_generation}"
            log = _record_event(
                lead, event_kind="takeover", source="roulette",
                reason_code="roulette_took_control",
                reason="Roleta assumiu o ciclo, mantendo o corretor.",
                to_user_id=lead.responsible_id,
                from_user_id=lead.responsible_id,
                cycle_id=state.cycle_id, deliveries=1,
                generation=state.generation, operation_key=key,
            )
            _register_attempt(
                roulette=roulette, lead=lead, state=state, key=key,
                now=now, result="takeover", log=log, position=state.position,
            )
            sync_ta_audit(
                lead, state, start=True,
                delivery_user=lead.responsible, inherited=True,
            )
            return True

        action = decide_ta(
            sensitive=False, manually_protected=False,
            still_owned=True, attended=False, cycle_open=True,
            ta_enabled=company.redistribution is not None,
            takeover_required=False, now=now, due_at=state.due_at,
            deliveries=state.deliveries, target_id=None,
            target_available=None, current_operator_id=lead.responsible_id,
        )
        if action in (TAAction.WAIT, TAAction.STOP):
            return False

        if action == TAAction.RETURN:
            user = None
            slot = None
            queue_kind = ""
            queue_id = None
        elif state.authority == "roulette" and not roulette_continues:
            user = None
            slot = None
            queue_kind = "roulette"
            queue_id = state.queue_id
        elif running or manual_cycle:
            slots = list(
                roulette.priorities.filter(is_current=True)
                .select_related("operator").order_by("position")
            )
            same_revision = state.priorities_revision == roulette.priorities_revision
            slot = next_slot(
                slots, lead.responsible_id, state.position, same_revision,
            )
            # A manual recipient outside the slots enters at the saved pointer.
            if state.queue_kind == "manual" and state.position is None:
                slot = next(
                    (item for item in slots if item.position == roulette.next_position),
                    slots[0] if slots else None,
                )
            user = (
                slot.operator if slot and slot.operator_id
                and slot.operator.is_active
                and slot.operator.company_id == company.pk
                and slot.operator.groups.filter(name="operadores").exists()
                else None
            )
            queue_kind = "manual" if manual_cycle else "roulette"
            queue_id = roulette.pk
        else:
            user, queue_kind, queue_id = _legacy_target_locked(lead, company)
            slot = None

        if (
            state.authority == "roulette" and not manual_cycle and running
            and not roulette_is_running(
            company, roulette, timezone.now(),
            )
        ):
            return _cancel_state_locked(
                lead, state, source="ta", code="schedule_ended",
                description="Janela da roleta encerrada; lead mantido com o corretor.",
            )
        if user and user.pk == lead.responsible_id:
            user = None
        if action == TAAction.RETURN or not user:
            key = f"ta:{state.cycle_id}:{state.generation}:{state.revision}"
            closure_reason = (
                "Limite de tres entregas atingido; lead devolvido ao gestor."
                if state.deliveries >= MAX_DELIVERIES
                else "Roleta interrompida; lead devolvido ao gestor."
                if state.authority == "roulette" and not roulette_continues
                else "Sem proximo corretor valido; lead devolvido ao gestor."
            )
            _record_event(
                lead, event_kind="movement" if lead.responsible_id else "decision",
                source="ta_roulette" if running or manual_cycle else "ta_legacy",
                reason_code=(
                    "max_deliveries" if state.deliveries >= MAX_DELIVERIES
                    else "roulette_stopped" if state.authority == "roulette" and not roulette_continues
                    else "no_valid_destination"
                ),
                reason=closure_reason,
                to_user=None, transfer_type="pool", operation_key=key,
                cycle_id=state.cycle_id, deliveries=state.deliveries,
                generation=state.generation, from_user_id=lead.responsible_id,
            )
            lead.responsible = None
            lead.strategic_transferred = True
            lead.assignment_revision += 1
            lead.assigned_at = now
            lead.save(update_fields=[
                "responsible", "strategic_transferred",
                "assignment_revision", "assigned_at",
            ])
            state.status = "completed"
            state.closed_at = now
            state.owner_id_snapshot = None
            state.assignment_revision = lead.assignment_revision
            state.revision += 1
            state.save(update_fields=[
                "status", "closed_at", "owner_id_snapshot",
                "assignment_revision", "revision",
            ])
            sync_ta_audit(lead, state, reason=closure_reason)
            return True

        old_cycle = state.cycle_id
        old_revision = state.revision
        key = f"ta:{old_cycle}:{state.generation}:{old_revision}"
        previous_owner = lead.responsible_id
        _set_owner_locked(lead, user)
        state.deliveries += 1
        state.revision += 1
        state.owner_id_snapshot = user.pk
        state.assignment_revision = lead.assignment_revision
        state.position = slot.position if slot else None
        state.priorities_revision = roulette.priorities_revision if (
            running or manual_cycle
        ) else 0
        state.queue_kind = "manual" if manual_cycle else queue_kind
        state.queue_id = roulette.pk if manual_cycle else queue_id
        state.delivered_at = now
        state.minutes = company.redistribution
        state.due_at = deadline(now, company.redistribution)
        state.save()
        log = _record_event(
            lead, event_kind="movement",
            source="ta_roulette" if running or manual_cycle else f"ta_{queue_kind}",
            to_user=user, cycle_id=state.cycle_id,
            deliveries=state.deliveries, generation=state.generation,
            operation_key=key, from_user_id=previous_owner,
        )
        _register_attempt(
            roulette=roulette if running or manual_cycle else None,
            lead=lead, state=state, key=key, now=now,
            result="assigned", log=log,
            position=slot.position if slot else None, operator=user,
        )
        sync_ta_audit(lead, state, delivery_user=user)
        _enqueue_push(lead, user, state)
        return True


def maintain_company(company_id, *, batch_size=None, policy=None):
    policy = policy if policy is not None else runtime_policy()
    batch_size = (
        policy.worker_batch_size if batch_size is None
        else min(max(int(batch_size), 1), policy.worker_batch_size)
    )
    round_started = monotonic()
    company = Company.objects.filter(pk=company_id).first()
    if not company:
        return 0
    company_now = timezone.now()
    company_today = _team_clock(company, company_now).date()
    _expire_company_schedule(company.pk, policy=policy)
    company.refresh_from_db()
    changed = 0
    due_ids = list(
        LeadTAState.objects.filter(
            company_id=company_id, status="waiting",
        ).filter(
            Q(due_at__lte=company_now)
            | ~Q(admitted_on=company_today)
            | Q(minutes__isnull=True, company__redistribution_activated_at__isnull=False)
            | Q(delivered_at__lt=F("company__redistribution_activated_at"))
            | Q(authority="legacy", company__manual_roulette_enabled=True,
                lead__company__manualroulettedistribution__is_active=True)
            | Q(authority="roulette") & ~Q(queue_kind="manual") & (
                Q(lead__company__manualroulettedistribution__isnull=True)
                | Q(lead__company__manualroulettedistribution__is_active=False)
                | ~Q(generation=F(
                    "lead__company__manualroulettedistribution__control_generation"
                ))
            )
        ).order_by("due_at", "pk").values_list("lead_id", flat=True)[:batch_size]
    )
    initial_ids = _candidate_ids(company_id, limit=batch_size)
    for due_id, initial_id in zip_longest(due_ids, initial_ids):
        if monotonic() - round_started >= policy.worker_round_seconds:
            break
        for handler, lead_id in (
            (process_due_state, due_id),
            (route_initial_lead, initial_id),
        ):
            if lead_id is None:
                continue
            try:
                if handler(lead_id, background=True, policy=policy):
                    changed += 1
            except DistributionBusy:
                return changed
            except OperationalError:
                raise
            except Exception:
                logger.exception(
                    "TA item failed company_id=%s lead_id=%s operation=%s",
                    company_id, lead_id, handler.__name__,
                )
    return changed


def _expire_company_schedule(company_id, *, policy=None):
    from distributions.schedule import central_schedule, schedule_state

    preview = Company.objects.filter(pk=company_id).values('central_id').first()
    if not preview:
        return 0
    with distribution_transaction(
        'expire_company_schedule',
        company_id=company_id,
        central_id=preview['central_id'],
        background=True,
        policy=policy,
    ):
        lock_central_shared(preview['central_id'])
        company = Company.objects.select_for_update(of=('self',)).filter(
            pk=company_id, central_id=preview['central_id'],
        ).first()
        if not company:
            return 0
        schedule = central_schedule(company.central_id)
        if schedule_state(schedule, timezone.now(), company.time_zone) in ("inside", "unrestricted"):
            return 0
        roulette = ManualRouletteDistribution.objects.select_for_update(
            of=('self',),
        ).filter(company=company, is_active=True).first()
        if not roulette:
            return 0
        clock = timezone.now()
        if schedule_state(schedule, clock, company.time_zone) in ("inside", "unrestricted"):
            return 0
        roulette.is_active = False
        roulette.active_day = None
        roulette.version += 1
        roulette.control_generation += 1
        roulette.save(update_fields=[
            "is_active", "active_day", "version", "control_generation",
        ])
        return 1
