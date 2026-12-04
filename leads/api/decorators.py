import os

from django.http import JsonResponse
from functools import wraps


def token_required(view_func):
    """
    Decorator to validate 'API-Token' header for specific views.
    """
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        api_token = request.META.get('HTTP_API_TOKEN')
        if not api_token:
            return JsonResponse({"error": "Missing token in header"}, status=400)
        if api_token != os.environ.get('API_TOKEN', ''):
            return JsonResponse({"error": "Invalid token"}, status=403)
        return view_func(request, *args, **kwargs)

    return _wrapped_view
