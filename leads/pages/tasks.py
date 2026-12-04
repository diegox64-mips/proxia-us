from leads.celery import app
from celery import shared_task
import logging

logger = logging.getLogger(__name__)

import os
import copy
import uuid
import tempfile
import xlwt
import time
import simplejson as json

from datetime import datetime, timedelta, date
from django.conf import settings as django_config
from django.core.exceptions import ValidationError

from chats.models import Context, LeadSchedule, Condition
from chats.models import ContextHistory

from clients.models import Central, Company, User
from clients.models import AutomaticDistributionUser
from clients.models import AutomaticDistributionCompany

from clients.awshelper import S3Helper
from clients.awshelper import SESHelper

from pages.helper import generate_uuid
from pages.netiv_lead_import import run_netiv_lead_sync

from django.db.models import Q

from django.template import loader
from django.core.mail import EmailMultiAlternatives, send_mail, EmailMessage
from email.mime.image import MIMEImage

# Limite de linhas por aba do formato .xls (xlwt)
XLS_MAX_ROWS = 65536
# Quantos registros são lidos do banco (e têm dados auxiliares buscados) por vez
EXPORT_CHUNK_SIZE = 2000


def _chunked(iterable, size):
    """Agrupa um iterável (ex.: queryset.iterator()) em listas de até `size` itens."""
    batch = []
    for item in iterable:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _write_xls_rows(wb, sheet_title, columns, rows):
    """
    Escreve cabeçalho + linhas no workbook. Ao atingir o limite do .xls abre uma nova
    aba ("Todo 2", "Todo 3"...) em vez de falhar. Sempre gera ao menos a aba com cabeçalho.
    """
    ws = None
    row_num = 0
    sheet_index = 0

    def new_sheet():
        nonlocal ws, row_num, sheet_index
        sheet_index += 1
        ws = wb.add_sheet(sheet_title if sheet_index == 1 else f"{sheet_title} {sheet_index}")
        for col_num, (label, width) in enumerate(columns):
            ws.write(0, col_num, label)
            ws.col(col_num).width = width
        row_num = 1

    new_sheet()
    for row in rows:
        if row_num >= XLS_MAX_ROWS:
            new_sheet()
        for col_num, value in enumerate(row):
            ws.write(row_num, col_num, value)
        row_num += 1


