from . import views
from django.urls import path

urlpatterns = [
    path('login/', views.login_auth, name='login'),
    path('logout/', views.logout_auth, name='logout'),
    path('recover/', views.recover, name='recover'),
]
