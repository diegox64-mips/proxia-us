# -*- coding: utf-8 -*-

import requests

FB_GRAPH_VERSION = "v25.0"

_TIMEOUT = 15  # segundos — todas as chamadas à Meta API usam este valor


class FacebookAdsAPI(object):
    """
    Facebook Ads API Helper Class
    """
    def __init__(self, user_token):
        self.url = f"https://graph.facebook.com/{FB_GRAPH_VERSION}"
        self.user_token = user_token

    # ── helpers internos ──────────────────────────────────────────────────────

    def _get(self, path, params=None):
        """GET com token e timeout já embutidos."""
        p = {"access_token": self.user_token}
        if params:
            p.update(params)
        return requests.get(f"{self.url}/{path}", params=p, timeout=_TIMEOUT)

    def _post(self, path, payload, token=None):
        """POST com token e timeout já embutidos."""
        params = {"access_token": token or self.user_token}
        return requests.post(f"{self.url}/{path}", params=params, json=payload, timeout=_TIMEOUT)

    def _delete(self, path, params=None):
        """DELETE com token e timeout já embutidos."""
        p = {"access_token": self.user_token}
        if params:
            p.update(params)
        return requests.delete(f"{self.url}/{path}", params=p, timeout=_TIMEOUT)

    # ── páginas e Business Manager ────────────────────────────────────────────

    def get_facebook_pages_list(self):
        r = self._get("me/accounts", {"fields": "id,name,access_token", "limit": "100"})
        if r.status_code != 200:
            return None
        return r.json().get("data")

    def get_business_manager_list(self):
        r = self._get("me/businesses", {"fields": "name,id,primary_page"})
        if r.status_code != 200:
            return r.json()
        return r.json().get("data")

    def get_business_by_id(self, bm_id):
        fields = (
            "name,id,primary_page,profile_picture_uri,"
            "owned_instagram_accounts{id,username},"
            "owned_pages{id,name,access_token,leadgen_tos_accepted},"
            "owned_ad_accounts{id,account_id,name,account_status,funding_source}"
        )
        r = self._get(f"{bm_id}/", {"fields": fields})
        if r.status_code != 200:
            return None
        return r.json()

    def create_business_manager(self, name, page_id):
        return self._post("me/businesses", {
            "name": name,
            "vertical": "ADVERTISING",
            "primary_page": page_id,
            "timezone_id": "1",
        }).json()

    def add_page_to_bm(self, bm_id, page_id):
        return self._post(f"{bm_id}/owned_pages", {"page_id": page_id}).json()

    # ── contas de anúncio ─────────────────────────────────────────────────────

    def get_adaccount(self, act_id):
        fields = "account_status,campaigns.limit(100){id,name,objective,status,issues_info,recommendations}"
        r = self._get(f"{act_id}/", {"fields": fields})
        if r.status_code != 200:
            return None
        return r.json()

    def get_adsaccount_by_BM(self, bm_id):
        r = self._get("me/adaccounts", {"fields": "business,name"})
        if r.status_code != 200:
            return None
        for a in r.json().get("data", []):
            if "business" in a and str(a["business"]["id"]) == str(bm_id):
                return a
        return None

    def create_addaccount(self, bm_id, name, page_id):
        return self._post(f"{bm_id}/adaccount", {
            "name": name,
            "currency": "USD",
            "timezone_id": "1",
            "end_advertiser": bm_id,
            "media_agency": bm_id,
            "partner": bm_id,
        }).json()

    # ── campanhas ─────────────────────────────────────────────────────────────

    def list_campaigns(self, addaccount_id):
        fields = "id,name,objective,status,issues_info,recommendations"
        r = self._get(f"{addaccount_id}/campaigns", {"fields": fields})
        if r.status_code != 200:
            return None
        return r.json().get("data")

    def create_campaign(self, addaccount_id, name, objective, special_ad_categories, buying_type, daily_budget):
        r = self._post(f"{addaccount_id}/campaigns", {
            "name": name,
            "objective": objective,
            "status": "PAUSED",
            # PROXIA creates campaigns for real-estate listings and services.
            # Never let a form payload omit the housing declaration.
            "special_ad_categories": ["HOUSING"],
            "buying_type": buying_type,
            "daily_budget": daily_budget,
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
        })
        if r.status_code != 200:
            return None
        return r.json()

    def delete_campaign(self, campaign_id):
        r = self._delete(str(campaign_id))
        return True if r.status_code == 200 else None

    def campaigns_details(self, campaign_id):
        fields = (
            "id,account_id,name,status,special_ad_categories,adsets{"
            "id,name,status,targeting,promoted_object,account_id,"
            "delivery_estimate{estimate_dau},"
            "ads{id,name,creative{id,object_story_spec,body,image_url,instagram_actor_id},"
            "effective_status,ad_review_feedback}}"
        )
        r = self._get(str(campaign_id), {"fields": fields})
        if r.status_code != 200:
            return None
        return r.json()

    def campaign_edit(self, campaign):
        r = self._post(str(campaign["id"]), campaign)
        if r.status_code != 200:
            return None
        return r.json()

    def get_ad_preview(self, ad_id):
        r = self._get(f"{ad_id}/previews", {"ad_format": "DESKTOP_FEED_STANDARD"})
        if r.status_code != 200:
            return None
        return r.json()

    # ── busca de targeting ────────────────────────────────────────────────────

    def _map_location_type(self, location_type):
        if location_type == "city":
            return "01 - Cidade"
        if location_type in ("neighborhood", "subneighborhood", "subcity"):
            return "02 - Bairro"
        if location_type == "region":
            return "03 - Região"
        return "04 - Local"

    def search_by_location(self, query):
        r = self._get("search", {
            "location_types": ["region", "city"],
            "locale": "en_US",
            "place_fallback": "true",
            "type": "adgeolocation",
            "limit": 1000,
            "q": query,
        })
        if r.status_code != 200:
            return None
        data = r.json().get("data", [])
        for d in data:
            d["type_map"] = self._map_location_type(d["type"])
        return sorted(data, key=lambda d: d["type_map"])

    def search_by_jobs(self, query):
        r = self._get("search", {"type": "adworkposition", "limit": 1000, "q": query})
        if r.status_code != 200:
            return None
        return r.json().get("data")

    def search_by_demographics(self):
        r = self._get("search", {"type": "adTargetingCategory", "limit": 1000, "class": "life_events"})
        if r.status_code != 200:
            return None
        return r.json().get("data")

    def search_by_behavior(self):
        r = self._get("search", {"type": "adTargetingCategory", "limit": 1000, "class": "behaviors"})
        if r.status_code != 200:
            return None
        return r.json().get("data")

    def search_by_interesting(self, query):
        r = self._get("search", {"type": "adinterest", "limit": 1000, "q": query})
        if r.status_code != 200:
            return None
        return r.json().get("data")

    def get_adlocation(self, query):
        r = self._get("search", {"type": "adgeolocationmeta", "cities": query, "places": query})
        locations = {"cities": [], "places": []}
        if r.status_code != 200:
            return locations
        data = r.json().get("data", {})
        for value in data.get("cities", {}).values():
            locations["cities"].append({"key": value["key"]})
        return locations

    def get_adlocation_latlong(self, query, location_type):
        r = self._get("search", {"type": "adgeolocationmeta", **dict(p.split("=") for p in query.split("&") if "=" in p)})
        if r.status_code != 200:
            return None
        data = r.json().get("data", {})
        section = data.get(location_type, {})
        if section:
            return next(iter(section.values()))
        return None

    # ── adsets ────────────────────────────────────────────────────────────────

    def _build_adset_targeting(self, targeting):
        locations = self.get_adlocation(targeting["locations"])
        return {
            # Broad, non-discriminatory housing audience. Values from older
            # forms or hand-crafted requests are intentionally ignored.
            "age_max": 65,
            "age_min": 18,
            "geo_locations": {
                "places": [],
                "cities": locations["cities"],
            },
            "targeting_automation": {
                "advantage_audience": 1,
            },
        }

    def create_adsets(self, addaccount_id, name, campaign_id, page_id, targeting, advantage_audience=1):
        r = self._post(f"act_{addaccount_id}/adsets", {
            "name": name,
            "campaign_id": campaign_id,
            "optimization_goal": "LEAD_GENERATION",
            "status": "ACTIVE",
            "is_dynamic_creative": False,
            "promoted_object": {"page_id": page_id},
            "destination_type": "ON_AD",
            "billing_event": "IMPRESSIONS",
            "targeting": self._build_adset_targeting(targeting),
        })
        return r.json()

    def update_adsets(self, adset_id, addaccount_id, name, campaign_id, page_id, targeting, advantage_audience=1):
        r = self._post(str(adset_id), {
            "name": name,
            "campaign_id": campaign_id,
            "optimization_goal": "LEAD_GENERATION",
            "status": "ACTIVE",
            "is_dynamic_creative": False,
            "promoted_object": {"page_id": page_id},
            "billing_event": "IMPRESSIONS",
            "targeting": self._build_adset_targeting(targeting),
        })
        return r.json()

    # ── formulários Lead Gen ──────────────────────────────────────────────────

    def create_formgen(self, page_id, page_token, name):
        r = self._post(f"{page_id}/leadgen_forms", {
            "name": name,
            "follow_up_action_url": f"https://facebook.com/{page_id}",
            "block_display_for_non_targeted_viewer": False,
            "privacy_policy": {"url": f"https://facebook.com/{page_id}"},
            "locale": "en_US",
            "question_page_custom_headline": "Complete this form and our team will contact you soon.",
            "questions": [{"type": "FULL_NAME"}, {"type": "PHONE"}, {"type": "EMAIL"}],
            "thank_you_page": {
                "title": "Thank you",
                "body": "Our team will contact you soon with more information.",
                "button_type": "VIEW_WEBSITE",
                "button_text": "Visit our page",
                "website_url": f"https://facebook.com/{page_id}",
            },
        }, token=page_token)
        if r.status_code != 200:
            return r.json()
        return r.json()["id"]

    # ── criativos ─────────────────────────────────────────────────────────────

    def upload_image(self, account_id, path):
        with open(path, "rb") as f:
            r = requests.post(
                f"{self.url}/act_{account_id}/adimages",
                params={"access_token": self.user_token},
                files={"filename": f},
                timeout=_TIMEOUT,
            )
        if r.status_code != 200:
            return r.json()
        data = r.json()
        first_key = str(next(iter(data["images"])))
        return data["images"][first_key]["hash"]

    def create_adcreative(self, addaccount_id, page_id, title, description, image, form_id, instagram=None):
        r = self._post(f"act_{addaccount_id}/adcreatives", {
            "object_story_spec": {
                "page_id": page_id,
                "instagram_actor_id": instagram,
                "link_data": {
                    "name": title,
                    "message": description,
                    "image_hash": image,
                    "link": "https://fb.me",
                    "call_to_action": {
                        "type": "LEARN_MORE",
                        "value": {"lead_gen_form_id": form_id},
                    },
                },
            },
            "degrees_of_freedom_spec": {
                "creative_features_spec": {
                    "image_touchups":     {"enroll_status": "OPT_IN"},
                    "image_template":     {"enroll_status": "OPT_IN"},
                    "text_optimizations": {"enroll_status": "OPT_IN"},
                    "inline_comment":     {"enroll_status": "OPT_IN"},
                }
            },
        })
        if r.status_code != 200:
            return r.json()
        return r.json()["id"]

    def delete_adcreative(self, creative_id):
        r = self._delete(str(creative_id))
        if r.status_code != 200:
            return r.json()
        return r.json()["id"]

    # ── anúncios ──────────────────────────────────────────────────────────────

    def create_ad(self, addaccount_id, ad_name, adset_id, creative_id):
        r = self._post(f"act_{addaccount_id}/ads", {
            "name": ad_name,
            "adset_id": adset_id,
            "creative": {"creative_id": creative_id},
            "status": "ACTIVE",
        })
        if r.status_code != 200:
            return r.json()
        return r.json()["id"]

    def update_ad(self, ad_id, addaccount_id, ad_name, adset_id, creative_id):
        r = self._post(str(ad_id), {
            "name": ad_name,
            "adset_id": adset_id,
            "creative": {"creative_id": creative_id},
            "status": "ACTIVE",
        })
        if r.status_code != 200:
            return r.json()
        return r.json()
