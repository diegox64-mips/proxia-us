# -*- coding: utf-8 -*-

import base64
import hashlib

from clients.models import User

from rest_framework import status
from rest_framework import exceptions
from rest_framework import authentication
from rest_framework.response import Response

from rest_framework.authtoken.models import Token

class TokenAuthenticationClass(authentication.BaseAuthentication):
    def authenticate(self, request):
        header = request.META.get('HTTP_AUTHORIZATION', None) 
        if not header:
            raise exceptions.AuthenticationFailed({
                "error": "missing token"
            })

        if header.startswith("Bearer"):
            header = header.replace("Bearer ", "")
            try:
                token = Token.objects.get(key=header)
                if token:
                    client = User.objects.filter(pk=token.user.pk, is_active=True).first()
                    if not client:
                        raise exceptions.AuthenticationFailed({
                            "error_code": "EXPIRED_TOKEN",
                        })
                    if client.groups.filter(name='recepcionistas').exists():
                        raise exceptions.AuthenticationFailed({
                            "error_code": "PROFILE_NOT_ALLOWED",
                        })
                    request.client = client                
                    return (client, None)

            except Token.DoesNotExist:
                raise exceptions.AuthenticationFailed({
                        "error_code": "INVALID_TOKEN"
                    }
                )
        else:
            raise exceptions.AuthenticationFailed({
                "error_code": "MISSING_AUTHORIZATION"
            })

       
