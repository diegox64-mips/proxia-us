import requests
import hashlib
import time
import logging

from clients.facebookads_helper import FB_GRAPH_VERSION

logger = logging.getLogger(__name__)

class FacebookCAPI:
    def __init__(self, access_token, pixel_id, test_event_code=None):
        self.access_token = access_token
        self.pixel_id = pixel_id
        self.test_event_code = test_event_code
        self.url = f"https://graph.facebook.com/{FB_GRAPH_VERSION}/{pixel_id}/events"
    
    def hash_data(self, data):
        """Hash sensitive data using SHA256"""
        if data:
            return hashlib.sha256(data.lower().strip().encode()).hexdigest()
        return None
    
    def send_event(self, event_name, user_data, custom_data=None, event_source_url=None, event_id=None):
        """
        Send conversion event to Facebook CAPI

        Args:
            event_name: Nome do evento (Lead, Contact, etc)
            user_data: Dados do usuário (email, phone, name, client_ip_address, client_user_agent)
            custom_data: Dados customizados adicionais
            event_source_url: URL da página onde o evento ocorreu (melhora o match rate)
            event_id: ID único para deduplicação com o Pixel do browser
        """
        hashed_user_data = {}

        if user_data.get('email'):
            hashed_user_data['em'] = [self.hash_data(user_data['email'])]

        if user_data.get('phone'):
            hashed_user_data['ph'] = [self.hash_data(user_data['phone'])]

        if user_data.get('first_name'):
            hashed_user_data['fn'] = [self.hash_data(user_data['first_name'])]

        if user_data.get('last_name'):
            hashed_user_data['ln'] = [self.hash_data(user_data['last_name'])]

        if user_data.get('zip_code'):
            hashed_user_data['zp'] = [self.hash_data(user_data['zip_code'])]

        if user_data.get('city'):
            hashed_user_data['ct'] = [self.hash_data(user_data['city'])]

        if user_data.get('state'):
            hashed_user_data['st'] = [self.hash_data(user_data['state'])]

        # Campos não hasheados — enviados direto para melhorar atribuição
        if user_data.get('client_ip_address'):
            hashed_user_data['client_ip_address'] = user_data['client_ip_address']

        if user_data.get('client_user_agent'):
            hashed_user_data['client_user_agent'] = user_data['client_user_agent']

        if user_data.get('fbp'):
            hashed_user_data['fbp'] = user_data['fbp']

        if user_data.get('fbc'):
            hashed_user_data['fbc'] = user_data['fbc']

        event_payload = {
            "event_name": event_name,
            "event_time": int(time.time()),
            "action_source": "website",
            "user_data": hashed_user_data,
        }

        if event_source_url:
            event_payload["event_source_url"] = event_source_url

        if event_id:
            event_payload["event_id"] = event_id

        payload = {
            "data": [event_payload],
            "access_token": self.access_token
        }

        # Adiciona test_event_code se estiver em modo teste
        if self.test_event_code:
            payload["test_event_code"] = self.test_event_code

        if custom_data:
            payload["data"][0]["custom_data"] = custom_data
        
        try:
            response = requests.post(self.url, json=payload, timeout=10)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            logger.error(f"Erro na requisição CAPI: {str(e)}")
            raise