from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='realestate_home'),
    path('deals/<int:deal_id>/follow-up/', views.add_followup, name='realestate_add_followup'),
    path('deals/<int:deal_id>/stage/', views.advance_deal, name='realestate_advance_deal'),
    path('deals/<int:deal_id>/terms/', views.update_deal_terms, name='realestate_update_deal_terms'),
    path('tasks/<int:task_id>/complete/', views.finish_task, name='realestate_finish_task'),
]
