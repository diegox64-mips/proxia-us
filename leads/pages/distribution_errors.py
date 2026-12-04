from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect

from distributions.concurrency import DistributionBusy


def handle_distribution_busy(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except DistributionBusy:
            if request.method != 'POST':
                raise
            params = {'mode': 'roleta'}
            company_id = request.POST.get('company') or request.GET.get('company')
            if company_id and company_id.isdecimal():
                params['company'] = company_id
            messages.warning(
                request,
                'A operação não foi concluída. Aguarde e tente novamente.',
            )
            return redirect(
                '/settings/distributions/operators/?' + urlencode(params)
            )
    return wrapped
