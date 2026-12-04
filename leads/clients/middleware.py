import datetime
from django.core.cache import cache
from django.conf import settings
from django.http import HttpResponseBadRequest
from django.utils.deprecation import MiddlewareMixin
from django.http import HttpResponseForbidden
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.utils import timezone


class ReceptionistAccessMiddleware:
    allowed_views = {
        ('schedule', 'GET'),
        ('schedule', 'POST'),
        ('schedule_details', 'GET'),
        ('schedule_details', 'POST'),
        ('import_leads', 'GET'),
        ('import_leads', 'POST'),
        ('chat', 'GET'),
        ('chat', 'POST'),
        ('logout_auth', 'GET'),
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.user.is_authenticated:
            return None
        if (
            request.user.is_staff
            and getattr(view_func, '__module__', '').startswith('django.contrib.admin')
        ):
            return None
        if not request.user.groups.filter(name='recepcionistas').exists():
            return None
        view_name = getattr(view_func, '__name__', '')
        if (view_name, request.method) not in self.allowed_views:
            return HttpResponseForbidden()
        return None

class ActiveUserMiddleware(MiddlewareMixin):
    def process_request(self, request):
        current_user = request.user
        if request.user.is_authenticated:
            now = timezone.now()
            cache.set('seen_%s' % (current_user.username), now, settings.USER_LASTSEEN_TIMEOUT)


class CompanyTimezoneMiddleware(MiddlewareMixin):
    """Activate the authenticated user's team's IANA timezone for this request."""

    def process_request(self, request):
        zone_name = settings.TIME_ZONE
        if request.user.is_authenticated:
            try:
                company = request.user.company
                if company and company.time_zone:
                    zone_name = company.time_zone
            except (AttributeError, ZoneInfoNotFoundError):
                pass
        try:
            timezone.activate(ZoneInfo(zone_name))
        except ZoneInfoNotFoundError:
            timezone.activate(ZoneInfo(settings.TIME_ZONE))

    def process_response(self, request, response):
        timezone.deactivate()
        return response


class AdminHostRestrictionMiddleware(MiddlewareMixin):
    ADMIN_HOST = 'admin.proxia.local'

    def process_request(self, request):
        host = request.get_host()

        if host == self.ADMIN_HOST:
            # URLconf dedicado: admin montado na raiz, sem /admin em lugar
            # nenhum (nem na entrada, nem nos links internos que o próprio
            # django.contrib.admin gera via reverse()).
            request.urlconf = 'leads.admin_urls'
            return None

        local_dev_host = (
            host in {'localhost', '127.0.0.1', '[::1]'}
            or host.startswith(('localhost:', '127.0.0.1:', '[::1]:'))
        )

        if request.path.startswith('/admin') and not (settings.DEBUG and local_dev_host):
            return HttpResponseBadRequest()
