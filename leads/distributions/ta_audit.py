from django.db import transaction
from django.utils import timezone

from .models import TACycleAudit


def sync_ta_audit(
    lead, state, *, start=False, delivery_user=None,
    inherited=False, reason="",
):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("A auditoria TA exige uma transação.")

    audit = TACycleAudit.objects.select_for_update().filter(
        cycle_id=state.cycle_id,
    ).first()
    if audit is None:
        if not start or state.minutes is None:
            return None
        company = state.company
        audit = TACycleAudit(
            cycle_id=state.cycle_id,
            central_id=company.central_id,
            company_id=company.pk,
            lead_id=lead.pk,
            lead_id_snapshot=lead.pk,
            central_name=company.central.name,
            company_name=company.name,
            lead_name=lead.name or "",
            phone=lead.phone or "",
            authority=state.authority,
            started_at=state.delivered_at or timezone.now(),
        )

    if delivery_user is not None:
        if state.deliveries not in (1, 2, 3):
            raise ValueError("Número de entrega TA inválido.")
        key = str(state.deliveries)
        deliveries = dict(audit.deliveries)
        existing = deliveries.get(key)
        if existing and existing["operator_id"] != delivery_user.pk:
            raise ValueError("Uma entrega TA já registrada não pode mudar.")
        if existing is None:
            deliveries[key] = {
                "operator_id": delivery_user.pk,
                "name": delivery_user.get_full_name() or delivery_user.username,
                "at": (state.delivered_at or timezone.now()).isoformat(),
                "inherited": inherited,
            }
        audit.deliveries = deliveries

    audit.status = state.status
    audit.closed_at = state.closed_at
    if reason:
        audit.closure_reason = reason[:255]
    audit.save()
    return audit


def close_replaced_ta_audit(state, at):
    TACycleAudit.objects.filter(cycle_id=state.cycle_id).update(
        status="superseded",
        closed_at=at,
        closure_reason="A roleta assumiu o acompanhamento do lead.",
    )
