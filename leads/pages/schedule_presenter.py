from datetime import datetime

from chats.visit_booking import ticket_snapshot
from salesmanagement.models import Empreendimento


def resolve_schedule_enterprise(lead):
    value = (lead.enterprise or '').strip()
    if not value:
        return None
    queryset = Empreendimento.objects.filter(
        central_id=lead.central_id,
        is_deleted=False,
    )
    if value.isascii() and value.isdecimal():
        enterprise_id = int(value)
        if 0 < enterprise_id <= 2147483647:
            queryset = queryset.filter(netiv_id=enterprise_id)
        else:
            return None
    else:
        queryset = queryset.filter(name__iexact=value)
    matches = list(queryset.order_by('pk')[:2])
    return matches[0] if len(matches) == 1 else None


def schedule_ticket(schedule):
    if schedule.is_history:
        ticket = dict(schedule.ticket_snapshot or {})
    else:
        enterprise = resolve_schedule_enterprise(schedule.lead)
        ticket = ticket_snapshot(
            schedule.lead,
            schedule,
            {
                'enterprise_name': (
                    enterprise.name if enterprise else schedule.lead.enterprise or ''
                ),
                'enterprise_logo': enterprise.logo or '' if enterprise else '',
            },
        )

    publish_at = ticket.get('publish_at')
    if isinstance(publish_at, str):
        try:
            ticket['publish_at'] = datetime.fromisoformat(publish_at)
        except ValueError:
            ticket['publish_at'] = None
    outcome_labels = {
        'completed': 'Sim',
        'no_show': 'Não',
        'pending': 'Não informado',
        'unknown': 'Não informado',
        'cancelled': 'Cancelado',
    }
    ticket['outcome_label'] = outcome_labels.get(
        ticket.get('outcome'),
        'Não informado',
    )
    return ticket
