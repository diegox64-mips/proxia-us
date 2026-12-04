from . import views
from django.urls import path

urlpatterns = [
    path('company/create/', views.create_company, name='create_company')
]
