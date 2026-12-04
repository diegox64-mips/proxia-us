from contextlib import contextmanager

from django.db import transaction

from distributions.concurrency import (
    distribution_transaction,
    lock_central_shared,
)

from .models import Context, ContextHistory


VIEW_LOG_FIELD = 'Visualização'
VIEW_LOG_CHANGE = 'Realizou a Primeira Visualização do Lead'


class LeadAssignmentChanged(Exception):
    pass


@contextmanager
def lock_lead_for_edit(context_id, user, expected_revision):
    from clients.models import Central, Company
    from distributions.models import LeadTAState, ManualRouletteDistribution

    preview = Context.objects.filter(pk=context_id).values(
        "company_id", "central_id",
    ).first()
    if not preview:
        raise LeadAssignmentChanged
    with distribution_transaction(
        'lead_edit', company_id=preview['company_id'],
        central_id=preview['central_id'],
    ):
        lock_central_shared(preview["central_id"])
        if preview["company_id"]:
            Company.objects.select_for_update(of=('self',)).get(pk=preview["company_id"])
            ManualRouletteDistribution.objects.select_for_update(
                of=('self',),
            ).filter(
                company_id=preview["company_id"],
            ).first()
        context = Context.objects.select_for_update().filter(
            pk=context_id, company_id=preview["company_id"],
            central_id=preview["central_id"],
        ).first()
        if context is None:
            raise LeadAssignmentChanged
        state = LeadTAState.objects.select_for_update().filter(lead=context).first()
        if user is not None:
            role = user.role
            authorized = (
                role == "centrais" and context.central_id == user.central_id
                or role == "clientes" and context.central_id == user.central_id
                and context.company_id == user.company_id
                or role not in ("centrais", "clientes") and context.responsible_id == user.pk
            )
            if not authorized:
                raise LeadAssignmentChanged
        if expected_revision in (None, ""):
            if state:
                raise LeadAssignmentChanged
        else:
            try:
                revision = int(expected_revision)
            except (TypeError, ValueError):
                raise LeadAssignmentChanged from None
            if revision != context.assignment_revision:
                raise LeadAssignmentChanged
        yield context, state


def mark_lead_as_viewed(context_id, user, expected_assignment=None):
    from clients.models import Central, Company
    from distributions.models import ManualRouletteDistribution

    preview = Context.objects.filter(pk=context_id).values(
        "company_id", "central_id",
    ).first()
    if not preview:
        raise Context.DoesNotExist
    with distribution_transaction(
        'lead_view', company_id=preview['company_id'],
        central_id=preview['central_id'],
    ):
        lock_central_shared(preview["central_id"])
        if preview["company_id"]:
            Company.objects.select_for_update(of=('self',)).get(pk=preview["company_id"])
            ManualRouletteDistribution.objects.select_for_update(
                of=('self',),
            ).filter(
                company_id=preview["company_id"],
            ).first()
        context = Context.objects.select_for_update().get(pk=context_id)
        if (
            context.company_id != preview["company_id"]
            or context.central_id != preview["central_id"]
        ):
            raise LeadAssignmentChanged
        assignment = (
            context.company_id, context.responsible_id, context.assignment_revision,
        )
        if expected_assignment is not None and assignment != expected_assignment:
            raise LeadAssignmentChanged

        if context.status != '1':
            return context

        already_logged = ContextHistory.objects.filter(
            lead=context,
            field=VIEW_LOG_FIELD,
            change=VIEW_LOG_CHANGE,
        ).exists()

        context.status = '2'
        context.save(update_fields=['status', 'modified_date'])

        if not already_logged:
            ContextHistory.objects.create(
                lead=context,
                field=VIEW_LOG_FIELD,
                change=VIEW_LOG_CHANGE,
                responsible=user.first_name,
            )

        return context
