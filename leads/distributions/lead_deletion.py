from django.db import transaction

from chats.models import Context
from clients.models import User
from .models import LeadDeletionLog


def user_label(user):
    if not user:
        return ''
    return (user.get_full_name().strip() or user.get_username())[:255]


def resolve_actor_profile(actor):
    if not actor or isinstance(actor, User):
        return actor
    return User.objects.filter(pk=actor.pk).first()


def deletion_log_from_context(context, actor, source, actor_profile=None):
    return LeadDeletionLog(
        central=context.central,
        company=context.company,
        lead=context,
        lead_id_snapshot=context.pk,
        central_name=(context.central.name if context.central else '')[:255],
        company_name=(context.company.name if context.company else '')[:255],
        lead_name=(context.name or '')[:255],
        phone=(context.phone or '')[:255],
        email=(context.email or '')[:255],
        responsible=context.responsible,
        responsible_name=user_label(context.responsible),
        deleted_by=actor_profile,
        deleted_by_name=user_label(actor),
        deleted_by_username=(actor.get_username()[:150] if actor else ''),
        source=source,
    )


def delete_leads_with_log(queryset, actor, source):
    with transaction.atomic():
        contexts = list(
            queryset.select_related('central', 'company', 'responsible')
            .order_by('pk')
            .select_for_update(of=('self',))
        )
        if not contexts:
            return 0
        actor_profile = resolve_actor_profile(actor)
        LeadDeletionLog.objects.bulk_create([
            deletion_log_from_context(context, actor, source, actor_profile)
            for context in contexts
        ])
        Context.objects.filter(pk__in=[context.pk for context in contexts]).delete()
        return len(contexts)
