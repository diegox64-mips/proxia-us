from django.contrib import admin
from django.http import HttpResponse
from django.urls import path

urlpatterns = [
    # precisa vir ANTES de admin.site.urls: o admin registra uma rota
    # coringa (catch_all_view) que casaria com "health/" também, e essa
    # rota exige login antes de tudo — colocando aqui primeiro, o
    # healthcheck resolve direto, sem passar pelo admin.
    path('health/', lambda request: HttpResponse(status=200), name='health_check'),
    path('', admin.site.urls),
]
