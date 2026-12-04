import os
import time
import redis
import requests
import simplejson as json

from chats.models import Context
from chats.models import Message

from clients.models import Central, Company, User
from clients.facebookads_helper import FB_GRAPH_VERSION

from providers.models import FacebookProvider
from distributions.helper import distribution_orchestrator

from django.core.management.base import BaseCommand
import logging

logger = logging.getLogger(__name__)

class Command(BaseCommand):
	def handle(self, *args, **options):
		self.stdout.write(self.style.SUCCESS('Successfully initiated Facebook ADS Provider'))
		r = redis.StrictRedis(host=os.environ['REDIS_URL'], port=6379, db=0)
		while True:
			m = r.brpop('proxia.facebookads.input')
			try:
				if m:
					leads = json.loads(m[1])
					print (leads)
					page_id = leads["entry"][0]["changes"][0]["value"]["page_id"]
					lead = leads["entry"][0]["changes"][0]["value"]["leadgen_id"]
					form_id = leads["entry"][0]["changes"][0]["value"]["form_id"]

					page = FacebookProvider.objects.get(central__active=True, page_id=page_id)
					if page:
						if page.company:
							if not page.company.active:
								continue
							context = Context(central=page.central, company=page.company, provider='fb_mkt', source=str(lead), strategic_origin='meta')
						else:
							context = Context(central=page.central, provider='fb_mkt', source=str(lead), strategic_origin='meta')
						created = True

						response = requests.get(f"https://graph.facebook.com/{FB_GRAPH_VERSION}/{str(lead)}?fields=id,adset_id,campaign_name,campaign_id,field_data&access_token={str(page.token)}")
						data = response.json()
						
						campaing = "Não foi possível buscar."
						if "campaign_name" in data:
							campaing = data["campaign_name"]
						else:
							request_form = requests.get(f"https://graph.facebook.com/{FB_GRAPH_VERSION}/{str(form_id)}?fields=id,name&access_token={str(page.page_token)}")
							request_form = request_form.json()
							print (request_form)
							if "name" in request_form:
								campaing = request_form["name"]

					
						encoded = []
						msg = list(data['field_data'])
						for i in msg:
							msg = i['values'][0]
							encoded.append(msg)
							try:
								if "full_name" in i["name"] or "first_name" in i["name"] or "nome_completo" in i["name"]:
									context.name = i["values"][0]
								if 'email' in i['name'] or 'e-mail' in i['name']:
									context.email = i['values'][0]
								if 'phone_number' in i["name"] or "telefone" in i["name"]:
									context.phone = i['values'][0]
							except Exception:
								logger.exception("[fbads_provider] Falha ao ler campo %s do lead", i.get("name"))
							
						encoded = 'Campanha: '+ campaing +'\n\nDados Cadastrados:\n' + '\n'.join(encoded)

						if created:
							message = Message(context=context, content=encoded, internal=False)
							print ("Got leads for campaign, with id " + str(lead) + ' to: ' + str(page_id))
							if page.responsible != None:
								context.responsible = page.responsible
							context.status = '1'
							context.campaign = campaing
							context.save()
							message.save()

							

							distribution_orchestrator(
                                    context,
                                    form_id,
                                    allow_manual_roulette=True,
                                )
							print ("--------------------------------------")
			except Exception:
				logger.exception("[fbads_provider] Falha ao processar leads da página")
			time.sleep(5)
