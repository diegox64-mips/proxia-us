from django.urls import path
from . import views_netiv

app_name = 'api_v2'

urlpatterns = [
    # Empreendimentos / Espelho de Venda
    path('empreendimentos/', views_netiv.empreendimentos_list, name='empreendimentos_list'),
    path('empreendimentos/<int:empreendimento_id>/', views_netiv.empreendimento_detail, name='empreendimento_detail'),
    path('empreendimentos/<int:empreendimento_id>/units/', views_netiv.empreendimento_units, name='empreendimento_units'),
    
    # Leads CRM
    path('leads/', views_netiv.leads_list, name='leads_list'),
    path('leads/<int:lead_id>/', views_netiv.lead_dispatch, name='lead_dispatch'),
    
    # Agenda
    path('schedules/', views_netiv.schedules_dispatch, name='schedules_dispatch'),
    path('schedules/<int:schedule_id>/', views_netiv.schedule_update, name='schedule_update'),
]
