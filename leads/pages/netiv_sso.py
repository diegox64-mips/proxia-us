# leads/pages/netiv_sso.py
"""
Helper para obter um session token SSO do Netiv.
Chamado pela view leads_bot() quando o usuário acessa /leads/bot/.

SEGURANÇA:
- O shared secret NUNCA viaja no body da requisição.
- Os dados do usuário são enviados dentro de um JWT assinado com HMAC-SHA256.
- O JWT expira em 30 segundos (anti-replay).
"""
import os
import json
import hmac
import hashlib
import base64
import time
import logging
import urllib.request
import urllib.error
from pages.netiv_urls import build_netiv_api_url

logger = logging.getLogger(__name__)

# Mapeamento: grupo do Django → role do Netiv
# Explicação:
#   - "centrais" são os superadmins → ADMIN (acesso total)
#   - "clientes" e "vendas" são gestores → MANAGERIAL (quase tudo)
#   - todos os outros são operadores → COLLABORATOR (acesso básico)
ROLE_MAP = {
    "centrais": "ADMIN",
    "clientes": "MANAGERIAL",
    "vendas": "MANAGERIAL",
    "operadores": "COLLABORATOR",
    "credito": "COLLABORATOR",
    "contrato": "COLLABORATOR",
}

# Tempo de vida do JWT em segundos.
# O JWT só serve para PEDIR o session token. Depois disso, não é mais usado.
# 30 segundos é suficiente para a chamada HTTP ir e voltar.
JWT_EXPIRY_SECONDS = 30


def _base64url_encode(data: bytes) -> str:
    """
    Codifica bytes em Base64-URL (sem padding =).

    Base64 normal usa + e / que têm significados especiais em URLs.
    Base64-URL troca + por - e / por _ e remove os = finais.
    Isso é definido no padrão RFC 7515 (JWS).
    """
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _create_jwt(payload: dict, secret: str) -> str:
    """
    Cria um JWT assinado com HMAC-SHA256.
    
    Estrutura: header.payload.signature
    - header: { "alg": "HS256", "typ": "JWT" } (fixo)
    - payload: os dados (email, name, role, iat, exp)
    - signature: HMAC-SHA256(header.payload, secret)
    
    O shared secret NÃO aparece no token — ele é usado apenas para
    calcular a assinatura. Quem recebe o token usa o MESMO secret
    para recalcular a assinatura e comparar.
    """
    # Header fixo: HMAC-SHA256
    header = _base64url_encode(json.dumps(
        {"alg": "HS256", "typ": "JWT"}, separators=(",", ":")
    ).encode())

    # Payload com timestamps
    now = int(time.time())
    payload["iat"] = now                       # issued at: quando foi criado
    payload["exp"] = now + JWT_EXPIRY_SECONDS  # expires: quando expira
    payload_b64 = _base64url_encode(json.dumps(
        payload, separators=(",", ":")
    ).encode())

    # Assinatura: HMAC-SHA256 sobre "header.payload"
    signing_input = f"{header}.{payload_b64}"
    signature = hmac.new(
        secret.encode("utf-8"),
        signing_input.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    signature_b64 = _base64url_encode(signature)

    return f"{header}.{payload_b64}.{signature_b64}"


def get_netiv_sso_token(user, api_url=None, secret=None, timeout=7):
    """
    Recebe um objeto User do Django e retorna um session token SSO do Netiv.
    
    Retorna:
        str: o session token (ex: "abc123def456...")
        None: se houve erro (a página mostra uma mensagem amigável)
    """
    # ── Ler configuração: parâmetro recebido → variável de ambiente → vazio ──
    # O operador "or" em Python funciona assim:
    #   "abc" or "xyz"  →  retorna "abc"  (porque "abc" é verdadeiro)
    #   ""    or "xyz"  →  retorna "xyz"  (porque "" é falso/vazio)
    #   None  or "xyz"  →  retorna "xyz"  (porque None é falso)
    # Então: se api_url veio preenchido do Admin, usa ele.
    # Se veio None ou "", tenta a variável de ambiente.
    api_url = api_url or os.environ.get("NETIV_API_URL", "")
    if not secret:
        from pages.models import NetivConfig
        secret = NetivConfig.get_sso_secret()

    if not api_url or not secret:
        logger.error("[Netiv SSO] Variáveis NETIV_API_URL ou SSO_SHARED_SECRET não configuradas.")
        return None

    # ── Mapear o role ──
    # user.role retorna o nome do grupo do Django (ex: "centrais", "operadores")
    netiv_role = ROLE_MAP.get(user.role, "COLLABORATOR")

    # Se o usuário é superuser do Django, forçar ADMIN
    if user.is_superuser:
        netiv_role = "ADMIN"

    # ── Criar o JWT ──
    # O shared secret NÃO vai no body — está embutido na assinatura do JWT.
    jwt_token = _create_jwt(
        payload={
            "email": user.email or f"user{user.pk}@crm.local",
            "name": user.get_full_name() or user.username,
            "role": netiv_role,
            "broker_id": user.netiv_broker_id,   # NOVO
            "django_user_id": user.pk,            # NOVO — para vincular responsible
        },
        secret=secret,
    )

    # ── Enviar o JWT ao Netiv ──
    # Isso é server-to-server: o Django (EC2) chama o Netiv (Render) diretamente.
    # O navegador do usuário NÃO vê essa chamada.
    url = build_netiv_api_url(api_url, 'auth/sso')
    payload = json.dumps({"token": jwt_token}).encode("utf-8")

    try:
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("sessionToken")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        logger.error("[Netiv SSO] HTTP %s: %s", e.code, body)
        return None
    except Exception as e:
        logger.error("[Netiv SSO] Erro: %s", e)
        return None
