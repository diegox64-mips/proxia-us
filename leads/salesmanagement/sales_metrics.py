from django.db.models import Count, Q

from chats.models import Context
from salesmanagement.models import Contract


def sales_rows_by_company(
    central_id, company_ids, range_from, range_to_exclusive,
    acquisition_channel=None,
    campaign_option=None,
):
    if not company_ids:
        return Contract.objects.none(), Context.objects.none()
    if campaign_option:
        acquisition_channel = None

    lead_path = 'proposal__reservation__lead'
    company_path = f'{lead_path}__company_id'
    not_cancelled = Q(**{f'{lead_path}__sale_status__isnull': True}) | ~Q(
        **{f'{lead_path}__sale_status': 'distrato'},
    )
    commercial_date = (
        Q(
            **{
                f'{lead_path}__date_of_sale__gte': range_from,
                f'{lead_path}__date_of_sale__lt': range_to_exclusive,
            },
        )
        | Q(
            **{
                f'{lead_path}__date_of_sale__isnull': True,
                'created_date__gte': range_from,
                'created_date__lt': range_to_exclusive,
            },
        )
    )
    contracts = Contract.objects.filter(
        status='signed',
        **{
            f'{lead_path}__central_id': central_id,
            f'{company_path}__in': company_ids,
        },
    ).filter(not_cancelled, commercial_date)
    if acquisition_channel:
        contracts = contracts.filter(
            **{f'{lead_path}__acquisition_channel': acquisition_channel},
        )
    if campaign_option:
        contracts = contracts.filter(campaign_option.filter_q(f'{lead_path}__'))

    simple_sales = Context.objects.filter(
        central_id=central_id,
        company_id__in=company_ids,
        date_of_sale__gte=range_from,
        date_of_sale__lt=range_to_exclusive,
    ).filter(
        Q(sale_status__isnull=True) | ~Q(sale_status='distrato'),
    ).exclude(
        pk__in=contracts.order_by().values('proposal__reservation__lead_id'),
    )
    if acquisition_channel:
        simple_sales = simple_sales.filter(
            acquisition_channel=acquisition_channel,
        )
    if campaign_option:
        simple_sales = simple_sales.filter(campaign_option.filter_q())
    return contracts, simple_sales


def sales_totals_by_company(
    central_id, company_ids, range_from, range_to_exclusive,
    acquisition_channel=None,
    campaign_option=None,
):
    if not company_ids:
        return {}

    contracts, simple_sales = sales_rows_by_company(
        central_id, company_ids, range_from, range_to_exclusive,
        acquisition_channel=acquisition_channel, campaign_option=campaign_option,
    )
    company_path = 'proposal__reservation__lead__company_id'
    totals = {
        row[company_path]: row['total']
        for row in contracts.order_by().values(company_path).annotate(total=Count('pk'))
    }
    for row in simple_sales.order_by().values('company_id').annotate(
        total=Count('pk'),
    ):
        company_id = row['company_id']
        totals[company_id] = totals.get(company_id, 0) + row['total']
    return totals