def _save_xls_and_upload(wb):
    """
    Grava o workbook num diretório temporário, envia ao S3 e devolve a URL.
    O arquivo é removido ao final (antes ficava para sempre no diretório de trabalho do worker).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, str(uuid.uuid4()) + '.xls')
        wb.save(path)
        return S3Helper().upload(path, 'xls')


def _observations_by_lead(lead_ids):
    """
    Observações ("Obs.") de um lote de leads numa única consulta, no formato
    "; obs1; obs2" (mais recente primeiro, igual ao ordering de ContextHistory).
    """
    observations = {}
    history = ContextHistory.objects.filter(lead_id__in=lead_ids, field='Obs.').values_list('lead_id', 'change')
    for lead_id, change in history:
        observations[lead_id] = observations.get(lead_id, "") + "; " + (change or "").replace("Adicionou: ", "")
    return observations


def _report_rows(queryset):
    for batch in _chunked(queryset.iterator(chunk_size=EXPORT_CHUNK_SIZE), EXPORT_CHUNK_SIZE):
        observations = _observations_by_lead([obj.pk for obj in batch])
        for obj in batch:
            if obj.provider == 'fb_mkt':
                provider = 'Facebook ADS'
            elif obj.provider == 'email':
                provider = 'E-mail'
            elif obj.provider == 'site':
                provider = 'Site'
            else:
                provider = 'Facebook Inbox'

            yield [
                obj.central.name if obj.central else '',
                obj.company.name if obj.company else '-',
                provider,
                obj.created_date.strftime("%d/%m/%Y"),
                obj.created_date.strftime("%I:%M %p"),
                obj.campaign,
                obj.name,
                obj.phone,
                obj.email,
                obj.condition.name if obj.condition else '',
                obj.responsible.first_name if obj.responsible else '',
                obj.modified_date.strftime("%d/%m/%Y"),
                obj.modified_date.strftime("%I:%M %p"),
                observations.get(obj.pk, ""),
            ]


@shared_task
def export_reports(report):
    m = json.loads(report)
    user = User.objects.get(pk=m.get('user'))

    # Perfis sem regra de exportação (ex.: vendas, contrato, credito) geram planilha
    # vazia em vez de UnboundLocalError.
    queryset = Context.objects.none()
    if user.role == "clientes":
        queryset = Context.objects.filter(central=user.central, company=user.company)
        if m.get('company'):
            responsible = User.objects.filter(pk=m.get('company')).first()
            if responsible:
                queryset = queryset.filter(responsible=responsible)
    elif user.role == "centrais":
        queryset = Context.objects.filter(central=user.central)
        if m.get('company'):
            company = Company.objects.filter(name=m.get('company')).first()
            if company:
                queryset = queryset.filter(company=company)
    elif user.role == "operadores":
        queryset = Context.objects.filter(central=user.central, responsible=user)
    else:
        logger.warning("[export_reports] Perfil '%s' sem regra de exportação (user=%s); planilha vazia.", user.role, user.pk)

    range_from = datetime.strptime(str(m.get('range_from')), "%d/%m/%Y %H:%M")
    range_to = datetime.strptime(str(m.get('range_to')), "%d/%m/%Y %H:%M")

    if range_from and range_to:
        queryset = queryset.filter(created_date__range=(range_from, range_to))

    columns = [
        (u"Central", 8000),
        (u"Empresa", 8000),
        (u"Origem", 8000),
        (u"Data de Criacao", 6000),
        (u"Hora de Criacao", 6000),
        (u"Campanha", 8000),
        (u"Nome", 8000),
        (u"Telefone", 8000),
        (u"E-mail", 8000),
        (u"Status", 8000),
        (u"Responsabilidade", 8000),
        (u"Data da Última Atualização", 8000),
        (u"Hora da Última Atualização", 8000),
        (u"Observação", 8000)
    ]

    queryset = queryset.select_related('central', 'company', 'condition', 'responsible')

    wb = xlwt.Workbook(encoding='utf-8')
    _write_xls_rows(wb, "Todo", columns, _report_rows(queryset))

    url = _save_xls_and_upload(wb)
    SESHelper().export(user.first_name, m.get('email'), url, 'leads')


def get_schedule_type(sch):
    if sch.schedule_type == "netiv_ia":
        return "Agendamento IA"
    if sch.schedule_type == "return_call":
        return "Retorno de Ligação"
    if sch.schedule_type == "marked_signature":
        return "Assinatura Agendada"

    return "Agendamento"

def _schedule_rows(queryset):
    for obj in queryset.iterator(chunk_size=EXPORT_CHUNK_SIZE):
        try:
            central = obj.central.name
        except:
            central = obj.central

        try:
            company = obj.company.name
        except:
            company = obj.company

        try:
            lead_name = obj.lead.name
        except:
            lead_name = 'Sem nome'

        try:
            responsible = obj.lead.responsible.first_name
        except:
            responsible = 'Sem nome'

        try:
            lead_phone = obj.lead.phone
        except:
            lead_phone = 'Sem telefone'

        yield [
            central,
            company,
            lead_name,
            responsible,
            lead_phone,
            obj.publish_at.strftime("%d/%m/%Y"),
            obj.publish_at.strftime("%I:%M %p"),
            "Sim" if obj.finished else "Não",
            get_schedule_type(obj)
        ]


@shared_task
def export_schedule(schedule):
    s = json.loads(schedule)
    user = User.objects.get(pk=s.get('user'))

    # Perfis sem regra (ex.: operadores) geram planilha vazia em vez de UnboundLocalError.
    queryset = LeadSchedule.objects.none()
    if user.is_client:
        queryset = LeadSchedule.objects.active().filter(company=user.company)
        if s.get('q') and s.get('q') != ['']:
            queryset = queryset.filter(lead__responsible__pk__in=s.get('q'))
    if user.is_central:
        queryset = LeadSchedule.objects.active().filter(central=user.central)
        if s.get('q') and s.get('q') != ['']:
            queryset = queryset.filter(lead__company__pk__in=s.get('q'))
    if not (user.is_client or user.is_central):
        logger.warning("[export_schedule] Usuário %s sem perfil de cliente/central; planilha vazia.", user.pk)

    range_from = datetime.strptime(str(s.get('range_from')), "%d/%m/%Y %H:%M")
    range_to = datetime.strptime(str(s.get('range_to')), "%d/%m/%Y %H:%M")

    if range_from and range_to:
        queryset = queryset.filter(publish_at__range=(range_from, range_to))

    columns = [
        (u"Central", 8000),
        (u"Empresa", 8000),
        (u"Nome do Lead", 8000),
        (u"Responsável pelo Lead", 8000),
        (u"Telefone do Lead", 8000),
        (u"Dia do Agendamento", 6000),
        (u"Hora do Agendamento", 6000),
        (u"Agendamento Efetivo", 6000),
        (u"Tipo do Agendamento", 6000),
    ]

    queryset = queryset.select_related('central', 'company', 'lead', 'lead__responsible')

    wb = xlwt.Workbook(encoding='utf-8')
    _write_xls_rows(wb, "Todo", columns, _schedule_rows(queryset))

    url = _save_xls_and_upload(wb)
    SESHelper().export(user.first_name, s.get('email'), url, 'agendamentos')

@shared_task
def distribute_operators_leads(user):
    user = json.loads(user)
    user = user.get('user')
    
    user = User.objects.filter(pk=user).first()
    if user:
        lead_ids = Context.objects.filter(
            responsible=user, manual_distribution_protected=False,
            ta_state__isnull=True,
        ).values_list("pk", flat=True)
        for lead_id in lead_ids.iterator():
            try:
                Context.objects.filter(
                    pk=lead_id, responsible=user,
                    manual_distribution_protected=False, ta_state__isnull=True,
                ).update(responsible=None)
            except ValidationError:
                logger.warning("Lead %s protegido ao desativar corretor", lead_id)

@shared_task
def remove_user_leads(user, responsible):
    user = User.objects.get(pk=user)
    responsible = User.objects.get(pk=responsible)

    user.is_active = False
    remove_responsible = user.get_role == "clientes" 

    for c in Context.objects.filter(responsible=user):
        c.company = user.company
        c.responsible = user if not remove_responsible else None
        schedule = LeadSchedule.get_schedule_by_lead(c)
        if schedule:
            schedule.company = user.company
            schedule.save()
        
        c.save()

        ContextHistory(lead=c, field='Responsavel', change=f"Corretor alterado de equipe e o lead acompanhou.", responsible=responsible.first_name).save()
        
    user.is_active = True

@shared_task
def active_user_mail(username, token, central_type = "b2c"):
    from_mail = "o PROXIA"
    if central_type == "b2b":
        get_user = User.objects.get(username=username)
        from_mail = get_user.central.name
        
    html_message = loader.render_to_string('emails/b2c/account_activate.html', {
        "token": token,
        "from_mail": from_mail
    })

    send_mail(f"Você recebeu um convite para {from_mail}!", f"Você recebeu um convite para {from_mail}", 'noreply@proxia.local', [username], fail_silently=False, html_message=html_message)

@shared_task
def reset_user_password(username, token, central_type = "b2c"):
    from_mail = "o PROXIA"
    if central_type == "b2b":
        get_user = User.objects.get(username=username)
        from_mail = get_user.central.name

    html_message = loader.render_to_string( 'emails/b2c/account_recover_password.html', {
        "token": token,
        "from_mail": from_mail
    })
    send_mail('Solicitação de troca de senha PROXIA!', 'Solicitação de troca de senha PROXIA', 'noreply@proxia.local', [username], fail_silently=False, html_message=html_message)

@shared_task
def send_purchase_approved(username):
    html_message = loader.render_to_string( 'emails/b2c/purchase_approved.html')
    send_mail('Compra Aprovada - PROXIA', 'PROXIA', 'noreply@proxia.local', [username], fail_silently=False, html_message=html_message)

@shared_task
def send_purchase_created_account(username, token):
    html_message = loader.render_to_string( 'emails/b2c/account_created.html', {
        "token": token
    })
    send_mail('Bem Vindo ao PROXIA!', 'Bem vindo - PROXIA', 'noreply@proxia.local', [username], fail_silently=False, html_message=html_message)

@shared_task
def send_purchase_refused(username):
    html_message = loader.render_to_string( 'emails/b2c/purchase_reproved.html')
    send_mail('Compra Recusada', 'PROXIA', 'noreply@proxia.local', [username], fail_silently=False, html_message=html_message)


# ══════════════════════════════════════════════════════════
# TASKS DE SINCRONIZAÇÃO NETIV (batch diário + on-demand)
# ══════════════════════════════════════════════════════════

def _clean_phone(phone):
    """
    Normaliza telefones para comparação: NANP usa 10 dígitos e números
    internacionais preservam o código do país.
    """
    if not phone:
        return ''
    from chats.duplicate_lead import normalize_phone
    return normalize_phone(phone) or ''


def _reset_context_sequence():
    """
    Resincroniza a sequence do id de chats_context com MAX(id) atual.

    Evita o erro:
        duplicate key value violates unique constraint "chats_context_pkey"

    Esse erro ocorre quando a sequence do PostgreSQL fica atrasada em relação
    aos dados reais da tabela — típico após restore de dump, loaddata ou
    inserções manuais com id explícito. Chamar isso no início do sync
    garante que o próximo INSERT use sempre MAX(id) + 1.

    Operação 100% segura: não altera dados, apenas o contador interno da sequence.
    """
    from django.db import connection
    try:
        with connection.cursor() as cur:
            cur.execute("""
                SELECT setval(
                    pg_get_serial_sequence('chats_context', 'id'),
                    COALESCE((SELECT MAX(id) FROM chats_context), 1),
                    true
                );
            """)
    except Exception as e:
        # Nunca quebra o sync por causa disso — só loga e segue.
        logger.warning("[Netiv] Falha ao resetar sequence de chats_context: %s", e)


@shared_task
def sync_netiv_enterprises_task():
    """
    Wrapper Celery do management command. Roda às 23:50 via Beat.
    """
    from pages.management.commands.sync_netiv_enterprises import Command
    Command().handle()


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def sync_netiv_leads_daily(self):
    """
    TASK PRINCIPAL — Batch diário de leads NETIV → Django.
    Roda às 00:00 via Celery Beat.

    1. Calcula "ontem" (ex: hoje=16/04 → ontem=15/04)
    2. GET /conversations?created_from=2026-04-15&created_to=2026-04-15
    3. Usa a mesma rotina isolada por conversa da sincronização manual.
    4. Registra progresso e falhas individuais sem interromper os demais leads.

    bind=True       → permite self.retry()
    max_retries=3   → tenta no máximo 3 vezes
    default_retry_delay=300 → 5 minutos entre tentativas
    """
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    log = run_netiv_lead_sync(yesterday, yesterday, source='beat')
    if log.status == 'error':
        raise self.retry(exc=RuntimeError(log.error_message))


def _run_netiv_leads_sync(date_from: str, date_to: str, enterprise_netiv_id: int = None, *, log=None):
    """
    Helper reutilizável para sincronizar leads do NETIV → Django.
    Usado tanto pelo batch diário quanto pelo sync on-demand.

    Args:
        date_from: Data inicial no formato ISO (YYYY-MM-DD)
        date_to: Data final no formato ISO (YYYY-MM-DD)
        enterprise_netiv_id: Se fornecido, filtra apenas leads deste empreendimento

    Returns:
        tuple: (created_count, skipped_dup, skipped_no_map, error_message)
    """
    result = run_netiv_lead_sync(date_from, date_to, enterprise_netiv_id, log=log)
    return (
        result.created_count, result.skipped_duplicates,
        result.skipped_no_map, result.error_message,
    )


@shared_task
def sync_netiv_enterprises_on_demand(log_id: int):
    """
    Task on-demand para sincronizar empreendimentos do NETIV.
    Disparada pelo admin quando o usuário clica no botão.
    """
    from django.utils import timezone
    from pages.models import NetivSyncLog
    from pages.management.commands.sync_netiv_enterprises import Command

    log = None
    try:
        log = NetivSyncLog.objects.get(pk=log_id)
    except NetivSyncLog.DoesNotExist:
        logger.error("[Netiv Sync] Log ID %d não encontrado", log_id)
        return

    try:
        cmd = Command()
        cmd.handle()

        # Contar empreendimentos sincronizados
        from clients.models import NetivEnterprise
        log.created_count = NetivEnterprise.objects.count()
        log.status = 'success'
        log.finished_at = timezone.now()
        log.save()

        logger.info("[Netiv Sync] Empreendimentos sincronizados com sucesso. Total: %d", log.created_count)

    except Exception as e:
        log.status = 'error'
        log.error_message = str(e)
        log.finished_at = timezone.now()
        log.save()
        logger.error("[Netiv Sync] Erro ao sincronizar empreendimentos: %s", e)


@shared_task
def sync_netiv_leads_on_demand(log_id: int, date_from: str, date_to: str, enterprise_netiv_id: int = None):
    """
    Task on-demand para sincronizar leads do NETIV.
    Disparada pelo admin quando o usuário clica no botão e preenche o formulário.

    Args:
        log_id: ID do NetivSyncLog para atualizar com o resultado
        date_from: Data inicial (YYYY-MM-DD)
        date_to: Data final (YYYY-MM-DD)
        enterprise_netiv_id: Se fornecido, filtra apenas leads deste empreendimento
    """
    from pages.models import NetivSyncLog

    log = None
    try:
        log = NetivSyncLog.objects.get(pk=log_id)
    except NetivSyncLog.DoesNotExist:
        logger.error("[Netiv Sync] Log ID %d não encontrado", log_id)
        return

    _run_netiv_leads_sync(date_from, date_to, enterprise_netiv_id, log=log)
