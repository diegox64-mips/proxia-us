import os
import json
import requests
from datetime import datetime
from api.jwt_auth import create_service_jwt
import time
import logging
from pages.models import NetivConfig
from pages.netiv_urls import build_netiv_api_url

logger = logging.getLogger(__name__)

class NetivApiClient:
    """Client to consume Netiv APIs with JWT authentication."""
    
    def __init__(self):
        config = NetivConfig.get()
        self.base_url = (config.netiv_api_url or os.environ.get('NETIV_API_URL', '')).strip()
        if not self.base_url:
            raise ValueError("NETIV_API_URL not configured (Admin ou env var)")

    def _send_request(self, url, method, params, data):
        jwt_token = create_service_jwt(issuer='django')
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {jwt_token}',
        }
        logger.debug("[NetivApiClient] %s %s", method, url)
        return requests.request(
            method=method, url=url, headers=headers,
            params=params, json=data, timeout=15,
        )

    @staticmethod
    def _should_try_legacy_route(response, method):
        if response.status_code == 404 and method.upper() == 'GET':
            return True
        if response.status_code != 401:
            return False
        try:
            payload = response.json()
        except ValueError:
            return False
        return isinstance(payload, dict) and payload.get('code') in {
            'SESSION_INVALID', 'UNAUTHENTICATED',
        }

    def _make_request(self, endpoint: str, method: str = 'GET', params: dict = None, data: dict = None, max_retries: int = 3):
        """
        Faz requisição autenticada à API NETIV com retry automático.
        Tentativa 1 falha → espera 5s → Tentativa 2 falha → espera 10s → Tentativa 3 falha → retorna erro.
        Tenta a rota legada uma vez em falhas de roteamento reconhecidas.
        Demais erros 4xx encerram a chamada sem retry.
        """
        url = build_netiv_api_url(self.base_url, f'service{endpoint}')
        fallback_used = False

        for attempt in range(max_retries):
            try:
                response = self._send_request(url, method, params, data)
                if not fallback_used and self._should_try_legacy_route(response, method):
                    fallback_used = True
                    url = build_netiv_api_url(self.base_url, f'api/service{endpoint}')
                    logger.warning(
                        "[NetivApiClient] %s %s: HTTP %d na rota normalizada; tentando rota legada",
                        method, endpoint, response.status_code,
                    )
                    response = self._send_request(url, method, params, data)

                # WAF bloqueou — retry não resolve
                if response.status_code == 403:
                    logger.error("[NetivApiClient] BLOCKED by WAF (403): %s", url)
                    return {'error': 'WAF blocked request (403)', 'status': 403}

                if response.ok:
                    return response.json()

                # Erro temporário do servidor (5xx) — retry
                if response.status_code >= 500:
                    wait = 2 ** attempt * 5  # 5s, 10s, 20s
                    logger.warning("[NetivApiClient] %s %s → HTTP %d, retry %d/%d in %ds",
                        method, endpoint, response.status_code, attempt + 1, max_retries, wait)
                    time.sleep(wait)
                    continue

                # Erro do cliente (400, 401, 404) — sem retry
                logger.error("[NetivApiClient] %s %s → HTTP %d", method, endpoint, response.status_code)
                return {'error': response.text, 'status': response.status_code}

            except requests.RequestException as e:
                wait = 2 ** attempt * 5
                logger.warning("[NetivApiClient] %s %s → Connection error, retry %d/%d in %ds: %s",
                    method, endpoint, attempt + 1, max_retries, wait, e)
                time.sleep(wait)

        logger.error("[NetivApiClient] %s %s → Max retries (%d) exceeded", method, endpoint, max_retries)
        return {'error': 'Max retries exceeded', 'status': 0}
    
    # === Conversations ===
    def get_conversations(self, filters: dict = None):
        """List conversations from Netiv."""
        params = filters or {}
        return self._make_request('/conversations', params=params)
    
    def get_conversation(self, conversation_id: int):
        """Get specific conversation from Netiv."""
        return self._make_request(f'/conversations/{conversation_id}')
    
    # === Appointments ===
    def get_appointments(self, filters: dict = None):
        """List appointments from Netiv."""
        params = filters or {}
        return self._make_request('/appointments', params=params)
    
    def get_appointment(self, appointment_id: int):
        """Get specific appointment from Netiv."""
        return self._make_request(f'/appointments/{appointment_id}')
    
    # === Corretores ===
    def get_corretores(self, active_only: bool = False, enterprise_id: int = None):
        """List corretores from Netiv."""
        params = {}
        if active_only:
            params['active_only'] = 'true'
        if enterprise_id:
            params['enterprise_id'] = str(enterprise_id)
        return self._make_request('/corretores', params=params)
    
    def get_corretor(self, corretor_id: int):
        """Get specific corretor from Netiv."""
        return self._make_request(f'/corretores/{corretor_id}')
    
    # === Enterprises ===
    def get_enterprises(self, active_only: bool = True, filters: dict = None):
        """List enterprises from Netiv."""
        params = {'active_only': 'true' if active_only else 'false'}
        if filters:
            params.update(filters)
        return self._make_request('/enterprises', params=params)
    
    def get_enterprise(self, enterprise_id: int):
        """Get specific enterprise from Netiv."""
        return self._make_request(f'/enterprises/{enterprise_id}')

    def create_enterprise(self, data: dict):
        """Create a new enterprise in Netiv (POST /api/service/enterprises)."""
        return self._make_request('/enterprises', method='POST', data=data)

    def update_enterprise(self, enterprise_id: int, data: dict):
        """Update an existing enterprise in Netiv (PATCH /api/service/enterprises/:id)."""
        return self._make_request(f'/enterprises/{enterprise_id}', method='PATCH', data=data)

