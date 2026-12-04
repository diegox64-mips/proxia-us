import datetime

from clients.models import User
from providers.models import FacebookProvider

from django.core.cache import cache
from django.shortcuts import redirect

from clients.facebookads_helper import FacebookAdsAPI

from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from django.http import HttpResponse
from django.http import JsonResponse
from django.http import HttpResponseRedirect
import logging

logger = logging.getLogger(__name__)

@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_business(request):
	user = User.getUser_by_id(request.user.pk)	
	fb_token = FacebookProvider.get_facebook_first_by_companie(user)
	if not fb_token:
		return JsonResponse(False, safe=True)
		
	api = FacebookAdsAPI(fb_token.token)
	
	return JsonResponse(
		api.get_business_manager_list(), 
		safe=False
	)

@csrf_exempt
@login_required(login_url='/login/')
@require_http_methods(['GET', 'DELETE', 'POST'])
def get_ads_campaigns(request):
	user = User.getUser_by_id(request.user.pk)	
	fb_token = FacebookProvider.get_facebook_first_by_companie(user)
	if not fb_token:
		return JsonResponse(False, safe=True)

	api = FacebookAdsAPI(fb_token.token)

	if request.method == "GET":
		return JsonResponse(api.get_adaccount(request.GET.get("act")), safe=False)

	if request.method == "DELETE":
		return JsonResponse(
			api.delete_campaign(request.GET.get("campaign_id")), 
			safe=False
		)
	
	if request.method == "POST":
		name = request.POST.get("name")
		account = request.POST.get("addaccount_id")
		special_ad_categories = request.POST.get("special_ad_categories")
		buying_type = request.POST.get("buying_type")
		bm_id = request.POST.get("bm_id")
		daily_budget = request.POST.get("daily_budget").replace(".", "").replace(",", "").replace("R$ ", "").replace(" ", "")
		objective = "OUTCOME_LEADS"
		
		campaign = None
		try:
			campaign = api.create_campaign(account, name, objective, special_ad_categories, buying_type, daily_budget)
		except Exception:
			logger.exception("[Meta Ads] Falha ao criar campanha na conta %s", account)

		if campaign != None:
			return redirect(f"/marketing/ads/{bm_id}/campaign/{campaign['id']}")
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@csrf_exempt
@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_ad_preview(request):
	user = User.getUser_by_id(request.user.pk)	
	fb_token = FacebookProvider.get_facebook_first_by_companie(user)
	if not fb_token:
		return JsonResponse(False, safe=True)

	api = FacebookAdsAPI(fb_token.token)

	if request.method == "GET":
		return JsonResponse(
			api.get_ad_preview(request.GET.get("id")), 
			safe=False
		)

@csrf_exempt
@login_required(login_url='/login/')
@require_http_methods(['GET'])
def campaign_search_targeting(request):
	user = User.getUser_by_id(request.user.pk)	
	fb_token = FacebookProvider.get_facebook_first_by_companie(user)
	if not fb_token:
		return JsonResponse(False, safe=True)

	api = FacebookAdsAPI(fb_token.token)

	if request.method == "GET":
		if request.GET.get("type") == "interesting":
			return JsonResponse(api.search_by_interesting(request.GET.get("q")), safe=False)
		elif request.GET.get("type") == "demographics":
			return JsonResponse(api.search_by_demographics(), safe=False)	
		elif request.GET.get("type") == "behaviors":
			return JsonResponse(api.search_by_behavior(), safe=False)	
		else:
			return JsonResponse(api.search_by_location(request.GET.get("q")), safe=False)

@csrf_exempt
@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_targeting_location_details(request):
	location = request.GET.get("id", None)
	if not location:
		return JsonResponse(status=400)

	user = User.getUser_by_id(request.user.pk)
	fb_token = FacebookProvider.get_facebook_first_by_companie(user)
	if not fb_token:
		return JsonResponse(False, safe=True)

	api = FacebookAdsAPI(fb_token.token)

	location_value = request.GET.get("type")

	if location_value == "neighborhood":
		location_type = "neighborhoods"
	elif location_value == "place":
		location_type = "places"
	else:
		location_type = "cities"

	location = str(f"{location_type}=[{location}]")

	return JsonResponse(api.get_adlocation_latlong(location, location_type), safe=False)
