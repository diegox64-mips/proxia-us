from . import views
from django.urls import path, include

urlpatterns = [
    path('v1.0/leads/', views.contexts_list, name='contexts_list'),
    path('v1.0/leads/<int:id>', views.context_details, name='context_details'),
    path('v1.0/leads/<int:id>/message', views.context_create_message, name='context_create_message'),
    path('v1.0/leads/<int:id>/distribute', views.distribute_context, name='distribute_context'),

    path('v1.1/leads/', views.contexts_list_v1_1, name='contexts_list_v1_1'),

    # v2: APIs para Netiv (protegidas por JWT)
    path('v2/', include('api.urls_v2')),
]
