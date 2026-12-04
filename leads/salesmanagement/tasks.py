# -*- coding: utf-8 -*-

from requests.api import get
from leads.celery import app
from celery import shared_task

from chats.models import ContextHistory

from datetime import datetime

from pages.helper import mask_money

from clients.awshelper import PDFGeneratorkHelper
from salesmanagement.models import Proposal, DocumentationAnalysis, ProposalValues, ProposalSimulation

@shared_task
def generate_proposal_pdf(proposal):
    print ('initializing proposal pdf generator')

    proposal = Proposal.objects.get(id=proposal)

    analysis = DocumentationAnalysis.objects.get(reservation=proposal.reservation)
    proposal_values = ProposalValues.objects.filter(proposal=proposal).order_by('payment_type', 'payment_date')

    financing = None
    proposal_data = []

    payment_values_total = 0
    for p in proposal_values:
        payment_values_total = payment_values_total + p.total_value
        proposal_data.append({
            "payment_type": p.get_type,
            "total_value": mask_money(p.total_value),
            "payment_date": (p.payment_date).strftime("%d-%m-%Y"),
            "individual_value": mask_money(p.individual_value),
            "instalment_quantity": p.instalment_quantity
        })

    observations = ""
    if proposal.observations:
        observations = proposal.observations
    elif analysis.observacoes:
        observations = analysis.observacoes

    req = {
        "proposal_type": analysis.payment_type,
        "unit": {
            "empreendimento": proposal.reservation.unit.empreendimento.name,
            "empreendimento_city": proposal.reservation.unit.empreendimento.city,
            "logo_empreendimento": proposal.reservation.unit.empreendimento.logo if proposal.reservation.unit.empreendimento.logo else "",
            "logo_construtora": proposal.reservation.unit.empreendimento.logo_construtora if proposal.reservation.unit.empreendimento.logo_construtora else "",
            "name": proposal.reservation.unit.name,
            "block": proposal.reservation.unit.block.name,
            "andar": proposal.reservation.unit.number,
            "number": proposal.reservation.unit.number,
            "floor": proposal.reservation.unit.floor
        },
        "lead": {
            "id": proposal.reservation.lead.id,
            "company": proposal.reservation.lead.company.name,
            "responsible": proposal.reservation.lead.responsible.first_name if proposal.reservation.lead.responsible else "",
            "name": proposal.reservation.lead.name,
            "phone": proposal.reservation.lead.phone
        },
        "financing": financing,
        "proposal": {
            "valor_total_venda": mask_money(proposal.valor_total_venda) if proposal.valor_total_venda else "R$ 0,00",
            "valor_avaliacao": mask_money(proposal.valor_avaliacao) if proposal.valor_avaliacao else "R$ 0,00",
            "observations": observations,
            "valor_total_comissao": mask_money(proposal.valor_total_comissao)  if proposal.valor_total_comissao else "R$ 0,00",
            "payment_values_total": mask_money(payment_values_total) if payment_values_total else "R$ 0,00",
            "registro":  mask_money(proposal.registro) if proposal.registro else "R$ 0,00",
            "custos_banco":  proposal.custos_banco if proposal.custos_banco else "",
            "outros": mask_money(proposal.outros) if proposal.outros else "R$ 0,00",
            "payment_values": proposal_data
        }
    }


    pdf = PDFGeneratorkHelper()
    pdf = pdf.generate_pdf(req)

    proposal.pdf = pdf["url"]

    ContextHistory(lead=proposal.reservation.lead, field='Obs.', change=f"Gerou uma nova simulação de proposta: {pdf['url']}", responsible=proposal.reservation.lead.responsible.first_name).save()

    ProposalSimulation(reservation=proposal.reservation, url=pdf["url"]).save()

    proposal.save()

