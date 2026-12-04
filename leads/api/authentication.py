# -*- coding: utf-8 -*-

import os

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from django.contrib.auth.models import AnonymousUser

class BasicTokenAuthenticationClass(BaseAuthentication):
    """
    Custom token-based authentication class for 'api-token' header.
    """

    def authenticate(self, request):
        api_token = request.META.get('HTTP_API_TOKEN')

        if not api_token:
            raise AuthenticationFailed({"error": "missing token"})

        if api_token != os.environ.get('API_TOKEN', ''):
            raise AuthenticationFailed({"error": "Invalid token"})

        return (AnonymousUser(), None)

    def authenticate_header(self, request):
        """
        Specifies the authentication scheme for the 'WWW-Authenticate' response header.
        """
        return 'api-token'
