from django.db import transaction
from django.utils import timezone

from chats.models import Context
from .models import LeadTAState, RouletteControlEvent
from .roulette_audit import record_roulette_event
from .strategic import _cancel_state_locked


def reset_empty_roulette_locked(company, roulette, actor):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("O reset exige uma transação.")
    if roulette.priorities.filter(
        is_current=True, operator__isnull=False,
    ).exists():
        raise ValueError("A roleta ainda possui corretores.")

    reset_at = timezone.now()
    before_minutes = company.redistribution
    before_activated_at = company.redistribution_activated_at
    company.redistribution = None
    company.redistribution_activated_at = None
    company.redistribution_version += 1
    company.save(
        update_fields=[
            "redistribution", "redistribution_version", "redistribution_activated_at",
        ],
        _ta_configuration=True,
    )

    roulette.is_active = False
    roulette.active_day = None
    roulette.activated_at = None
    roulette.takeover_at = None
    roulette.next_position = 1
    roulette.control_generation += 1
    roulette.delivery_marker_reset_at = reset_at
    roulette.save(update_fields=[
        "is_active", "active_day", "activated_at", "takeover_at",
        "next_position", "control_generation", "delivery_marker_reset_at",
    ])

    pending = LeadTAState.objects.filter(
        company=company, status="waiting",
    ).values("lead_id")
    leads = Context.objects.filter(pk__in=pending).order_by(
        "pk",
    ).select_for_update()
    for lead in leads:
        state = LeadTAState.objects.select_for_update().filter(
            lead=lead, company=company, status="waiting",
        ).first()
        _cancel_state_locked(
            lead, state, source="roulette",
            code="roulette_cleared",
            description=(
                "Todos os corretores foram removidos da roleta; "
                "TA desativado, responsável mantido."
            ),
        )

    if before_minutes is not None:
        record_roulette_event(
            roulette, actor, RouletteControlEvent.Action.TA_CONFIGURATION,
            {
                "minutes": before_minutes,
                "activated_at": before_activated_at.isoformat() if before_activated_at else None,
            },
            {"minutes": None, "activated_at": None, "reason": "roulette_cleared"},
        )