def get_netiv_api_client():
    """Create a client with the current Admin configuration."""
    return NetivApiClient()

# Helper functions for common use cases
def sync_netiv_conversations_to_django(phone: str = None, limit: int = 50):
    """Sync conversations from Netiv to Django for a specific phone or all recent ones."""
    filters = {}
    if phone:
        filters['contact_phone'] = phone
    filters['page_size'] = str(limit)
    
    result = get_netiv_api_client().get_conversations(filters)
    
    if 'error' in result:
        print(f"[Sync] Failed to fetch conversations: {result['error']}")
        return []
    
    conversations = result.get('conversations', [])
    
    # Import here to avoid circular imports
    from chats.models import Context
    from chats.lead_entry_filters import should_reject_netiv_entry
    from chats.duplicate_lead import find_active_duplicate_lead, register_duplicate_entry_log
    from clients.models import Company
    from pages.netiv_utils import get_netiv_central

    central = get_netiv_central()
    if not central:
        logger.error("[Sync] NetivConfig.netiv_central não configurado, pulando")
        return []
    company = Company.objects.filter(central=central).first()
    
    synced_count = 0
    for conv in conversations:
        name = conv.get('customer_name')
        phone = conv.get('contact_phone')
        if should_reject_netiv_entry(central.pk, name):
            logger.info(
                "[Netiv Sync] Entrada ignorada: invalid_name central_id=%s "
                "conversation_id=%s",
                central.pk, conv.get('id'),
            )
            continue

        conversation_id = conv.get('id')
        existing = None
        if conversation_id:
            existing = Context.objects.filter(
                netiv_conversation_id=conversation_id,
            ).first()
            if existing and existing.central_id != central.pk:
                continue

        if existing:
            if name and not existing.name:
                existing.name = name
                existing.save(update_fields=['name', 'modified_date'])
                synced_count += 1
            continue

        if company:
            other_channel_dup = find_active_duplicate_lead(
                company, phone,
            )
            if other_channel_dup:
                register_duplicate_entry_log(other_channel_dup, "Netiv IA (sync)")
                continue

        Context.objects.create(
            central=central,
            company=company,
            provider='netiv_sync',
            status='1',
            source='Netiv IA',
            name=name or '',
            phone=phone,
            rating=conv.get('lead_temperature', '1'),
            netiv_conversation_id=conversation_id,
        )
        synced_count += 1
    
    print(f"[Sync] Synced {synced_count} conversations from Netiv")
    return conversations

def sync_netiv_appointments_to_django(date_from: str = None, date_to: str = None):
    """Sync appointments from Netiv to Django for a date range."""
    filters = {}
    if date_from:
        filters['date_from'] = date_from
    if date_to:
        filters['date_to'] = date_to
    
    result = get_netiv_api_client().get_appointments(filters)
    
    if 'error' in result:
        print(f"[Sync] Failed to fetch appointments: {result['error']}")
        return []
    
    appointments = result.get('appointments', [])
    
    # Import here to avoid circular imports
    from chats.models import LeadSchedule, Context
    from chats.lead_entry_filters import should_reject_netiv_entry
    from pages.netiv_utils import get_netiv_central

    central = get_netiv_central()
    
    synced_count = 0
    for apt in appointments:
        if central and should_reject_netiv_entry(
            central.pk, apt.get('customer_name')
        ):
            logger.info(
                "[Sync] Agendamento ignorado: invalid_name central_id=%s",
                central.pk,
            )
            continue

        # Find or create lead
        lead, created = Context.objects.get_or_create(
            phone=apt['customer_phone'],
            defaults={
                'name': apt['customer_name'],
                'origin': 'netiv_sync',
                'status': 'agendado',
            }
        )
        
        # Check if schedule already exists
        existing = LeadSchedule.objects.active().filter(
            lead=lead,
            date=datetime.fromisoformat(apt['start_at'][:10]),
            time=apt['start_at'][11:16]  # Extract HH:MM from ISO datetime
        ).first()
        
        if not existing:
            LeadSchedule.objects.create(
                lead=lead,
                date=datetime.fromisoformat(apt['start_at'][:10]),
                time=apt['start_at'][11:16],
                status=apt['status'],
                notes=apt.get('notes', ''),
                created_at=datetime.fromisoformat(apt['created_at'].replace('Z', '+00:00')),
            )
            synced_count += 1
    
    print(f"[Sync] Synced {synced_count} appointments from Netiv")
    return appointments
