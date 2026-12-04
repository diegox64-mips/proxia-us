import os
import json
import hmac
import hashlib
import base64
import time
from functools import wraps
from django.http import JsonResponse
from django.core.exceptions import PermissionDenied

# Reutiliza a mesma lógica de netiv_sso.py para consistência
JWT_EXPIRY_SECONDS = 30  # 30 segundos para chamadas de serviço

def _base64url_encode(data: bytes) -> str:
    """Base64 URL-safe encoding without padding."""
    return base64.urlsafe_b64encode(data).decode('utf-8').rstrip('=')

def _base64url_decode(data: str) -> bytes:
    """Base64 URL-safe decoding with padding."""
    # Add padding if needed
    padding = '=' * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)

def _create_jwt(payload: dict, secret: str) -> str:
    """Create JWT signed with HMAC-SHA256 (same as netiv_sso.py)."""
    now = int(time.time())
    
    # Header
    header = {"alg": "HS256", "typ": "JWT"}
    header_b64 = _base64url_encode(json.dumps(header, separators=(',', ':')).encode())
    
    # Payload with standard claims
    payload["iat"] = now
    payload["exp"] = now + JWT_EXPIRY_SECONDS
    payload_b64 = _base64url_encode(json.dumps(payload, separators=(',', ':')).encode())
    
    # Signature
    signature_input = f"{header_b64}.{payload_b64}"
    signature = hmac.new(secret.encode(), signature_input.encode(), hashlib.sha256).digest()
    signature_b64 = _base64url_encode(signature)
    
    return f"{header_b64}.{payload_b64}.{signature_b64}"

def _verify_jwt(token: str, secret: str) -> dict | None:
    """Verify JWT signed with HMAC-SHA256 (same as netiv_sso.py)."""
    try:
        parts = token.split('.')
        if len(parts) != 3:
            return None
        
        header_b64, payload_b64, signature_b64 = parts
        
        # Verify signature
        signature_input = f"{header_b64}.{payload_b64}"
        expected_sig = hmac.new(secret.encode(), signature_input.encode(), hashlib.sha256).digest()
        expected_sig_b64 = _base64url_encode(expected_sig)
        
        # Timing-safe compare
        if not hmac.compare_digest(signature_b64, expected_sig_b64):
            return None
        
        # Decode and validate payload
        payload = json.loads(_base64url_decode(payload_b64))
        now = int(time.time())
        
        # Validate expiration and issued at
        if 'exp' in payload and now > payload['exp']:
            return None
        if 'iat' in payload and payload['iat'] > now + 60:  # Allow 60s clock skew
            return None
        
        return payload
    except Exception:
        return None

def create_service_jwt(issuer: str = "django", extra_claims: dict | None = None) -> str:
    """Create JWT for service-to-service communication."""
    from pages.models import NetivConfig
    secret = NetivConfig.get_sso_secret()
    if not secret:
        raise ValueError("SSO_SHARED_SECRET not configured (nem no Admin, nem na env var)")
    
    payload = {"iss": issuer}
    if extra_claims:
        payload.update(extra_claims)
    
    return _create_jwt(payload, secret)

def jwt_required(allowed_issuers: list[str] = ["netiv"]):
    """
    Decorator to protect views with JWT authentication.
    
    Args:
        allowed_issuers: List of allowed issuers (default: ["netiv"])
    """
    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(request, *args, **kwargs):
            # Extract JWT from Authorization header
            auth_header = request.META.get('HTTP_AUTHORIZATION', '')
            if not auth_header.startswith('Bearer '):
                return JsonResponse({'error': 'Missing or invalid Authorization header'}, status=401)
            
            token = auth_header[7:]  # Remove 'Bearer '
            from pages.models import NetivConfig
            secret = NetivConfig.get_sso_secret()
            if not secret:
                return JsonResponse({'error': 'JWT not configured'}, status=500)
            
            # Verify JWT
            payload = _verify_jwt(token, secret)
            if not payload:
                return JsonResponse({'error': 'Invalid or expired JWT'}, status=401)
            
            # Verify issuer
            issuer = payload.get('iss')
            if not issuer or issuer not in allowed_issuers:
                return JsonResponse({'error': 'Invalid JWT issuer'}, status=401)
            
            # Attach payload to request for use in view
            request.jwt_payload = payload
            return view_func(request, *args, **kwargs)
        
        return wrapped_view
    return decorator
