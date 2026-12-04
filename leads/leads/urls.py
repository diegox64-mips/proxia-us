import django.views.static
from django.urls import include, path, re_path
from django.contrib import admin
from django.conf import settings
from django.views.static import serve
from django.http import HttpResponse


urlpatterns = [
    path('', include('pages.urls')),
    path('admin/', admin.site.urls),
    path('auth/', include('clients.urls')),
    path('bff-internal/marketing/', include('marketing.urls')),
    path('bff-internal/salesmanagement/', include('salesmanagement.urls')),
    path('bff-mobile/v1/', include('bff_mobile.urls')),
    path('bff-crm/v1/', include('bff_crm.urls')),
    path('public/website/', include('website.urls')),
    path('api/', include('api.urls')),
    path('health/', lambda request: HttpResponse(status=200), name='health_check')
]

if settings.DEBUG:  
    urlpatterns += [
        re_path('media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT, }),
    ]
else:
    urlpatterns += [
       re_path('static/(?P<path>.*)$', serve, {'document_root': settings.STATIC_ROOT, 'show_indexes': settings.DEBUG}),
    ]