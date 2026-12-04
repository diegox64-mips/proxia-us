from . import views
from django.urls import path

urlpatterns = [
    path('ads/business/', views.get_business, name='get_business'),
    path('ads/campaigns/', views.get_ads_campaigns, name='get_ads_campaigns'),
    path('ads/campaigns/ad/preview/', views.get_ad_preview, name='get_ad_preview'),
    path('ads/campaigns/search/', views.campaign_search_targeting, name='campaign_search_targeting'),
    path('ads/campaigns/targeing-details', views.get_targeting_location_details, name="get_targeting_location_details")
]
