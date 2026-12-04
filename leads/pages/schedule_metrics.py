import re
from datetime import date, datetime, time, timedelta

from django.db.models import Count, Exists, OuterRef, Q
from django.utils.timezone import now

from chats.models import CampaignFilterOption, LeadSchedule, ScheduleOutcome
from chats.acquisition import ACQUISITION_CHANNELS
from chats.visit_booking import VISIT_TYPES
from salesmanagement.sales_metrics import sales_totals_by_company


MAX_REPORT_COMPANIES = 5


def percentage(part, base):
    return (part * 100 + base // 2) // base if base else 0


def parse_report_company_id(value):
    if not re.fullmatch(r'[0-9]{1,10}', value) or not 0 < int(value) <= 2147483647:
        raise ValueError('Company inválida.')
    return int(value)


def parse_schedule_filters(params, central_id=None):
    raw_from = params.get('from', '')
    raw_to = params.get('to', '')
    if not raw_from and not raw_to:
        end_date = now().date()
        start_date = end_date.replace(day=1)
    else:
        if not all(
            re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value)
            for value in (raw_from, raw_to)
        ):
            raise ValueError('Informe DE e PARA no formato AAAA-MM-DD.')
        try:
            start_date = date.fromisoformat(raw_from)
            end_date = date.fromisoformat(raw_to)
        except ValueError:
            raise ValueError('Informe datas válidas em DE e PARA.') from None

    if start_date > end_date:
        raise ValueError('DE não pode ser posterior a PARA.')
    if end_date >= date(9999, 12, 1):
        raise ValueError('A data PARA está fora do intervalo suportado.')

    company_ids = []
    for value in params.getlist('company'):
        company_id = parse_report_company_id(value)
        if company_id not in company_ids:
            company_ids.append(company_id)
    if len(company_ids) > MAX_REPORT_COMPANIES:
        raise ValueError('Selecione no máximo cinco Companies.')

    channel = params.get('channel', '')
    campaign_option = None
    option_match = re.fullmatch(r'campanha_([0-9]{1,10})', channel)
    if option_match:
        if central_id:
            campaign_option = CampaignFilterOption.objects.filter(
                pk=int(option_match.group(1)),
                central_id=central_id,
                active=True,
            ).first()
        if campaign_option is None:
            raise ValueError('Opção de campanha inválida.')
    elif channel and channel not in ACQUISITION_CHANNELS:
        raise ValueError('Canal de aquisição inválido.')

    sales_from = start_date.replace(day=1)
    sales_to_exclusive = (
        end_date.replace(day=28) + timedelta(days=4)
    ).replace(day=1)

    return {
        'from': start_date.isoformat(),
        'to': end_date.isoformat(),
        'range_from': datetime.combine(start_date, time.min),
        'range_to_exclusive': datetime.combine(
            end_date + timedelta(days=1), time.min,
        ),
        'sales_from': sales_from.isoformat(),
        'sales_to': (sales_to_exclusive - timedelta(days=1)).isoformat(),
        'sales_range_from': datetime.combine(sales_from, time.min),
        'sales_range_to_exclusive': datetime.combine(
            sales_to_exclusive, time.min,
        ),
        'company_ids': company_ids,
        'channel': channel,
        'campaign_option': campaign_option,
    }


def schedule_rows(central_id, company_ids, filters):
    schedules = LeadSchedule.objects.filter(
        central_id=central_id,
        lead__central_id=central_id,
        company_id__in=company_ids,
        schedule_type__in=VISIT_TYPES,
        publish_at__gte=filters['range_from'],
        publish_at__lt=filters['range_to_exclusive'],
    )
    if filters['campaign_option']:
        return schedules.filter(filters['campaign_option'].filter_q('lead__'))
    if filters['channel']:
        return schedules.filter(lead__acquisition_channel=filters['channel'])
    return schedules


def build_schedule_report(central_id, companies, filters):
    company_ids = [company.pk for company in companies]
    if not company_ids:
        return []

    schedules = schedule_rows(central_id, company_ids, filters)
    later_schedule = LeadSchedule.objects.filter(
        central_id=central_id,
        lead_id=OuterRef('lead_id'),
        schedule_type__in=VISIT_TYPES,
        publish_at__gt=OuterRef('publish_at'),
    )
    schedule_totals = {
        row['company_id']: row
        for row in schedules.order_by().values('company_id').annotate(
            total=Count('pk'),
            effective=Count(
                'pk', filter=Q(outcome=ScheduleOutcome.COMPLETED),
            ),
            returns=Count(
                'pk', filter=Q(archived_at__isnull=False),
            ),
            effective_returned=Count(
                'pk',
                filter=Q(outcome=ScheduleOutcome.COMPLETED)
                & Q(Exists(later_schedule)),
            ),
        )
    }
    sales_totals = sales_totals_by_company(
        central_id,
        company_ids,
        filters['sales_range_from'],
        filters['sales_range_to_exclusive'],
        acquisition_channel=filters['channel'] or None,
        campaign_option=filters['campaign_option'],
    )

    cards = []
    for company in companies:
        counts = schedule_totals.get(company.pk, {})
        total = counts.get('total', 0)
        effective = counts.get('effective', 0)
        returns = counts.get('returns', 0)
        effective_returned = counts.get('effective_returned', 0)
        sales = sales_totals.get(company.pk, 0)
        cards.append({
            'company_id': company.pk,
            'company_name': company.name,
            'total': total,
            'effective': effective,
            'returns': returns,
            'effective_returned': effective_returned,
            'sales': sales,
            'effective_rate': percentage(effective, total),
            'return_rate': percentage(returns, effective),
            'sales_rate': percentage(sales, returns),
        })
    return cards
