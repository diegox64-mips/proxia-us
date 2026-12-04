import logging
from functools import wraps
import logging

from django.core.exceptions import ObjectDoesNotExist
from django.http import Http404
from django.shortcuts import redirect
from chats.models import Context
from clients.models import User

logger = logging.getLogger(__name__)

def group_required(groups=[]):
    def decorator(func):
        @wraps(func)
        def inner_decorator(request, *args, **kwargs):
            # Sem permissão -> 404 (comportamento mantido). A view em si fica
            # FORA do try: antes, qualquer exceção dela virava 404 e bugs reais
            # sumiam (sem 5xx, sem stack trace no Application Signals).
            if not request.user.groups.filter(name__in=groups).exists():
                raise Http404()
            try:
                return func(request, *args, **kwargs)
            except ObjectDoesNotExist as exc:
                # Objeto inexistente (ex.: id de proposta inválido) continua 404.
                raise Http404() from exc

        return inner_decorator

    return decorator

def bot_leads_redirect():
    def decorator(func):
        @wraps(func)
        def inner_decorator(request, *args, **kwargs):
            # Mesmo ajuste do group_required: exceções da view não viram mais 404.
            if not request.path.startswith('/leads/bot'):
                user = User.getUser_by_id(request.user.pk)
                if user.role == "operadores":
                    has_active_bot = Context.objects.filter(
                        provider="whatsapp-bot",
                        status__in=[1, 2],
                        responsible=user,
                    ).exists()
                    if has_active_bot:
                        return redirect('/leads/bot/')
            try:
                return func(request, *args, **kwargs)
            except ObjectDoesNotExist as exc:
                raise Http404() from exc
        return inner_decorator

    return decorator