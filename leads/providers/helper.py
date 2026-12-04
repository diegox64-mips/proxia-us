import os
import simplejson as json

from chats.models import Context
from chats.models import Message

from clients.awshelper import WebhookHeaper
from clients.models import Company

from providers.models import Webhook

def webhook_dispatch(lead):
    if not lead.company:
        webhook = Webhook.objects.filter(central=lead.central).first()
    else:
        webhook = Webhook.objects.filter(company=lead.company).first()
    
    
    if webhook:
        wb = WebhookHeaper()

        data = json.dumps({
            "name": lead.name if lead.name else "",
            "phone": lead.phone if lead.phone else "",
            "email": lead.email if lead.email else "",
            "source": lead.provider,
            "campaign": lead.campaign if lead.campaign else "", 
            "url": webhook.url
        })

        wb.send_event(data)

