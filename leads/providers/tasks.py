# -*- coding: utf-8 -*-

from requests.api import get
from leads.celery import app
from celery import shared_task
from datetime import datetime, timedelta

import csv
import re
import io
import os
import requests
import simplejson as json

from urllib.request import urlopen

from clients.models import User
from clients.models import Central, Company
from clients.facebookads_helper import FB_GRAPH_VERSION

from chats.models import Context
from chats.models import Message

from providers.models import ImportLeads
from providers.models import FacebookProvider
from providers.models import WhatsappProvider

from distributions.models import LandingPageDistribution
from distributions.models import ManualRouletteDistribution
from distributions.helper import distribution_orchestrator

from pages.helper import generate_uuid
from providers.helper import webhook_dispatch
from clients.awshelper import CloudWatchLogs, ActiveCampaignClient

import logging

logger = logging.getLogger(__name__)

# (conexão, leitura) em segundos. Sem timeout, uma URL travada prendia um dos poucos
# processos do worker indefinidamente.
CSV_DOWNLOAD_TIMEOUT = (5, 60)


def _download_csv_text(url):
    """Baixa o CSV de importação. Falha em timeout ou status HTTP de erro."""
    response = requests.get(url, timeout=CSV_DOWNLOAD_TIMEOUT)
    response.raise_for_status()
    return response.text

def _website_field_key(name):
    """Nome do campo normalizado: o que está nos últimos colchetes, se houver
    (Elementor/WPForms mandam `form_fields[phone]`), em minúsculas."""
    name = (name or "").strip()
    match = re.search(r"\[([^\[\]]+)\]$", name)
    return (match.group(1) if match else name).strip().lower()


@shared_task
def process_website_lead(payload):
    lead = json.loads(payload)
    token = None
    for f in lead:
        if "landingpage_token" in f["name"]:
            token = f["value"]
        if "proxia_token" in f["name"]:
            token = f["value"]
	
    if token:
        form = LandingPageDistribution.objects.filter(token=token).first()
        if form and form.token == token:
            # ── Checagem de duplicidade por telefone (só quando a company já é fixa) ──
            if form.company:
                phone_candidate = next(
                    (l['value'] for l in lead if _website_field_key(l['name']) in ('phone', 'telefone', 'tel')),
                    None,
                )
                email_candidate = next(
                    (l['value'] for l in lead if _website_field_key(l['name']) == 'email'),
                    None,
                )
                from chats.duplicate_lead import find_active_duplicate_lead, register_duplicate_entry_log
                existing_dup = find_active_duplicate_lead(
                    form.company, phone_candidate, email_candidate
                )
                if existing_dup:
                    register_duplicate_entry_log(existing_dup, "Site")
                    return

            encoded = []
            source = generate_uuid()
            if form.company:
                context, created = Context.objects.get_or_create(central=form.central, company=form.company, provider='site', source=str(source))
            else:
                context, created = Context.objects.get_or_create(central=form.central, provider='site', source=str(source))
            for l in lead:
                key = _website_field_key(l['name'])
                if key in ('name', 'nome'):
                    context.name = l['value']
                if key in ('phone', 'telefone', 'tel'):
                    context.phone = l['value']
                if key == 'email':
                    context.email = l['value']
                if key == 'campaign':
                    context.campaign = l['value']
                encoded.append(l['name'] + ': ' + l['value'])
            
            if context.name is None or context.name == "" or context.phone is None or context.phone == "" or context.email is None or context.email == "":
                context.delete()
                return

            encoded = 'Dados do Lead:\n\n' + '\n'.join(encoded)
            message, created = Message.objects.get_or_create(context=context, internal=False)
            
            if created:
                print ("Got website lead with id: " + str(context.pk))
                context.status = '1'
                context.campaign = form.name
                context.save()
                message.content = encoded
                message.save()

                distribution_orchestrator(context, None, form.pk)
                # webhook_dispatch(context)
                
                active_campaign_form_token = os.environ.get('ACTIVE_CAMPAIGN_FORM_TOKEN', '')
                active_campaign_api_url = os.environ.get('ACTIVE_CAMPAIGN_API_URL', '')
                active_campaign_api_token = os.environ.get('ACTIVE_CAMPAIGN_API_TOKEN', '')
                active_campaign_form_id = os.environ.get('ACTIVE_CAMPAIGN_FORM_ID', '')
                if all([active_campaign_form_token, active_campaign_api_url, active_campaign_api_token, active_campaign_form_id]) and form.token == active_campaign_form_token:
                    active_campaign = ActiveCampaignClient(
                        api_url=active_campaign_api_url,
                        api_token=active_campaign_api_token,
                        form_id=active_campaign_form_id
                    )

                    active_campaign.add_contact(
                        email=context.email,
                        first_name=context.name,
                        phone=context.phone,
                        tag="Lead Final - Montaresa"
                    )

