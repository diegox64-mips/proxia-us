from . import views
from django.urls import path

urlpatterns = [
    path('proposal/', views.get_proposal, name="get_proposal"),
    path('contract/', views.get_contract, name="get_contract")
]
