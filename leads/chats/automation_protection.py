from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower, Trim


@contextmanager
def protect_sensitive_write(lead_id, using="default"):
    from chats.models import Context
    from clients.models import Central, Company
    from distributions.models import LeadTAState, ManualRouletteDistribution
    from distributions.strategic import _cancel_state_locked

    preview = Context.objects.using(using).filter(pk=lead_id).values(
        "company_id", "central_id",
    ).first()
    if not preview:
        raise ValidationError("Lead não encontrado.")
    with transaction.atomic(using=using):
        Central.objects.using(using).select_for_update().get(
            pk=preview["central_id"],
        )
        company_id = preview["company_id"]
        if company_id:
            Company.objects.using(using).select_for_update().get(pk=company_id)
            ManualRouletteDistribution.objects.using(using).select_for_update().filter(
                company_id=company_id,
            ).first()
        lead = Context.objects.using(using).select_for_update().get(pk=lead_id)
        if lead.company_id != company_id or lead.central_id != preview["central_id"]:
            raise ValidationError("A carteira do lead mudou; tente novamente.")
        state = LeadTAState.objects.using(using).select_for_update().filter(
            lead_id=lead_id, status="waiting",
        ).first()
        yield lead
        lead.refresh_from_db(using=using, fields=["condition", "end_condition"])
        if state and sensitive_reasons(lead):
            _cancel_state_locked(
                lead, state, source="ta", code="sensitive_case",
                description="Automação bloqueada por reserva, anexo ou COMPROU.",
            )


def sensitive_reasons(lead):
    from chats.models import Condition, Message
    from salesmanagement.models import (
        ContractDocuments,
        LeadDocuments,
        Reservation,
    )

    alias = lead._state.db or "default"
    reasons = []
    if Reservation.objects.using(alias).filter(lead_id=lead.pk).exists():
        reasons.append("reservation")

    documentation_scope = (
        Q(bidder__documentation__lead_id=lead.pk)
        | Q(bidder__documentation__reservation__lead_id=lead.pk)
        | Q(bidder__documentation__reservations__lead_id=lead.pk)
    )
    has_credit_file = LeadDocuments.objects.using(alias).filter(
        documentation_scope,
    ).exists()
    has_contract_file = ContractDocuments.objects.using(alias).filter(
        contract__proposal__reservation__lead_id=lead.pk,
    ).exists()
    has_message_file = Message.objects.using(alias).filter(
        context_id=lead.pk,
    ).filter(
        (Q(media__isnull=False) & ~Q(media=""))
        | Q(message_type__in=[
            "media", "image", "video", "audio", "document", "file",
        ])
    ).exists()
    if has_credit_file or has_contract_file or has_message_file:
        reasons.append("attachment")

    condition_ids = [
        pk for pk in (lead.condition_id, lead.end_condition_id)
        if pk is not None
    ]
    if Condition.objects.using(alias).filter(
        pk__in=condition_ids,
    ).annotate(
        normalized_name=Lower(Trim("name")),
    ).filter(normalized_name="comprou").exists():
        reasons.append("bought")
    return tuple(reasons)


def sensitive_candidates(queryset):
    """Filter obvious sensitive records in a batch; callers recheck under lock."""
    from django.db.models import Exists, OuterRef
    from salesmanagement.models import (
        ContractDocuments,
        LeadDocuments,
        Reservation,
    )
    from chats.models import Condition, Message

    reservations = Reservation.objects.filter(lead_id=OuterRef("pk"))
    credit_files = LeadDocuments.objects.filter(
        bidder__documentation__lead_id=OuterRef("pk"),
    ) | LeadDocuments.objects.filter(
        bidder__documentation__reservation__lead_id=OuterRef("pk"),
    ) | LeadDocuments.objects.filter(
        bidder__documentation__reservations__lead_id=OuterRef("pk"),
    )
    contract_files = ContractDocuments.objects.filter(
        contract__proposal__reservation__lead_id=OuterRef("pk"),
    )
    media = Message.objects.filter(context_id=OuterRef("pk")).filter(
        (Q(media__isnull=False) & ~Q(media=""))
        | Q(message_type__in=["media", "image", "video", "audio", "document", "file"])
    )
    bought_ids = Condition.objects.annotate(
        normalized_name=Lower(Trim("name")),
    ).filter(normalized_name="comprou").values("pk")
    return queryset.annotate(
        _has_reservation=Exists(reservations),
        _has_credit_file=Exists(credit_files),
        _has_contract_file=Exists(contract_files),
        _has_media=Exists(media),
    ).exclude(
        Q(_has_reservation=True)
        | Q(_has_credit_file=True)
        | Q(_has_contract_file=True)
        | Q(_has_media=True)
        | Q(condition_id__in=bought_ids)
        | Q(end_condition_id__in=bought_ids)
    )