@shared_task
def process_whatsapp_atom_message(lead):
    whatsapp = WhatsappProvider.objects.filter(number=lead["client"]).first()
    if not whatsapp:
        return
    
    lead_phone = lead["chatId"].replace("55", "", 1).replace("@c.us", "")

    context = Context.objects.filter(central=whatsapp.central, company=whatsapp.company, phone=lead_phone).last()
    if not context:
        context, created = Context.objects.get_or_create(
            central=whatsapp.central, 
            company=whatsapp.company, 
            provider="whatsapp-bot", 
            source=lead["chatId"]
        )

    message = Message(content=lead['content'], internal=lead["internal"], context=context)

    user_data = lead.get("user_data", {})
    context.name = context.name or user_data.get("name")
    context.email = context.email or user_data.get("email")
    context.phone = context.phone or lead["chatId"].replace("55", "", 1).replace("@c.us", "")

    if lead["contentType"] == "media":
        message.message_type = "media"
        message.media = lead["media"]

    context.status = '1'

    context.save()
    message.save()

@shared_task
def import_leads_from_csv():
    csvi = ImportLeads.objects.filter(imported=False, file_type="fbcsv")
    for c in csvi:
        try:
            csvio = io.StringIO(_download_csv_text(c.csv), newline="")
            rows = csv.DictReader((line.replace('\0','') for line in csvio), delimiter="\t")
            for r in rows:
                source = generate_uuid()
                if "\ufeffid" in r:
                    source = r["\ufeffid"].replace("l:", "")
                if "ÿþid" in r:
                    source = r["ÿþid"].replace("l:", "")  
                
                if "id" in r:
                    source = r["id"].replace("l:", "")
                
                name = None
                if "full_name" in r:
                    name = r["full_name"]
                if "nome_completo" in r:
                    name = r["nome_completo"]

                email = None
                if "email" in r:
                    email = r["email"]
    
                phone = None
                if "phone_number" in r:
                    phone = r['phone_number'].replace('p:+', '')
                if "telefone" in r:
                    phone = r['telefone'].replace('p:+', '')
                
                phone = phone.replace('p:', '').lstrip('*')
                from chats.duplicate_lead import normalize_phone
                phone = normalize_phone(phone) or ''

                campaing = r['form_name']

                name = name if name else ''
                email = email if email else ''
                phone = phone if phone else ''
                campaing = campaing if campaing else ''

                if c.company:
                    context = Context(
                        central=c.central, company=c.company,
                        provider='fb_mkt', source=str(source),
                        strategic_origin='imported',
                    )
                else:
                    context = Context(
                        central=c.central, provider='fb_mkt', source=str(source),
                        strategic_origin='imported',
                    )
                if c.responsible:
                    context.responsible = c.responsible

                msg = ('Nome da Campanha: '+ campaing + '\n\nDados Cadastrados:\n\n' + name + '\n' + email + '\n' + phone)
                context.status = '1'
                context.campaign = campaing
                context.name = name
                context.email = email
                context.phone = phone
                context.imported = True
                context.save()

                Message.objects.create(context=context, internal=False, content=msg)
                distribution_orchestrator(
                    context,
                    r['form_id'].replace('f:', ''),
                    allow_manual_roulette=True,
                )
                webhook_dispatch(context)

            print ("Success on Importing CSV")
            c.imported = True
            c.save()
        except Exception:
            # Isola o arquivo com problema: os demais seguem sendo importados.
            # Fica imported=False e será tentado de novo na próxima importação.
            logger.exception("import_leads_from_csv: falha ao importar ImportLeads id=%s", c.pk)

@shared_task
def base_import_from_csv():
    csvi = ImportLeads.objects.filter(imported=False, file_type="basecsv")
    for c in csvi:
        try:
            csvio = io.StringIO(_download_csv_text(c.csv), newline="")
            row = csv.DictReader(csvio, delimiter=';')
            for r in row:
                name = r["nome"] if "nome" in r else None
                phone = r["telefone"] if "telefone" in r else None
                email = r["email"] if "email" in r else None
                campaign = r["campanha"] if "campanha" in r else ""
                source = r["origem"] if "origem" in r else ""
                description_1 = r["descricao_1"] if "descricao_1" in r else ""
                description_2 = r["descricao_2"] if "descricao_2" in r else ""
                description_3 = r["descricao_3"] if "descricao_3" in r else ""

                if name and phone and email:
                    if c.company and c.provider != 'fb_mkt':
                        from chats.duplicate_lead import find_active_duplicate_lead, register_duplicate_entry_log
                        existing_dup = find_active_duplicate_lead(
                            c.company, phone, email,
                        )
                        if existing_dup:
                            register_duplicate_entry_log(
                                existing_dup, f"Importação CSV ({c.provider})"
                            )
                            continue

                    context = Context(
                        central=c.central,
                        company=c.company,
                        provider=c.provider,
                        email=email,
                        status='1',
                        strategic_origin='imported',
                    )
                    msg = (f"Dados:\n\n{name}\n{phone}\n{email}\n{campaign}\n{source}\n{description_1}\n{description_2}\n{description_3}")

                    if c.responsible:
                        context.responsible = c.responsible

                    context.source = str(generate_uuid())
                    context.status = '1'
                    context.name = name
                    context.email = email
                    context.phone = phone
                    context.campaign = campaign
                    context.imported = True
                    context.save()

                    Message.objects.create(context=context, internal=False, content=msg)

                    manual_roulette_is_active = (
                        c.provider == 'fb_mkt'
                        and c.company
                        and c.company.manual_roulette_enabled
                        and ManualRouletteDistribution.objects.filter(
                            company=c.company,
                            is_active=True,
                            activated_at__isnull=False,
                        ).exists()
                    )
                    distribution_orchestrator(
                        context,
                        allow_manual_roulette=manual_roulette_is_active,
                    )
                    webhook_dispatch(context)

            print ("Success on Importing CSV")
            c.imported = True
            c.save()
        except Exception:
            logger.exception("base_import_from_csv: falha ao importar ImportLeads id=%s", c.pk)

