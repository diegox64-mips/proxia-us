from .models import Property


def find_matching_properties(preference):
    qs = Property.objects.filter(central=preference.central, company=preference.company,
                                 status=Property.Status.ACTIVE)
    if preference.city:
        qs = qs.filter(city__iexact=preference.city)
    if preference.state:
        qs = qs.filter(state__iexact=preference.state)
    if preference.min_price_usd is not None:
        qs = qs.filter(price_usd__gte=preference.min_price_usd)
    if preference.max_price_usd is not None:
        qs = qs.filter(price_usd__lte=preference.max_price_usd)
    if preference.min_bedrooms is not None:
        qs = qs.filter(bedrooms__gte=preference.min_bedrooms)
    return qs
