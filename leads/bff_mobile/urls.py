from . import views
from django.urls import path

urlpatterns = [
    path('user/create/', views.create_client_tester, name="create_client_tester"),
    path('auth/', views.authenticate_user, name='authenticate_user'),
    path('auth/register-device-token/', views.register_device_token, name='register_device_token'),
    path('leads/', views.get_leads, name='get_leads'),
    path('leads/create/', views.create_lead, name='create_lead'),
    path('leads/<int:id>/', views.context_details, name='context_details'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('reports/', views.reports, name='reports'),
    path('schedules/', views.schedules, name='schedules'),
]