@shared_task(bind=True, autoretry_for=(Exception,), retry_kwargs={'max_retries': 5, 'countdown': 900})
def process_fb_ads_leads(self, payload):
    import logging
    logger = logging.getLogger(__name__)

    leads = json.loads(payload)
    page_id = leads["entry"][0]["changes"][0]["value"]["page_id"]
    lead_id = leads["entry"][0]["changes"][0]["value"]["leadgen_id"]
    form_id = leads["entry"][0]["changes"][0]["value"]["form_id"]

    try:
        page = FacebookProvider.objects.get(central__active=True, page_id=page_id)
    except FacebookProvider.DoesNotExist:
        return

    if page.company and not page.company.active:
        return

    context = Context(
        central=page.central,
        company=page.company,
        provider='fb_mkt',
        source=str(lead_id),
        strategic_origin='meta',
    )
    created = True

    # Passa a True quando o lead já foi gravado com seus dados. A partir daí uma
    # falha (distribuição, webhook) não pode apagar o lead nem reenfileirar a task.
    lead_saved = False

    try:
        # Token via params — não expõe no URL que fica em logs
        response = requests.get(
            f"https://graph.facebook.com/{FB_GRAPH_VERSION}/{lead_id}",
            params={"fields": "id,adset_id,campaign_name,campaign_id,field_data", "access_token": page.token},
            timeout=15,
        )
        if response.status_code != 200:
            raise ValueError(f"Meta API retornou {response.status_code}: {response.text}")

        data = response.json()
        if "error" in data:
            raise ValueError(f"Meta API error: {data['error']}")

        campaign = "Não foi possível buscar."
        if "campaign_name" in data:
            campaign = data["campaign_name"]
        else:
            form_response = requests.get(
                f"https://graph.facebook.com/{FB_GRAPH_VERSION}/{form_id}",
                params={"fields": "id,name", "access_token": page.page_token},
                timeout=15,
            )
            if form_response.status_code == 200:
                form_data = form_response.json()
                if "name" in form_data:
                    campaign = form_data["name"]

        encoded = []
        for field in data.get("field_data", []):
            value = field["values"][0]
            encoded.append(value)
            try:
                field_name = field["name"]
                if "full_name" in field_name or "first_name" in field_name or "nome_completo" in field_name:
                    context.name = value
                elif "email" in field_name or "e-mail" in field_name:
                    context.email = value
                elif "phone_number" in field_name or "telefone" in field_name:
                    context.phone = value
            except Exception as field_ex:
                logger.warning(f"process_fb_ads_leads: erro ao mapear campo '{field.get('name')}': {field_ex}")

        encoded_text = "Campanha: " + campaign + "\n\nDados Cadastrados:\n" + "\n".join(encoded)

        if created:
            if page.responsible:
                context.responsible = page.responsible
            context.status = "1"
            context.campaign = campaign
            context.save()
            Message(context=context, content=encoded_text, internal=False).save()
            lead_saved = True

            distribution_orchestrator(
                context,
                form_id,
                allow_manual_roulette=True,
            )
            webhook_dispatch(context)

    except Exception as ex:
        if lead_saved:
            # Lead já está no banco (no bolsão, se a distribuição falhou). Reenfileirar
            # recriaria o lead e repetiria distribuição/webhook; só registra a falha.
            logger.exception(
                f"process_fb_ads_leads: lead {lead_id} (page {page_id}) salvo, mas falhou "
                f"após a gravação (distribuição/webhook): {ex}"
            )
            return

        logger.error(
            f"process_fb_ads_leads: erro ao processar lead {lead_id} (page {page_id}) "
            f"[tentativa {self.request.retries + 1}]: {ex}"
        )
        # Só apaga o context se foi criado nesta execução — evita perder leads existentes
        if created and context.pk:
            context.delete()
        # Relança para o autoretry_for do decorator reenfileirar. Sem isso a task
        # terminava "com sucesso" e o lead era descartado em qualquer falha da Meta.
        raise