@shared_task
def sync_empreendimento_to_netiv_task(empreendimento_id):
    """
    Task Celery para sincronizar um Empreendimento do PROXIA com o NETIV.
    Esta task é chamada pelo signal post_save do modelo Empreendimento.
    """
    from salesmanagement.models import Empreendimento
    from pages.netiv_api_client import get_netiv_api_client
    import logging

    logger = logging.getLogger(__name__)

    try:
        # Busca o empreendimento
        empreendimento = Empreendimento.objects.get(id=empreendimento_id)
        logger.info(f"[Sync NETIV] Iniciando sync do empreendimento: {empreendimento.name} (ID: {empreendimento_id})")

        # Se já tem netiv_id, não sincroniza novamente
        if empreendimento.netiv_id:
            logger.warning(f"[Sync NETIV] Empreendimento já tem netiv_id: {empreendimento.netiv_id}, pulando sync")
            return {'status': 'skipped', 'reason': 'already_synced'}

        # Mapeamento de campos
        payload = {
            'name': empreendimento.name,
            'city': empreendimento.city or None,
            'stateUf': empreendimento.state[:2] if empreendimento.state else None,
            'tipo': _map_tipo_to_netiv(empreendimento.construction_type),
            'status': 'ativo' if empreendimento.is_active else 'inativo',
            'commercialRegion': empreendimento.segment or None,
        }

        # Se registration_id for numérico, usar como ibge_code
        if empreendimento.registration_id and empreendimento.registration_id.isdigit():
            payload['ibgeCode'] = empreendimento.registration_id

        logger.info(f"[Sync NETIV] Payload para NETIV: {payload}")

        # Chama API do NETIV
        client = get_netiv_api_client()

        # Usa o método create_enterprise dedicado
        result = client.create_enterprise(payload)

        if 'error' in result:
            logger.error(f"[Sync NETIV] Erro ao criar empreendimento no NETIV: {result}")
            return {'status': 'error', 'error': result}

        # Sucesso - armazena o netiv_id
        netiv_id = result.get('id')
        if netiv_id:
            # Usar queryset.update() em vez de save() para NÃO disparar o signal post_save
            # novamente (evita loop POST → PATCH redundante imediato).
            Empreendimento.objects.filter(pk=empreendimento.pk).update(netiv_id=netiv_id)
            logger.info(f"[Sync NETIV] Sucesso! Empreendimento criado no NETIV com ID: {netiv_id}")
            return {'status': 'success', 'netiv_id': netiv_id}
        else:
            logger.error(f"[Sync NETIV] Resposta não contém ID: {result}")
            return {'status': 'error', 'error': 'no_id_in_response'}

    except Empreendimento.DoesNotExist:
        logger.error(f"[Sync NETIV] Empreendimento não encontrado: {empreendimento_id}")
        return {'status': 'error', 'error': 'empreendimento_not_found'}
    except Exception as e:
        logger.error(f"[Sync NETIV] Erro inesperado: {e}", exc_info=True)
        return {'status': 'error', 'error': str(e)}

def _map_tipo_to_netiv(construction_type):
    """
    Mapeia o campo construction_type do PROXIA para o campo tipo do NETIV.
    """
    if not construction_type:
        return 'APARTAMENTO'  # Padrão

    ct_lower = construction_type.lower()

    if 'apto' in ct_lower or 'apartamento' in ct_lower:
        return 'APARTAMENTO'
    elif 'lote' in ct_lower or 'loteamento' in ct_lower:
        return 'LOTEAMENTO'
    elif 'mcmv' in ct_lower:
        return 'MCMV'
    else:
        return 'APARTAMENTO'  # Padrão para casos não mapeados

@shared_task
def update_empreendimento_to_netiv_task(empreendimento_id):
    """
    Task Celery para propagar updates de Empreendimento PROXIA → NETIV.
    Chamada pelo signal post_save quando created=False e o registro já tem netiv_id.
    """
    from salesmanagement.models import Empreendimento
    from pages.netiv_api_client import get_netiv_api_client
    import logging

    logger = logging.getLogger(__name__)

    try:
        empreendimento = Empreendimento.objects.get(id=empreendimento_id)
        if not empreendimento.netiv_id:
            logger.warning(f"[Update NETIV] Empreendimento {empreendimento_id} sem netiv_id, pulando")
            return {'status': 'skipped', 'reason': 'no_netiv_id'}

        payload = {
            'name': empreendimento.name,
            'city': empreendimento.city or None,
            'stateUf': empreendimento.state[:2] if empreendimento.state else None,
            'tipo': _map_tipo_to_netiv(empreendimento.construction_type),
            'status': 'ativo' if empreendimento.is_active else 'inativo',
            'commercialRegion': empreendimento.segment or None,
        }
        if empreendimento.registration_id and empreendimento.registration_id.isdigit():
            payload['ibgeCode'] = empreendimento.registration_id

        logger.info(f"[Update NETIV] PATCH netiv_id={empreendimento.netiv_id} payload={payload}")

        client = get_netiv_api_client()
        result = client.update_enterprise(empreendimento.netiv_id, payload)

        if 'error' in result:
            logger.error(f"[Update NETIV] Erro: {result}")
            return {'status': 'error', 'error': result}

        logger.info(f"[Update NETIV] Sucesso netiv_id={empreendimento.netiv_id}")
        return {'status': 'success', 'netiv_id': empreendimento.netiv_id}

    except Empreendimento.DoesNotExist:
        logger.error(f"[Update NETIV] Empreendimento não encontrado: {empreendimento_id}")
        return {'status': 'error', 'error': 'empreendimento_not_found'}
    except Exception as e:
        logger.error(f"[Update NETIV] Erro inesperado: {e}", exc_info=True)
        return {'status': 'error', 'error': str(e)}
