
import os
import json
import requests
import re
import time
import base64
import simplejson as json
from datetime import datetime
from dateutil.relativedelta import relativedelta
from decimal import Decimal, InvalidOperation
import locale


from base64 import b64decode

from random import randrange

from urllib.parse import parse_qs, urlencode
from urllib.request import urlopen

from django.contrib import messages
from django.conf import settings as django_config
from django.core.exceptions import ValidationError

from providers.models import FacebookProvider
from providers.models import ImportLeads
from providers.models import Notifications
from providers.models import WhatsappProvider

from clients.models import Company, Central, User
from clients.models import AutomaticDistributionUser
from clients.models import TermsAndConditionsAccept
from clients.models import WorkspaceHistory

from clients.facebookads_helper import FacebookAdsAPI, FB_GRAPH_VERSION
from clients.awshelper import CloudWatchLogs
from clients.awshelper import WhatsappProviderHelper

from blog.models import Post
from blog.models import Category as PostCategory

from pages.models import FeatureFlag

from chats.models import Context, Message, LeadSchedule, Condition
from chats.models import ContextHistory, VisitBookingCredit, CampaignFilterOption
from chats.models import ScheduleOutcome
from chats.visit_booking import BookingConflict, VISIT_TYPES, save_schedule
from chats.models import InterestArea
from chats.models import ImportantDate
from chats.services import LeadAssignmentChanged, lock_lead_for_edit, mark_lead_as_viewed

from trainings.models import Module
from trainings.models import Training
from trainings.models import TrainingMaterials

from distributions.models import ProvisionalDistribution
from distributions.models import LandingPageDistribution
from distributions.models import CampaignFacebookDistribution
from distributions.models import WhatsappDistributionUser
from distributions.models import LeadTransferLog
from distributions.models import ManualRouletteDistribution
from distributions.models import ManualRoulettePriority
from distributions.models import RouletteControlEvent
from distributions.models import CentralRouletteSchedule
from distributions.models import LeadTAState
from distributions.concurrency import (
    DistributionBusy,
    distribution_transaction,
    lock_central_shared,
)
from distributions.roulette_audit import record_roulette_event, snapshot_priorities
from distributions.roulette_audit import actor_label, describe_event_for_summary
from distributions.roulette_marker import mark_last_initial_delivery
from distributions.roulette_reset import reset_empty_roulette_locked
from distributions.lead_deletion import delete_leads_with_log
from distributions.schedule import can_adjust, schedule_display
from pages.distribution_errors import handle_distribution_busy

from distributions.helper import provisional_distribution, dispatch_phone_call

from salesmanagement.models import Contract, Empreendimento, LeadDocuments
from salesmanagement.models import Block as SalesBlock
from salesmanagement.models import Unit
from salesmanagement.models import Document as SalesDocument
from salesmanagement.models import Reservation
from salesmanagement.models import DocumentationAnalysis, BidderPAC, DocumentType
from salesmanagement.models import Proposal, ProposalMinimumViability, ProposalValues, ProposalSimulation
from salesmanagement.models import Contract
from salesmanagement.models import ContractDocuments
from salesmanagement.models import (
    EmpreendimentoCommissionTable,
    EmpreendimentoCommissionRole,
    SaleCommissionRole,
    SaleCommissionInstallment,
    SaleCommissionInstallmentReceivable,
)

from salesmanagement.tasks import generate_proposal_pdf
from salesmanagement.commission_templates import COMMISSION_TEMPLATES

from datetime import datetime, timedelta, date

from django.db.models import Count, Sum, Prefetch, OuterRef, Subquery
from django.core.cache import cache
from django.contrib.auth.models import Group
from django.contrib.auth.decorators import login_required
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.cache import never_cache
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from django.views.decorators.http import condition, require_GET, require_http_methods

from django.http import Http404
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.http import HttpResponseForbidden
from django.http import JsonResponse
from django.http import HttpResponseRedirect

from django.db import transaction
from django.db.models import Q
from collections import Counter
from django.shortcuts import redirect, render
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string

from django.utils import timezone
from django.utils.timezone import now

# from pages.helper import history_context
from pages.helper import generate_uuid, upload_archive, upload_archive_path, upload_file_to_bucket_path, upload_file_to_bucket_path_v2
from pages.helper import format_targeting_values
from pages.helper import get_client_ip
from pages.helper import format_phone
from pages.helper import date_now
from pages.helper import mask_money
from pages.helper import download_file, create_zip
from pages.sales_export import MAX_XLS_SALES, build_sales_xls_response
from pages.schedule_presenter import schedule_ticket
from pages.schedule_metrics import (
    MAX_REPORT_COMPANIES,
    build_schedule_report,
    parse_report_company_id,
    parse_schedule_filters,
    schedule_rows,
)
from salesmanagement.sales_metrics import sales_rows_by_company
from chats.acquisition import ACQUISITION_CHANNEL_CHOICES
from calendar import monthrange

from pages.tasks import export_schedule, export_reports, distribute_operators_leads, active_user_mail, remove_user_leads
from pages.tasks import send_purchase_approved
from pages.tasks import send_purchase_created_account
from pages.tasks import send_purchase_refused

from providers.tasks import process_website_lead
from providers.tasks import import_leads_from_csv
from providers.tasks import base_import_from_csv
from providers.tasks import process_fb_ads_leads
from providers.tasks import process_whatsapp_atom_message
from providers.helper import webhook_dispatch

from pages.decorators import group_required
from salesmanagement.models import Reservation
from salesmanagement.models import SaleManagerAssignment

from rest_framework.authtoken.models import Token
import logging

logger = logging.getLogger(__name__)

def login(request):
	return render(request, 'pages/authentication/login.html')

def auth_recover(request):
	return render(request, 'pages/authentication/recover.html')

@csrf_exempt
def auth_reset(request):
	if request.POST:
		password = request.POST.get('password')
		user = User.objects.filter(recover_token=request.POST.get('token')).first()
		if user:
			user.password = password
			user.recover_token = None
			user.save()
		return redirect('/login/')
	return render(request, 'pages/authentication/reset.html')

@csrf_exempt
def auth_success(request):
	if request.POST:
		password = request.POST.get('password')
		user = User.objects.filter(activate_token=request.POST.get('token')).first()
		if user:
			user.activate_token = None
			user.password = password
			user.is_active = True
			user.save()
		return redirect('/leads/')
	return render(request, 'pages/authentication/success.html')


def build_filtered_leads(request, user):
	user_role = user.role
	responsible = request.GET.get('responsible', None)

	if user_role == "centrais":
		if request.GET.get('page') or responsible:
			leads = Context.objects.select_related("responsible", "condition").filter(central=user.central)
			if responsible:
				leads = leads.filter(central=user.central, company=responsible)
		else:
			leads = Context.objects.select_related("responsible", "condition").filter(central=user.central, company__isnull=True)
	elif user_role == "clientes":
		if request.GET.get('page') or responsible:
			leads = Context.objects.select_related("responsible", "condition").filter(company=user.company)
			if responsible:
				leads = leads.filter(company=user.company, responsible=responsible)
		else:
			leads = Context.objects.select_related("responsible", "condition").filter(company=user.company, responsible__isnull=True)
	else:
		leads = Context.objects.select_related("responsible", "condition").filter(responsible=user)

	filters = {}
	params = {
		'name__icontains': request.GET.get('name'),
		'phone__icontains': format_phone(request.GET.get('phone')) if request.GET.get('phone') else None,
		'email__icontains': request.GET.get('email', '').strip(),
		'condition__pk': request.GET.get('condition'),
		'status': request.GET.get('status'),
		'interest_area__pk': request.GET.get('interest'),
		'type_income__icontains': request.GET.get('type_income'),
		'enterprise__icontains': request.GET.get('enterprise'),
		'age': request.GET.get('age'),
		'city__icontains': request.GET.get('city'),
		'neighborhood__icontains': request.GET.get('neighborhood'),
		'doc_pend': request.GET.get('doc_pend'),
		'tipologia': request.GET.get('tipologia'),
		'lazer': request.GET.get('lazer'),
		'irf': request.GET.get('irf'),
		'target': request.GET.get('target'),
		'provider__icontains': request.GET.get('provider'),
		'campaign': request.GET.get('campaign')
	}
	filters.update({k: v for k, v in params.items() if v})

	total_income = request.GET.get("total_income")
	if total_income:
		total_income_ranges = {
			"1800,00": (0, replace_mask_money(total_income)),
			"1801,00": (replace_mask_money(total_income), 2600.00),
			"2601,00": (replace_mask_money(total_income), 3999.00),
			"4000,00": (replace_mask_money(total_income), 7000.01)
		}
		if total_income == "7000,00":
			leads = leads.filter(total_income__gt=7000.00)
		else:
			leads = leads.filter(total_income__range=total_income_ranges.get(total_income))

	date_of_sale_initial = request.GET.get("date_of_sale_initial")
	date_of_sale_final = request.GET.get("date_of_sale_final")
	if date_of_sale_initial and date_of_sale_final:
		date_start = datetime.strptime(date_of_sale_initial, "%d/%m/%Y")
		date_end = datetime.strptime(date_of_sale_final, "%d/%m/%Y")
		leads = leads.filter(date_of_sale__range=(date_start, date_end))

	if date := request.GET.get("date"):
		date_parsed = datetime.strptime(date, "%d/%m/%Y").date()
		leads = leads.filter(created_date__gte=date_parsed, created_date__lt=date_parsed + timedelta(days=1))

	if modified_date := request.GET.get("modified_date"):
		modified_parsed = datetime.strptime(modified_date, "%d/%m/%Y").date()
		leads = leads.filter(modified_date__gte=modified_parsed, modified_date__lt=modified_parsed + timedelta(days=1))

	date_from = request.GET.get("date_from")
	date_to = request.GET.get("date_to")
	if date_from and date_to:
		date_from_parsed = datetime.strptime(date_from, "%d/%m/%Y")
		date_to_parsed = datetime.strptime(date_to, "%d/%m/%Y")
		leads = leads.filter(Q(created_date__range=(date_from_parsed, date_to_parsed)) | Q(modified_date__range=(date_from_parsed, date_to_parsed)))

	leads = leads.filter(**filters)

	if last_update := request.GET.get("last_update"):
		update_mapping = {
			0: 0, 900: 1, 3600: 900, 14400: 3600, 28800: 14400,
			43200: 28800, 57600: 43200, 57601: 57600
		}
		last_update = int(last_update)
		first_update = update_mapping.get(last_update, 0)
		if last_update == 57601:
			last_update = float('inf')
		leads = [l for l in leads if first_update <= l.leads_seconds <= last_update]

	return leads


@login_required(login_url='/login/')
def home(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	leads = build_filtered_leads(request, user)

	page = request.GET.get('page') if request.GET.get('page') else 1
	p = Paginator(leads, 20)

	try:
		page = p.page(page)
	except EmptyPage:
		page = p.page(p.num_pages)
	
	gestor_totalunanswered = 0

	list_operators_company = []
	if user_role in ["centrais", "clientes"]:
		if user_role == "centrais":
			leads_count = Context.objects.filter(central=user.central, company__isnull=True).count()
			companies = Central.getCompaniesFromCentral(user.central)
			# Uma query agregada para todas as empresas (antes: 2 COUNT por empresa).
			counts = {
				row["company_id"]: row
				for row in Context.objects.filter(company__in=companies).order_by().values("company_id").annotate(
					total=Count("pk", filter=~Q(provider="whatsapp-bot")),
					unanswered=Count("pk", filter=Q(status=1) | Q(status=2)),
				)
			}
			for company in companies:
				row = counts.get(company.pk, {})
				list_operators_company.append({
					"pk": company.pk, 
					"name": company.name,
					"leads": row.get("total", 0), 
					"unanswered": row.get("unanswered", 0)
				})

		elif user_role == "clientes":
			leads_count = Context.objects.filter(central=user.central, company=user.company, responsible__isnull=True).count()
			operators = list(User.getUsers_by_companie(user))
			# Uma query agregada para todos os operadores (antes: 2 COUNT por operador).
			counts = {
				row["responsible_id"]: row
				for row in Context.objects.filter(responsible__in=operators).order_by().values("responsible_id").annotate(
					total=Count("pk"),
					unanswered=Count("pk", filter=Q(status=1) | Q(status=2)),
				)
			}
			for operator in operators:
				row = counts.get(operator.pk, {})
				list_operators_company.append({
					"pk": operator.pk, 
					"name": operator.first_name,
					"leads": row.get("total", 0), 
					"unanswered": row.get("unanswered", 0)
				})

	if user_role == "centrais":
		campaigns = CampaignFacebookDistribution.objects.only('name').filter(central=user.central)
		gestor_totalunanswered = Context.objects.filter(central=user.central, company__isnull=True).filter(Q(status=1) | Q(status=2)).exclude(provider="whatsapp-bot").count()

	elif user_role == "clientes":
		campaigns = CampaignFacebookDistribution.getCampaign_by_company(user.company.pk)
		gestor_totalunanswered = Context.objects.filter(company=user.company, responsible__isnull=True).filter(Q(status=1) | Q(status=2)).exclude(provider="whatsapp-bot").count()

	else:
		leads_count = 0
		campaigns = CampaignFacebookDistribution.getCampaign_by_company(user.company.pk)
	
	statuses = Condition.get_all_status()
	KANBAN_PAGE_SIZE = 30

	KANBAN_GROUPS = [
		("Entrada", "entrada", [
			"1ª LIGAÇÃO SEM SUCESSO",
			"2ª LIGAÇÃO SEM SUCESSO",
			"3ª LIGAÇÃO SEM SUCESSO",
			"4ª LIGAÇÃO SEM SUCESSO",
			"5ª LIGAÇÃO SEM SUCESSO",
			"NÃO ATENDEU",
			"PERFIL CURIOSO",
			"PERFIL DESQUALIFICADO",
			"TELEFONE/E-MAIL INCORRETOS",
		]),
		("Relacionamento", "relacionamento", [
			"RETORNAR EM OUTRO HORÁRIO",
			"AGUARDANDO RESPOSTA",
			"ENVIAR PROJETO/ORÇAMENTO",
			"AGENDADO PARA NEGOCIAR POR TELEFONE",
			"VISITA AGENDADA",
			"REAGENDAR",
			"COLHENDO DOCUMENTAÇÃO",
			"EM ANÁLISE DE CREDITO/PASTA COMPLETA",
			"CRÉDITO APROVADO/PASTA COMPLETA",
			"AVALIANDO PROPOSTA",
		]),
		("Oportunidades", "oportunidades", [
			"MARCADO PARA ASSINAR",
			"COMPROU",
			"DESISTÊNCIA",
			"PERDEU INTERESSE",
			"NÃO TEM CONDIÇÕES FINANCEIRAS",
			"COMPROU NO CONCORRENTE",
			"CRÉDITO REPROVADO",
		]),
	]

	# Totais de todas as colunas numa query agregada. Antes, len() em cada
	# coluna trazia do banco todos os leads dela só para contar.
	if isinstance(leads, list):
		column_totals = Counter(l.condition_id for l in leads)
	else:
		column_totals = dict(leads.order_by().values_list("condition_id").annotate(n=Count("pk")))

	# Os cards do kanban não são renderizados aqui: a visão padrão é a tabela,
	# e o JS busca os cards de cada coluna em /leads/kanban/column/ só quando
	# o kanban é aberto (por grupo). Aqui só vão os totais do cabeçalho.
	def _build_column(status):
		return {
			"status": status,
			"total": column_totals.get(status.pk, 0),
		}

	status_by_name = {s.name.strip().upper(): s for s in statuses}

	kanban_groups = []
	for label, slug, name_list in KANBAN_GROUPS:
		group_columns = []
		for nome in name_list:
			status = status_by_name.get(nome)
			if status:
				group_columns.append(_build_column(status))
		kanban_groups.append({
			"label": label,
			"slug": slug,
			"columns": group_columns,
		})

	return render(request, 'pages/home.html', {
		"menu": 1,
		"user": user,
		"user_role": user_role,
		"leads": page,
		"gestor": leads_count,
		"gestor_totalunanswered": gestor_totalunanswered,
		"operators": list_operators_company,
		"statuses": statuses,
		"campaigns": campaigns,
		"interest_area": InterestArea.get_interestAreas(),
		"kanban_groups": kanban_groups,
		"kanban_page_size": KANBAN_PAGE_SIZE,
	})


@login_required(login_url='/login/')
def kanban_column(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	leads = build_filtered_leads(request, user)
	condition_pk = request.GET.get('kanban_condition')
	offset = int(request.GET.get('offset', 0))

	if condition_pk == 'none':
		if isinstance(leads, list):
			col_leads = [l for l in leads if l.condition_id is None]
		else:
			col_leads = leads.filter(condition__isnull=True)
	else:
		condition_pk = int(condition_pk)
		if isinstance(leads, list):
			col_leads = [l for l in leads if l.condition_id == condition_pk]
		else:
			col_leads = leads.filter(condition__pk=condition_pk)

	# Busca 1 lead a mais só para saber se há próxima página — antes,
	# len(col_leads) trazia a coluna inteira do banco.
	page_leads = list(col_leads[offset:offset + 31])
	has_more = len(page_leads) > 30
	page_leads = page_leads[:30]
	html = render_to_string('pages/partials/_kanban_card.html', {
		'leads': page_leads,
		'user_role': user_role,
	})
	return JsonResponse({
		'html': html,
		'has_more': has_more,
		'loaded': len(page_leads),
	})


@login_required(login_url='/login/')
@group_required(["centrais", "clientes", "vendas", "operadores"])
def leads_bot(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	# ── Passo 1: Buscar configuração do Admin (banco) ──
	# Tenta ler do banco primeiro. Se o banco estiver vazio,
	# get() cria um registro com valores default (tudo vazio).
	# O try/except protege contra erro se a tabela ainda não
	# existir (ex: migration não rodou ainda).
	try:
		from pages.models import NetivConfig
		config = NetivConfig.get()
	except Exception:
		config = None

	# ── Passo 2: Resolver URLs com prioridade Admin → env var → vazio ──
	# O operador "or" encadeia as fontes de dados.
	# Exemplo: config.netiv_api_url = "" (vazio no admin)
	#          os.environ["NETIV_FRONTEND_URL"] = "https://render.com"
	#          Resultado: usa "https://render.com"
	api_url = (config.netiv_api_url if config else "") or os.environ.get("NETIV_API_URL", "")
	frontend_url = (config.netiv_frontend_url if config else "") or os.environ.get("NETIV_FRONTEND_URL", "")
	fallback_url = (
		config.netiv_fallback_url if config else ""
	) or os.environ.get("NETIV_FALLBACK_URL", "") or frontend_url
	sso_timeout = (config.sso_timeout_seconds if config else None) or 7
	sso_secret = (config.sso_shared_secret if config else "") or os.environ.get("SSO_SHARED_SECRET", "")

	# ── Passo 3: Tentar SSO ──
	# Passa api_url, secret e timeout resolvidos acima para a função de SSO.
	from pages.netiv_sso import get_netiv_sso_token
	session_token = get_netiv_sso_token(
		user,
		api_url=api_url,
		secret=sso_secret,
		timeout=sso_timeout,
	)

	# ── Passo 4: Decidir qual tela mostrar (SSO ou fallback) ──

	if session_token:
		# CAMINHO B: SSO OK → iframe externo com SSO
		iframe_url = f"{frontend_url}/inbox" if frontend_url else ""
		return render(request, 'pages/leads-bot.html', {
			"menu": 1,
			"user": user,
			"user_role": user_role,
			"netiv_iframe_url": iframe_url,
			"netiv_session_token": session_token,
			"netiv_frontend_origin": frontend_url,
		})

	# CAMINHO C (FALLBACK): SSO falhou → usar a URL alternativa (sem SSO)
	# Isso acontece quando o backend não responde a tempo.
	# O frontend usará bypass mock user como última instância.
	return render(request, 'pages/leads-bot.html', {
		"menu": 1,
		"user": user,
		"user_role": user_role,
		"netiv_iframe_url": fallback_url,    # URL alternativa do frontend
		"netiv_session_token": "",           # Sem token SSO
		"netiv_frontend_origin": "",         # Não precisa de origem
	})


def _update_chat_context(request, context, user, user_role, responsible):
	history_context(context, request.POST, user)
	context.name = request.POST.get('name', context.name)
	context.phone = format_phone(request.POST.get('phone', context.phone))
	context.email = request.POST.get('email', context.email)
	context.neighborhood = request.POST.get('neighborhood', context.neighborhood)
	context.city = request.POST.get('city', context.city)
	context.age = request.POST.get('age', context.age)
	context.type_income = request.POST.get('type_income', context.type_income)
	if request.POST.get('total_income'):
		context.total_income = replace_mask_money(request.POST['total_income'])
	context.enterprise = request.POST.get('enterprise', context.enterprise)
	context.doc_pend = request.POST.get('doc_pend', context.doc_pend)
	context.tipologia = request.POST.get('tipologia', context.tipologia)
	context.lazer = request.POST.get('lazer', context.lazer)
	context.irf = request.POST.get('irf', context.irf)
	context.target = request.POST.get('target', context.target)
	if not context.first_response:
		context.first_response = timezone.now()

	if user_role == "centrais":
		company = Company.objects.get(pk=responsible) if responsible else None
		if company:
			context.company = company
			context.status = "1"
		user_id = request.POST.get("userResponsible")
		if user_id:
			context.responsible = User.objects.get(pk=user_id)
		context.save()
		return

	operator = User.objects.get(pk=responsible) if responsible else None
	category_id = request.POST.get('category', context.condition_id or '')
	interesting_id = request.POST.get('interesting', context.interest_area_id or '')
	category = Condition.objects.get(pk=category_id) if category_id else None
	context.interest_area = InterestArea.objects.get(pk=interesting_id) if interesting_id else None
	if operator != context.responsible:
		context.status = "1"
		context.responsible = operator
	if category:
		context.status = '3'
		context.condition = category
		evolve_status = Condition.get_evolve_status()
		if category.flow == 'top':
			context.top_condition = category
		elif category.flow == 'mid':
			context.mid_condition = category
			if not context.top_condition:
				context.top_condition = evolve_status["top"]
		elif category.flow == 'end':
			context.end_condition = category
			if not context.top_condition:
				context.top_condition = evolve_status["top"]
			if not context.mid_condition:
				context.mid_condition = evolve_status["mid"]
	context.save()
	date = request.POST.get('date', '')
	if date:
		try:
			save_schedule(
				lead_id=context.pk, actor=user, source='crm',
				operation_id=request.POST.get('booking_operation_id'),
				expected_revision=int(request.POST.get('booking_revision', 0)),
				values={
					'schedule_type': 'common',
					'publish_at': datetime.strptime(date, "%d/%m/%Y %H:%M"),
				},
			)
		except BookingConflict as exc:
			messages.error(request, str(exc))
			return
		except ValidationError as exc:
			messages.error(request, str(exc))
			return
	messages.success(request, 'success_update_lead')


@login_required(login_url='/login/')
def chat(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	query = Q(pk=id)

	if user_role == "centrais":
		query &= Q(central=user.central)
	elif user_role in {"clientes", "recepcionistas"}:
		query &= Q(central=user.central, company=user.company)
	else:
		query &= Q(responsible=user)

	context = Context.objects.select_related("responsible", "condition").filter(query).first()
	if context is None:
		# Lead fora do escopo do usuário — tipicamente transferido para outro
		# corretor enquanto o link (lista, notificação, histórico) ainda estava
		# aberto. Antes isso virava 500 (Context.DoesNotExist).
		if Context.objects.filter(pk=id).exists():
			messages.warning(request, 'lead_not_assigned')
			return redirect('/schedules/' if user_role == 'recepcionistas' else '/leads/')
		raise Http404()

	if user_role == "recepcionistas" and request.GET.get('delete'):
		return HttpResponseForbidden()

	delete = request.GET.get('delete', None)
	if delete:
		cw = CloudWatchLogs()
		cw.create_log(json.dumps({
			"central": str(context.central.pk),
			"company": str(context.company.pk),
			"lead": {
				"id": str(context.id),
				"name": str(context.name),
				"phone": str(context.phone),
				"email": str(context.email)
			},
			"requester": {
				"id": str(user.id),
				"name": str(user.first_name)
			},
		}), "exclude_leads", "leads")

		delete_leads_with_log(
			Context.objects.filter(pk=context.pk), user, 'chat',
		)
		return HttpResponseRedirect('/leads/')
	
	if not request.POST and context.status == '1' and user_role != 'recepcionistas':
		try:
			context = mark_lead_as_viewed(
				context.pk, user,
				expected_assignment=(context.company_id, context.responsible_id, context.assignment_revision),
			)
		except LeadAssignmentChanged:
			messages.warning(request, 'lead_not_assigned')
			return redirect('/leads/')
		except DistributionBusy:
			return HttpResponse('A operação não foi concluída. Aguarde e tente novamente.', status=503)
	
	if request.POST:
		try:
			with lock_lead_for_edit(context.pk, user, request.POST.get('assignment_revision')) as (context, state):
				default_responsible = context.company_id if user_role == 'centrais' else context.responsible_id
				responsible = request.POST.get('responsible', default_responsible or '')
				if state:
					if user_role == 'centrais':
						target_company = request.POST.get('responsible')
						target_user = request.POST.get('userResponsible')
						if (target_company and str(target_company) != str(context.company_id)) or (
							target_user and str(target_user) != str(context.responsible_id)
						):
							raise LeadAssignmentChanged
					elif str(responsible) != str(context.responsible_id or ''):
						raise LeadAssignmentChanged
				if context.status == '1':
					context = mark_lead_as_viewed(context.pk, user)
				_update_chat_context(request, context, user, user_role, responsible)
		except LeadAssignmentChanged:
			return HttpResponse('O lead mudou. Recarregue a página antes de editar ou transferir.', status=409)
		except DistributionBusy:
			return HttpResponse('A operação não foi concluída. Aguarde e tente novamente.', status=503)

	if user_role == "centrais":
		responsible = Central.getCompaniesFromCentral(user.central)
	else:
		responsible = User.objects.filter(company=user.company, groups__name='operadores', is_active=True)
	
	reservations = []
	bidders_documents = []
	empreendimentos = None
	credit_analysis = None
	proposal = None
	proposal_values = None
	contract = None
	contract_docs = None
	number_of_reservation = 0
	contracts_models = []
	reservation = None  # Initialize reservation variable
		

	if any(x in user.central.get_modules for x in ['salesmanagement']):
		empreendimentos = Empreendimento.objects.filter(central=user.central)
		reservations = Reservation.objects.filter(lead=context).order_by('-created_date')

		# Lookup da análise: tenta M2M, depois FK legacy, depois lead direto.
		if reservations:
			# For backward compatibility, keep the first reservation as the primary one
			reservation = reservations.first()
			number_of_reservation = Reservation.objects.filter(unit=reservation.unit).count()

			for res in reservations:
				analysis = DocumentationAnalysis.objects.filter(reservations=res).first()
				if analysis:
					credit_analysis = analysis
					break

			if not credit_analysis:
				credit_analysis = DocumentationAnalysis.objects.filter(reservation=reservation).first()

		# Fallback: análise ancorada no lead (ex.: sem reservas ou vínculo só pelo lead).
		if not credit_analysis:
			credit_analysis = DocumentationAnalysis.objects.filter(lead=context).first()

		if credit_analysis:
			for b in BidderPAC.objects.filter(documentation=credit_analysis):
				bidders_documents.append({
					"bidder": b,
					"documents": LeadDocuments.objects.filter(bidder=b)
				})

		if reservation:
			proposal = Proposal.objects.filter(reservation=reservation).last()
			if proposal:
				contracts_models = SalesDocument.objects.filter(empreendimento=reservation.unit.empreendimento, doc_type="contract")
				proposal_values = ProposalValues.objects.filter(proposal=proposal).order_by('payment_type', 'payment_date')
				contract = Contract.objects.filter(proposal=proposal).first()
				if contract:
					contract_docs = ContractDocuments.objects.filter(contract=contract)

	return render(request, 'pages/chats/chat.html', {
		"id": id,
		"menu": 1,
		"user": user,
		'user_role': user_role,
		"context": context,
		"responsible": responsible,
		"chats": Message.get_message_by_lead(context),
		"schedule": LeadSchedule.get_schedule_by_lead(context),
		"booking_revision": VisitBookingCredit.objects.filter(lead_id=context.pk).values_list('revision', flat=True).first() or 0,
		"booking_operation_id": generate_uuid(),
		"status": Condition.get_status_by_flow(),
		"history": ContextHistory.get_historyes_by_chat_id(context.pk),
		"interesting_area": InterestArea.get_interestAreas(),
		"crm": {
			"documentations": {
				"doc_types": DocumentType.get_documentsType()
			},
			"empreendimentos": empreendimentos,
			"reservation": reservation,  # Keep for backward compatibility
			"reservations": reservations,  # New field for multiple reservations
			"number_of_reservation": number_of_reservation - 1,
			"analysis": {
				"credit": credit_analysis,
				"bidders": bidders_documents,
				"users": User.objects.filter(central=user.central, groups__name='credito')
			},
			"proposal": proposal,
			"proposal_values": proposal_values,
			"contract": {
				"base": contract,
				"models": contracts_models
			},
			"contract_docs": contract_docs
		}
	})

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def chat_send_message(request):
	user = User.getUser_by_id(request.user.pk)
	if request.POST:
		lead = Context.objects.get(central=user.central, pk=request.POST.get('lead'))
		message = Message(context=lead, content=request.POST.get('message'), internal=True)
		message.save()

		whatsapp = WhatsappProvider.objects.filter(central=user.central, company=user.company).first()

		atom = WhatsappProviderHelper()
		atom.send_message(whatsapp.number, lead.source, request.POST.get('message'))
		
		return JsonResponse({ "message": request.POST.get('message'), "created_date": message.created_date}, safe=False)
	return JsonResponse(False, safe=True)

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def chat_send_file_message(request):
	user = User.getUser_by_id(request.user.pk)
	if request.FILES and 'file' in request.FILES:
		uploaded_file = request.FILES['file']

		allowed_types = ['image/jpeg', 'image/png', 'application/pdf']
		if uploaded_file.content_type not in allowed_types:
			return JsonResponse({'error': 'Invalid file type'}, status=400)

		if uploaded_file.size > 8 * 1024 * 1024:
			return JsonResponse({'error': 'File size exceeds 8MB'}, status=400)

		whatsapp = WhatsappProvider.objects.filter(central=user.central, company=user.company).first()

		encoded_file = base64.b64encode(uploaded_file.read()).decode('utf-8')

		content = {
			"mimetype": uploaded_file.content_type,
			"data": encoded_file,
			"filename": uploaded_file.name
		}

		url = upload_archive(uploaded_file)
		lead = Context.objects.get(central=user.central, pk=request.POST.get('lead'))
		message = Message(context=lead, content=url, internal=True, media=url, message_type="media")
		message.save()

		atom = WhatsappProviderHelper()
		atom.send_media_message(whatsapp.number, lead.source, content)
		
		return JsonResponse({ "message": request.POST.get('message'), "created_date": message.created_date}, safe=False, status=200)
	return JsonResponse(status=400)


############## BLOG VIEWS ##############
@login_required(login_url='/login/')
def blog(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if request.POST:
		terms, created = TermsAndConditionsAccept.objects.get_or_create(user=user, ip=get_client_ip(request), browser=request.META["HTTP_USER_AGENT"])

	page = request.GET.get('page') if request.GET.get('page') else 1
	category = request.GET.get('category', '')

	posts = Post.get_blog_list()
	if category:
		posts = posts.filter(category__id=category)
	
	posts = Paginator(posts, 18)
	
	try:
		posts = posts.page(page)
	except PageNotAnInteger:
		posts = posts.page(1)
	except EmptyPage:
		posts = posts.page(p.num_pages)
	
	categories = PostCategory.get_blog_categories()

	user_terms_accept = TermsAndConditionsAccept.checkUser_accept(user)
	
	return render(request, 'pages/blog/blog.html', {
		"user": user,
		'user_role': user_role,
		"menu": 6,
		"posts": posts,
		"categories": categories,
		"category": category,
		"user_terms_accept": True if user_terms_accept != None else False
	})

@login_required(login_url='/login/')
def blog_details(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	
	post = Post.get_blog_post(id)
	
	return render(request, 'pages/blog/blog_details.html', {
		"user": user,
		'user_role': user_role,
		"menu": 6,
		"post": post,
	})

@login_required(login_url='/login/')
def dashboard(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	percentage = 0

	range_from = datetime.strptime(str(date.today().strftime("%d/%m/%Y")) + " 00:01", "%d/%m/%Y %H:%M")
	range_to = datetime.strptime(str(date.today().strftime("%d/%m/%Y")) + " 23:59", "%d/%m/%Y %H:%M")

	today = timezone.localdate()
	first_date_month = today.replace(day=1)
	last_date_month = today.replace(day=monthrange(today.year, today.month)[1])
	inital_date_week = range_from - timedelta(days=range_from.weekday())
	last_date_week =  inital_date_week + timedelta(days=6)
	
	if user_role == "clientes":
		queryset = Context.objects.filter(company=user.company).values("pk")
		schedules_today = LeadSchedule.objects.active().filter(company=user.company, schedule_type="common", publish_at__range=(range_from, range_to)).count()
		schedules_week = LeadSchedule.objects.active().filter(company=user.company, schedule_type="common", publish_at__range=(inital_date_week, last_date_week))
		schedules_month = LeadSchedule.objects.active().filter(company=user.company, schedule_type="common", publish_at__range=(first_date_month, last_date_month))
	elif user_role == "centrais":
		queryset = Context.objects.filter(central=user.central).values("pk")
		schedules_today = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common", publish_at__range=(range_from, range_to)).count()
		schedules_week = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common", publish_at__range=(inital_date_week, last_date_week))
		schedules_month = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common", publish_at__range=(first_date_month, last_date_month))
	else:
		queryset = Context.objects.filter(responsible=user).values("pk")
		schedules_today = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common", publish_at__range=(range_from, range_to)).count()
		schedules_week = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common", publish_at__range=(inital_date_week, last_date_week))
		schedules_month = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common", publish_at__range=(first_date_month, last_date_month))

	total_top = queryset.filter(top_condition__flow='top').count()
	total_mid = queryset.filter(mid_condition__flow='mid').count()
	total_end = queryset.filter(end_condition__flow='end').count()
	total_sales = queryset.filter(condition__name='Comprou').count()
	empty_status = queryset.filter(condition__isnull=True).count()


	unanswered = queryset.filter(status=1).count()
	pending = queryset.filter(status=2).count()
	answered = queryset.filter(status=3).count()

	try:
		percentage = (float(total_mid) / float(total_top)) * 100
	except ZeroDivisionError:
		percentage = 0

	flow = request.GET.get("flow", None)
	if flow:
		try:
			if flow == "top":
				percentage = (float(total_mid) / float(total_top)) * 100
			elif flow == "mid":
				percentage = (float(total_end) / float(total_top)) * 100
			else:
				percentage = (float(total_sales) / float(total_top)) * 100
		except ZeroDivisionError:
			percentage = 0
	
	salesmanagement = {
		"waiting_documents": queryset.filter(condition__name='Colhendo documentação').count(),
		"in_progress": queryset.filter(condition__name='Em análise de credito/pasta completa').count(),
		"approved_week": queryset.filter(condition__name='Crédito aprovado/pasta completa').filter(Q(created_date__range=(inital_date_week, last_date_week)) | Q(modified_date__range=(inital_date_week, last_date_week))).count(),
		"approved_month": queryset.filter(condition__name='Crédito aprovado/pasta completa').filter(Q(created_date__range=(first_date_month, last_date_month)) | Q(modified_date__range=(first_date_month, last_date_month))).count(),
		"seles_month": queryset.filter(condition__name='Comprou').filter(Q(date_of_sale__range=(first_date_month, last_date_month))).count()
	}
		
	return render(request, 'pages/dashboard.html', {
		"menu": 0,
		"user": user,
		'user_role': user_role,
		"boxes": {
			"top": total_top,
			"mid": total_mid,
			"end": total_end,
			"sales": total_sales
		},
		"total": {
			"empty_status": empty_status
		},
		"percentage": round(percentage, 2),
		"total_answered": [{
			"unanswered": unanswered,
			"pending": pending,
			"answered": answered
		}],
		"schedules": {
			"today": schedules_today,
			"month": schedules_month.count(),
			"week":  schedules_week.count(),
			"effective": {
				"month": schedules_month.filter(finished=True).count(),
				"week":  schedules_week.filter(finished=True).count(),
			}
		},
		"salesmanagement": salesmanagement
	})

@login_required(login_url='/login/')
def entrance(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if user_role == "operadores":
		if not user.company.can_use_facebook:
			return redirect ('/settings/import/')

	pages = []
	current_pages = []
	error = False
	access_token = None
	code = request.GET.get('code','')

	if request.GET.get("delete") == "all" and user_role == "clientes":
		if user_role == "clientes":
			providers = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible__isnull=True)
		if user_role == "operadores":
			providers = FacebookProvider.objects.filter(responsible=user)
		for p in providers:
			p.delete()
			cache.delete(f"providers.facebook.company.{user.company.pk}.first")
		return redirect("/settings/entrance")

	if request.GET.get('remove') == 'facebook' and request.GET.get("page_id"):
		if user.central:
			provider = FacebookProvider.objects.filter(central=user.central, page_id=request.GET.get("page_id")).first()
		else:
			provider = FacebookProvider.objects.filter(central=user.central, company=user.company, page_id=request.GET.get("page_id")).first()
		
		if provider:
			requests.delete(f"https://graph.facebook.com/{FB_GRAPH_VERSION}/{provider.page_id}/subscribed_apps?access_token={provider.page_token}&subscribed_fields=leadgen")
			provider.delete()

		return redirect('/settings/entrance')

	if code:
		_fb_base = f"https://graph.facebook.com/{FB_GRAPH_VERSION}/oauth/access_token"
		short_r = requests.get(_fb_base, params={
			"client_id": os.environ['FB_CLIENTID'],
			"redirect_uri": f"{os.environ['BASE_URL']}/settings/entrance",
			"client_secret": os.environ['FB_CLIENTSECRET'],
			"code": code,
		}, timeout=10)
		short_r.raise_for_status()
		long_r = requests.get(_fb_base, params={
			"grant_type": "fb_exchange_token",
			"client_id": os.environ['FB_CLIENTID'],
			"client_secret": os.environ['FB_CLIENTSECRET'],
			"fb_exchange_token": short_r.json().get("access_token"),
		}, timeout=10)
		long_r.raise_for_status()
		data = long_r.json()

		fb = FacebookProvider(central=user.central, token=data.get('access_token'))			
		if user_role == "clientes":
			fb.company = user.company
		if user_role == "operadores":
			fb.company = user.company
			fb.responsible = user
		fb.save()

		return redirect('/settings/entrance')

	if user_role == "centrais":
		facebooks = FacebookProvider.objects.filter(central=user.central, company__isnull=True, responsible__isnull=True)
	elif user_role == "clientes":
		facebooks = FacebookProvider.objects.filter(company=user.company, responsible__isnull=True)
	else:
		facebooks = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible=user)
	
	list_of_id = []
	for f in facebooks:
		list_of_id.append(f.page_id)

	try:
		if facebooks:
			facebook_page = facebooks.first()
			api = FacebookAdsAPI(facebook_page.token)
			for p in api.get_facebook_pages_list():
				if p["id"] not in list_of_id:
					pages.append(p)
	except:
		error = True

	return render(request, 'pages/entrance.html', {
		"menu": 3, 
		"sub_menu": 0,
		"user": user,
		'user_role': user_role,
		"client_id": os.environ['FB_CLIENTID'],
		"pages": pages,
		"error": error,
		"current_pages": facebooks,
		"is_logged": len(facebooks) > 0,
		"base_url": os.environ['BASE_URL']
	})

@login_required(login_url='/painel/login/')
def facebook_subscribe_page(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if request.POST:
		page = request.POST.get("page", None)
		token = request.POST.get("token", None)

		if page and token:
			page = page.split("@")
			page_id = page[0]
			page_token = page[1]
			page_name = page[2]

			fb_exist = FacebookProvider.objects.filter(page_id=page_id).exists()
			if fb_exist:
				messages.warning(request, 'page_already_exist')
				return HttpResponseRedirect('/settings/entrance')

			if user_role == "centrais":
				facebooks = FacebookProvider.objects.filter(central=user.central, company__isnull=True, responsible__isnull=True, page_id__isnull=True)
			elif user_role == "clientes":
				facebooks = FacebookProvider.objects.filter(company=user.company, responsible__isnull=True, page_id__isnull=True)
			else:
				facebooks = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible=user, page_id__isnull=True)
			
			if facebooks.count() == 1:
				fb = facebooks.first()
				fb.token = token
				fb.page_token = page_token
				fb.page_id = page_id
				fb.page_name = page_name
				fb.save()
			else:
				if user_role == "centrais":
					fb = FacebookProvider(central=user.central, token=token, page_token=page_token, page_id=page_id, page_name=page_name)
				elif user_role == "clientes":
					fb = FacebookProvider(central=user.central, company=user.company, token=token, page_token=page_token, page_id=page_id, page_name=page_name)
				else:
					fb = FacebookProvider(central=user.central,  company=user.company, responsible=user, token=token, page_token=page_token, page_id=page_id, page_name=page_name)
				
				fb.save()
			subsapp = requests.post(f"https://graph.facebook.com/{FB_GRAPH_VERSION}/{page_id}/subscribed_apps?access_token={page_token}&subscribed_fields=leadgen")
	return HttpResponseRedirect('/settings/entrance')

@login_required(login_url='/painel/login/')
def import_leads(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	operators = User.objects.filter(
		central=user.central,
		company=user.company,
		groups__name='operadores',
		is_active=True,
	).order_by('first_name')
	enterprises = Empreendimento.objects.filter(
		central=user.central,
		is_deleted=False,
	).order_by('name')

	if request.GET.get('company') and user_role == "centrais":
		operators = User.objects.filter(central=user.central, company__pk=request.GET.get('company'), groups__name='operadores', is_active=True)
		ope = [{
			"pk": o.pk,
			"name": o.first_name
		} for o in operators]
		return HttpResponse(json.dumps(ope), content_type='application/json')

	companies = None

	if user_role == "clientes":
		operators = User.getUsers_by_companie(user)
	if user_role == "centrais":
		companies = Company.objects.filter(central=user.central)

	def render_import_form(form_errors=None):
		return render(request, 'pages/import.html', {
			'user': user,
			'user_role': user_role,
			'menu': 3,
			'sub_menu': 5,
			'users': {
				'companies': companies,
				'operators': operators,
			},
			'enterprises': enterprises,
			'lead_form_data': request.POST,
			'form_errors': form_errors or [],
		})

	if user_role == "recepcionistas" and request.FILES:
		return HttpResponseForbidden()

	if request.method == 'POST' and user_role == 'recepcionistas' and not request.POST.get("name"):
		messages.error(request, "Informe os dados do lead e selecione um corretor.")
		return render_import_form(["Informe os dados do lead e selecione um corretor."])

	if request.POST and request.FILES:
		myfile = request.FILES['myfile']
		file_type = request.POST.get('type')
		provider = request.POST.get("provider", "off")
		url = upload_archive(myfile)
		import_file = ImportLeads(central=user.central, name=user.central.name, csv=url, file_type=file_type, provider=provider)
		
		if user_role == "clientes":
			import_file.company = user.company
		
		if user_role == "operadores":
			import_file.company = user.company
			import_file.responsible = user

		import_file.save()
		if file_type == "fbcsv":
			import_leads_from_csv.delay()
		else:
			base_import_from_csv.delay()
		messages.success(request, 'success')

		return HttpResponseRedirect('/settings/import/')
	
	if request.POST and request.POST.get("name"):
		name = request.POST.get("name", None)
		phone = request.POST.get("phone", None)
		email = request.POST.get("email", None)
		campaign = request.POST.get("campaign", None)
		responsible = request.POST.get("responsible", None)
		provider = request.POST.get("provider", "off")
		enterprise_id = request.POST.get("enterprise", "").strip()
		schedule_date_raw = request.POST.get("schedule_date", "").strip()
		visit_outcome_raw = request.POST.get("visit_outcome", "pending").strip() or "pending"
		assigned_operator = None
		selected_enterprise = None
		publish_at = None
		schedule_outcome = 'pending'

		if user_role == "recepcionistas":
			responsible_raw = (responsible or "").strip()
			if responsible_raw:
				assigned_operator = (
					operators.filter(pk=responsible_raw).first()
					if responsible_raw.isdecimal()
					else None
				)
			errors = []
			if not name or not name.strip():
				errors.append("Informe o nome do lead.")
			if not campaign or not campaign.strip():
				errors.append("Informe a origem do lead.")
			if responsible_raw and not assigned_operator:
				errors.append("Selecione um corretor ativo da sua empresa.")

			if enterprise_id:
				selected_enterprise = (
					enterprises.filter(pk=enterprise_id).first()
					if enterprise_id.isdecimal()
					else None
				)
				if not selected_enterprise:
					errors.append("Selecione um empreendimento válido.")

			if schedule_date_raw:
				try:
					publish_at = datetime.strptime(schedule_date_raw, "%d/%m/%Y %H:%M")
				except ValueError:
					errors.append("Informe a data e hora do agendamento no formato dd/mm/aaaa hh:mm.")
				else:
					if visit_outcome_raw not in {'pending', 'sim', 'nao'}:
						errors.append("Status da visita inválido.")
					elif publish_at > now():
						if visit_outcome_raw in {'sim', 'nao'}:
							errors.append("Só é possível confirmar se a visita ocorreu quando a data/hora já tiver chegado.")
						schedule_outcome = 'pending'
					else:
						outcome_map = {
							'pending': 'pending',
							'sim': 'completed',
							'nao': 'no_show',
						}
						schedule_outcome = outcome_map[visit_outcome_raw]

			if errors:
				for error in errors:
					messages.error(request, error)
				return render_import_form(errors)

		lead_company = None
		if user_role in ("clientes", "operadores", "recepcionistas"):
			lead_company = user.company
		elif user_role == "centrais":
			lead_company = Company.objects.get(pk=responsible) if responsible else None

		if lead_company:
			from chats.duplicate_lead import find_active_duplicate_lead, register_duplicate_entry_log
			existing_dup = find_active_duplicate_lead(
				lead_company, phone, email,
			)
			if existing_dup:
				register_duplicate_entry_log(existing_dup, "Cadastro manual (CRM)")
				if user_role == "recepcionistas" and publish_at is not None:
					revision = VisitBookingCredit.objects.filter(
						lead_id=existing_dup.pk,
					).values_list('revision', flat=True).first() or 0
					save_schedule(
						lead_id=existing_dup.pk,
						actor=user,
						source='crm',
						operation_id=generate_uuid(),
						expected_revision=revision,
						values={
							'publish_at': publish_at,
							'schedule_type': 'common',
							'outcome': schedule_outcome,
						},
					)
					messages.success(request, 'Agendamento registrado no lead existente!')
					return HttpResponseRedirect('/schedules/')
				messages.success(request, 'success')
				return HttpResponseRedirect('/settings/import/')

		context = Context(central=user.central, status="1", provider=provider, strategic_origin="manual", source=generate_uuid(), name=name, phone=phone, email=email, campaign=campaign, enterprise=selected_enterprise.name if selected_enterprise else None)
		
		if user_role == "clientes":
			responsible = User.objects.get(pk=responsible) if responsible else None  
			context.company = lead_company
			context.responsible = responsible
			
		if user_role == "operadores":
			context.company = lead_company
			context.responsible = user

		if user_role == "recepcionistas":
			context.company = lead_company
			context.responsible = assigned_operator
		
		if user_role == "centrais":
			userResponsible = request.POST.get("userResponsible", None)
			context.company = lead_company
			context.responsible = User.objects.get(pk=userResponsible) if userResponsible else None
			
		context.save()

		content = f"Nome: {name}\nE-mail: {email}\nTelefone: {phone}\nOrigem: {campaign}"
		Message(context=context, content=content).save()
		webhook_dispatch(context)

		if user_role == "recepcionistas" and publish_at is not None:
			save_schedule(
				lead_id=context.pk,
				actor=user,
				source='crm',
				operation_id=generate_uuid(),
				expected_revision=0,
				values={
					'publish_at': publish_at,
					'schedule_type': 'common',
					'outcome': schedule_outcome,
				},
			)

		if context.responsible and context.responsible.phone and context.phone:
			dispatch_phone_call(context.responsible.phone, context.phone)

		messages.success(request, 'success')
		if user_role == "recepcionistas" and publish_at is not None:
			return HttpResponseRedirect('/schedules/')
		return HttpResponseRedirect('/settings/import/')

	return render_import_form()

	

@login_required(login_url='/login')
@group_required(["centrais", "clientes"])
def whatsapp_integration(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	wapp = WhatsappProviderHelper()
	
	if request.GET.get('delete'):
		whatsapp = WhatsappProvider.objects.get(company=user.company)
		wapp.remove_session(whatsapp.number)
		whatsapp.delete()
		
		return HttpResponseRedirect('/settings/integrations/whatsapp/')
	
	if request.POST:
		wapp.start_session(request.POST.get('number'))

		whatsapp = WhatsappProvider(central=user.central, company=user.company, number=request.POST.get('number'))
		whatsapp.status = "ACTIVATING"
		whatsapp.save()
		return HttpResponseRedirect('/settings/integrations/whatsapp/')
	
	qrCode = None
	if user_role == "clientes":
		whatsapp = WhatsappProvider.objects.filter(central=user.central, company=user.company).first()
		if whatsapp and whatsapp.number:
			waa_status = wapp.get_session_status(whatsapp.number)
			if waa_status == "session_not_connected":				
				qrCode = wapp.get_qrcode_image(whatsapp.number)
				if len(qrCode) > 100:
					whatsapp.status = "DISCONNECTED"
					whatsapp.save()

			elif waa_status == "session_not_found":
				whatsapp.delete()
			elif waa_status == "session_connected":
				whatsapp.status = "ACTIVE"
				whatsapp.save()
			


	return render(request, 'pages/integrations/whatsapp.html', {
		'user':user,
		"user_role": user_role,
		"menu": 3, 
		"sub_menu": 2,
		"waa": whatsapp,
		"qrCode": qrCode
	})
	




@login_required(login_url='/login')
def report(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	query_filter = None
	range_from = request.GET.get('from', '')
	range_to = request.GET.get('to', '')

	if user_role == "centrais":
		query = Context.objects.filter(central=user.central).values('pk')
		campaigns = CampaignFacebookDistribution.objects.filter(central=user.central)
		schedules = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common")
		workspace_history = WorkspaceHistory.objects.filter(central=user.central).values('created_date')

		query_filter = request.GET.getlist('q', None)
		if query_filter:
			query_filter = Company.objects.filter(central=user.central, pk__in=query_filter)
			campaigns = CampaignFacebookDistribution.objects.filter(central=user.central, company__in=query_filter)
			workspace_history = WorkspaceHistory.objects.filter(central=user.central, company__in=query_filter).values('created_date')
			schedules = LeadSchedule.objects.active().filter(central=user.central, company__in=query_filter, schedule_type="common")
			query = query.filter(company__in=query_filter)

	elif user_role == "clientes":
		query = Context.objects.filter(central=user.central, company=user.company).values('pk')
		campaigns = CampaignFacebookDistribution.objects.filter(central=user.central, company=user.company)
		schedules = LeadSchedule.objects.active().filter(central=user.central, company=user.company, schedule_type="common")
		workspace_history = WorkspaceHistory.objects.filter(central=user.central, company=user.company).values('created_date')
		
		query_filter = request.GET.getlist('q', None)
		if query_filter:
			query_filter = User.objects.filter(pk__in=query_filter, central=user.central, company=user.company)
			schedules = LeadSchedule.objects.active().filter(central=user.central, company=user.company, lead__responsible__in=query_filter, schedule_type="common")
			workspace_history = WorkspaceHistory.objects.filter(central=user.central, company=user.company, user__in=query_filter).values('created_date')
			query = query.filter(responsible__in=query_filter)
	else:
		schedules = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common")
		campaigns = CampaignFacebookDistribution.objects.filter(central=user.central, company=user.company)
		workspace_history = WorkspaceHistory.objects.filter(user=user).values('created_date')
		query = Context.objects.filter(responsible=user).values('pk')

	total_leads_per_date = query.count()
	if range_from and range_to:
		range_from = datetime.strptime(range_from + " 00:01", "%d/%m/%Y %H:%M")
		range_to = datetime.strptime(range_to + " 23:59", "%d/%m/%Y %H:%M")
		total_leads_per_date = query.filter(created_date__range=(range_from, range_to)).count()
		schedules = schedules.filter(publish_at__range=(range_from, range_to))
		workspace_history = workspace_history.filter(created_date__range=(range_from, range_to))

		if request.GET.get('filterType') == "dataAndModification":
			query = query.filter(Q(created_date__range=(range_from, range_to)) | Q(modified_date__range=(range_from, range_to)))
		elif request.GET.get('filterType') == "enterDate":
			query = query.filter(created_date__range=(range_from, range_to))
		else:
			query = query.filter(modified_date__range=(range_from, range_to))

	workspace_history = workspace_history.annotate(homeoffice=Count('workspace', filter=Q(workspace="homeoffice")), plantao_manha=Count('workspace', filter=Q(workspace="plantao_manha")), plantao_tarde=Count('workspace', filter=Q(workspace="plantao_tarde"))).order_by('created_date')
	print(workspace_history)
	total_providers = []
	total_answered = []
	total_status_top = [] 
	total_status_mid = [] 
	total_status_end = [] 
	total_operador = []

	answered_list = ['1', '2', '3']
	providers_list = ['email', 'site', 'fb_mkt', 'portais', 'off', 'carteira-corretor', 'instagram', 'ia-luna', 'roleta-banca', 'whatsapp-bot']

	# Reports per providers
	for p in providers_list:
		q = query.filter(provider=p).count()				
		total_providers.append({"provider": p, "count": q})
	
	# Reports per answered or unanswered and pending
	for a in answered_list:
		q = query.filter(status=a).count()
		total_answered.append({"result": q})

	# Reports per status
	for s in Condition.objects.filter(flow="top"):
		q = query.filter(condition=s).count()
		total_status_top.append({"name": s.name, "total":q})
	
	for s in Condition.objects.filter(flow="mid"):
		q = query.filter(condition=s).count()
		total_status_mid.append({"name": s.name, "total":q})
	
	for s in Condition.objects.filter(flow="end").exclude(name="Comprou"):
		q = query.filter(condition=s).count()
		total_status_end.append({"name": s.name, "total":q})

	total_status_end
	if not range_to and not range_from:
		date_from = datetime.strptime("01/01/1990" + " 00:01", "%d/%m/%Y %H:%M")
		date_to = str(date_now() + timedelta(days=1))
	else:
		date_from = range_from
		date_to = range_to
	q = query.filter(condition__name='Comprou', date_of_sale__range=(date_from, date_to)).count()
	total_status_end.append({ "name": "Comprou", "total": q})

	total_top = query.filter(top_condition__flow='top').count()
	total_mid = query.filter(mid_condition__flow='mid').count()
	total_end = query.filter(end_condition__flow='end').count()
	total_sales = query.filter(condition__name='Comprou').count()

	try:
		top_conversion = (float(total_mid) / float(total_top)) * 100
	except ZeroDivisionError:
		top_conversion = 0
	try:
		mid_conversion = (float(total_end) / float(total_top)) * 100
	except ZeroDivisionError:
		mid_conversion = 0
	try:
		end_conversion = (float(total_sales) / float(total_top)) * 100
	except ZeroDivisionError:
		end_conversion = 0
	

	# Reports per operators
	if user_role == "centrais":
		for u in Central.getCompaniesFromCentral(user.central):
			total_opened = query.filter(central=user.central, company=u).count()
			total_operador.append({"name":u.name, "total_opened": total_opened})

	# Reports per companies
	if user_role == "clientes":
		for u in User.objects.filter(company=user.company, groups__name='operadores', is_active=True):
			total_opened = query.filter(responsible=u).count()
			total_operador.append({"name": u.first_name, "total_opened": total_opened})
	
	campaings_report = []
	campaings_sales = []
	campaigns_schedules = []
	for c in campaigns:
		leads_c_total = query.filter(campaign=c.name).count()
		if leads_c_total > 0:
			campaings_report.append({"name": c.name, "total": leads_c_total})

		leads_c_sales = query.filter(campaign=c.name, condition__name='Comprou').count()
		if leads_c_sales > 0:
			campaings_sales.append({"name": c.name, "total": leads_c_sales})

		leads_c_schedules = schedules.filter(lead__campaign=c.name).count()
		if leads_c_schedules > 0:
			campaigns_schedules.append({"name": c.name, "total": leads_c_schedules})

	return render(request, 'pages/report.html', {
		"user": user,
		'user_role': user_role,
		"menu": 5,
		"total_leads": query.count(),
		"range_from": range_from,
		"range_to": range_to,
		"total_providers": total_providers,
		"total_status_top": total_status_top,
		"total_status_mid": total_status_mid,
		"total_status_end": total_status_end,
		"total_operador": total_operador,
		"filter": Central.getCompaniesFromCentral(user.central) if user_role == "centrais" else User.getUsers_by_companie(user),
		"company": query_filter,
		"total_answered": total_answered,
		"total_leads_per_date": total_leads_per_date,
		"campaings_report": {
			"geral": campaings_report,
			"sales": campaings_sales,
			"schedules": campaigns_schedules
		},
		"conversions": {
			"top": round(top_conversion, 2),
			"mid": round(mid_conversion, 2),
			"end": round(end_conversion, 2)
		},
		"schedules": {
			"total": schedules.count(),
			"effective":  schedules.filter(finished=True).count(),
		},
		"workspace_history": workspace_history
	})

def _schedule_report_user(request):
	groups = set(request.user.groups.values_list('name', flat=True))
	if 'centrais' not in groups or 'recepcionistas' in groups:
		return None
	return User.objects.select_related('central').filter(pk=request.user.pk).first()


def _schedule_company(user, company_id):
	company = Company.objects.filter(
		pk=company_id, central_id=user.central_id, active=True,
	).first()
	if company is None:
		raise Http404('Company não encontrada.')
	return company


def _schedule_origin_params(request, filters):
	params = request.GET.copy()
	for key in tuple(params):
		if key not in {'company', 'channel', 'tv'}:
			del params[key]
	params['from'] = filters['from']
	params['to'] = filters['to']
	return params


def _schedule_channel_label(filters):
	option = filters['campaign_option']
	return option.label if option else dict(ACQUISITION_CHANNEL_CHOICES).get(filters['channel'], '')


@login_required(login_url='/auth/login/')
@require_GET
@never_cache
def schedule_report(request):
	user = _schedule_report_user(request)
	if user is None:
		return HttpResponseForbidden()

	output_format = request.GET.get('format', 'html')
	if output_format not in {'html', 'json', 'results'}:
		return HttpResponseBadRequest('Formato de relatório inválido.')

	try:
		filters = parse_schedule_filters(request.GET, central_id=user.central_id)
	except ValueError as exc:
		return HttpResponseBadRequest(str(exc))

	companies = list(Company.objects.filter(
		central_id=user.central_id,
		active=True,
	).order_by('name', 'pk'))
	requested_ids = set(filters['company_ids'])
	available_ids = {company.pk for company in companies}
	if not requested_ids.issubset(available_ids):
		raise Http404('Company não encontrada.')

	selected_companies = [
		company for company in companies if company.pk in requested_ids
	]
	cards = build_schedule_report(
		user.central_id, selected_companies, filters,
	)
	campaign_option = filters['campaign_option']
	report = {
		'period': {
			'from': filters['from'],
			'to': filters['to'],
			'date_field': 'publish_at',
		},
		'sales_period': {
			'from': filters['sales_from'],
			'to': filters['sales_to'],
		},
		'sales_scope': 'selected_months_except_distrato',
		'acquisition_channel': (
			None if campaign_option else filters['channel'] or None
		),
		'campaign_option': (
			{'id': campaign_option.pk, 'label': campaign_option.label}
			if campaign_option else None
		),
		'selected_company_ids': [
			company.pk for company in selected_companies
		],
		'max_companies': MAX_REPORT_COMPANIES,
		'generated_at': timezone.now(),
		'cards': cards,
	}
	if output_format == 'json':
		return JsonResponse(report)

	origin = _schedule_origin_params(request, filters)
	for card in cards:
		card['metric_urls'] = {}
		for key in ('total', 'effective', 'returns'):
			params = origin.copy()
			params['metric'] = key
			card['metric_urls'][key] = reverse(
				'schedule_report_detail', args=[card['company_id']], query=params,
			)
		if user.central.type == 'b2b':
			params = origin.copy()
			params['schedule_company'] = str(card['company_id'])
			card['sales_url'] = reverse('sales_list', query=params)

	context = {
		'user': user,
		'user_role': 'centrais',
		'menu': 5,
		'companies': companies,
		'report': report,
		'range_from': date.fromisoformat(filters['from']),
		'range_to': date.fromisoformat(filters['to']),
		'selected_company_ids': report['selected_company_ids'],
		'acquisition_channels': ACQUISITION_CHANNEL_CHOICES,
		'campaign_options': CampaignFilterOption.objects.filter(
			central_id=user.central_id, active=True,
		),
		'selected_channel': filters['channel'],
		'selected_channel_label': _schedule_channel_label(filters),
		'sales_from': date.fromisoformat(filters['sales_from']),
		'sales_to': date.fromisoformat(filters['sales_to']),
		'tv_mode': request.GET.get('tv') == '1',
		'schedule_report_tv': request.GET.get('tv') == '1',
		'refresh_seconds': (
			user.central.schedule_report_refresh_seconds
			if user.central.schedule_report_refresh_enabled else 0
		),
	}
	if output_format == 'results':
		return render(request, 'pages/_schedule_report_results.html', context)

	origin['format'] = 'results'
	context['refresh_url'] = reverse('schedule_report', query=origin)
	return render(request, 'pages/schedule_report.html', context)


@login_required(login_url='/auth/login/')
@require_GET
@never_cache
def schedule_report_detail(request, company_id):
	user = _schedule_report_user(request)
	if user is None:
		return HttpResponseForbidden()
	company = _schedule_company(user, company_id)
	try:
		filters = parse_schedule_filters(request.GET, central_id=user.central_id)
	except ValueError as exc:
		return HttpResponseBadRequest(str(exc))

	rows = schedule_rows(user.central_id, [company.pk], filters)
	effective = rows.filter(outcome=ScheduleOutcome.COMPLETED)
	sections = (
		('total', 'Agendamentos', rows),
		('effective', 'Agendamentos efetivos', effective),
		('returns', 'Retornos', rows.filter(archived_at__isnull=False)),
	)
	metric = request.GET.get('metric', 'total')
	if metric not in {key for key, _, _ in sections}:
		return HttpResponseBadRequest('Indicador inválido.')
	origin = _schedule_origin_params(request, filters)
	if not origin.getlist('company'):
		origin.setlist('company', [str(company.pk)])

	panels = []
	for key, label, queryset in sections:
		queryset = queryset.select_related('lead__responsible').order_by('-publish_at', '-pk')
		paginator = Paginator(queryset, 25)
		page = paginator.get_page(request.GET.get('page', 1) if key == metric else 1)
		params = origin.copy()
		params['metric'] = key
		panels.append({
			'key': key, 'label': label, 'page': page, 'total': paginator.count,
			'url': reverse('schedule_report_detail', args=[company.pk], query=params),
		})

	charts = []
	for queryset in (rows, effective):
		grouped = queryset.order_by().values(
			'lead__responsible_id', 'lead__responsible__first_name',
			'lead__responsible__last_name', 'lead__responsible__central_id',
		).annotate(total=Count('pk')).order_by('-total', 'lead__responsible_id')
		items = []
		unassigned = 0
		for item in grouped:
			if item['lead__responsible__central_id'] != user.central_id:
				unassigned += item['total']
				continue
			name = ' '.join(filter(None, (
				item['lead__responsible__first_name'], item['lead__responsible__last_name'],
			))).strip() or 'Responsável sem nome'
			items.append({
				'label': name, 'total': item['total'],
				'key': item['lead__responsible_id'],
			})
		if unassigned:
			items.append({'label': 'Sem responsável', 'total': unassigned, 'key': 0})
		charts.append(items)

	return render(request, 'pages/schedule_report_detail.html', {
		'user': user, 'user_role': 'centrais', 'menu': 5,
		'company': company, 'panels': panels, 'metric': metric,
		'range_from': date.fromisoformat(filters['from']),
		'range_to': date.fromisoformat(filters['to']),
		'charts': charts,
		'channel_label': _schedule_channel_label(filters),
		'back_url': reverse('schedule_report', query=origin),
	})


@login_required(login_url='/login/')
def settings(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	if user_role == "operadores":
		return HttpResponse(status=404)

	autodist = AutomaticDistributionUser.objects.filter(central=user.central, company=user.company)
	if not autodist:
		AutomaticDistributionUser(central=user.central, company=user.company).save()
	
	teams = {
		"company": user.company,
		# prefetch: o template lê u.groups.all.0 de cada usuário (antes, 1 query por usuário)
		"users": User.objects.filter(company=user.company).exclude(pk=user.pk).order_by("first_name", "groups").prefetch_related("groups")
	}

	if request.GET.get('duty'):
		company = Company.objects.get(pk=user.company.pk)
		company.on_duty = request.GET.get('duty')
		company.save()
		user = User.getUser_by_id(request.user.pk)

	return render(request, 'pages/settings__equipe.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 2,
		"teams": teams
	})

def _ta_company(request, company_id):
    user = User.objects.select_related('central', 'company').get(
        pk=request.user.pk,
    )
    companies = Company.objects.filter(central_id=user.central_id)
    if user.role == 'clientes':
        companies = companies.filter(pk=user.company_id)
    elif user.role != 'centrais':
        return None, HttpResponseForbidden()
    try:
        company = companies.filter(pk=company_id).first()
    except (ValueError, TypeError):
        company = None
    if not company:
        raise Http404()
    return company, None


def _ta_response(company):
    schedule = CentralRouletteSchedule.objects.filter(
        central_id=company.central_id,
    ).first()
    response = JsonResponse({
        'company_id': company.pk,
        'enabled': company.redistribution is not None,
        'minutes': company.redistribution,
        'activated_at': company.redistribution_activated_at,
        'version': company.redistribution_version,
        'can_adjust': can_adjust(schedule, now()),
    })
    response['Cache-Control'] = 'no-store'
    return response


def _ta_busy_response():
    response = JsonResponse({
        'error': 'A operação não foi concluída. Aguarde e tente novamente.',
        'code': 'distribution_busy',
        'retryable': True,
        'retry_after': 1,
    }, status=503)
    response['Retry-After'] = '1'
    response['Cache-Control'] = 'no-store'
    return response


@login_required(login_url='/login/')
@require_http_methods(['GET'])
def ta_settings_status(request):
    company, error = _ta_company(request, request.GET.get('company'))
    return error or _ta_response(company)


@login_required(login_url='/login/')
@require_http_methods(['POST'])
def ta_settings_update(request):
    from distributions.configuration import (
        TAConfigurationConflict,
        TAWindowClosed,
        update_ta_configuration,
    )

    company, error = _ta_company(request, request.POST.get('company'))
    if error:
        return error
    try:
        enabled = request.POST.get('enabled')
        if enabled not in ('true', 'false'):
            raise ValueError
        version = int(request.POST.get('expected_version', ''))
        if version < 0:
            raise ValueError
        minutes = int(request.POST.get('minutes', '')) if enabled == 'true' else None
        company = update_ta_configuration(
            company.pk, version, minutes, request.user,
        )
    except ValueError:
        return JsonResponse({'error': 'Informe minutos inteiros a partir de 5.'}, status=400)
    except TAConfigurationConflict:
        return JsonResponse({'error': 'A configuração mudou. Recarregue o estado.'}, status=409)
    except TAWindowClosed:
        return JsonResponse({
            'error': 'Não é permitido ajustar o TA fora do horário programado.',
        }, status=403)
    except DistributionBusy:
        return _ta_busy_response()
    return _ta_response(company)


@login_required(login_url='/login/')
@handle_distribution_busy
def distribution_operators(request):
    user = User.objects.select_related('central', 'company').get(
        pk=request.user.pk,
    )
    user_role = user.role
    if not user.is_active or user_role not in ('centrais', 'clientes'):
        return HttpResponseForbidden()
    mode = request.POST.get('mode') or request.GET.get('mode') or 'sequencial'

    if user_role == 'centrais':
        users = Company.objects.filter(central=user.central, active=True).order_by('name')
        operation = Central.objects.get(pk=user.central.pk)
        roulette_companies = users.filter(manual_roulette_enabled=True).select_related('central')
        roulette_enabled = roulette_companies.exists()
        selected_company_id = request.POST.get('company') or request.GET.get('company')
        selected_company = users.filter(pk=selected_company_id).first() if selected_company_id else None
        operators = User.objects.filter(
            company=selected_company, groups__name='operadores', is_active=True
        ).order_by('first_name') if selected_company else User.objects.none()
        roulette = ManualRouletteDistribution.objects.filter(company=selected_company).first() if selected_company else None
        roulette_configs = {}
    else:
        users = User.objects.filter(
            company=user.company, groups__name='operadores', is_active=True
        ).order_by('first_name')
        operation = Company.objects.get(central=user.central, pk=user.company.pk)
        roulette_enabled = operation.manual_roulette_enabled
        roulette_companies = []
        selected_company = operation
        roulette = ManualRouletteDistribution.objects.filter(company=operation).first()
        operators = users
        roulette_configs = {}

    priority_rows = list(
        roulette.priorities.filter(is_current=True)
        .select_related('operator').order_by('position')
    ) if roulette else []
    mark_last_initial_delivery(roulette, priority_rows)
    schedule = (
        CentralRouletteSchedule.objects.filter(
            central_id=selected_company.central_id,
        ).first()
        if selected_company else None
    )
    roulette_schedule = schedule_display(schedule, now())
    history_rows = []
    if roulette is not None and selected_company is not None:
        history_day_start = now().replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        history_day_end = history_day_start + timedelta(days=1)
        history_rows = [
            {
                'actor': actor_label(event),
                'details': describe_event_for_summary(event),
                'created_at': event.created_at,
            }
            for event in roulette.control_events.filter(
                visible_in_roulette_summary=True,
                created_at__gte=history_day_start,
                created_at__lt=history_day_end,
            ).order_by('-created_at', '-pk')
        ]

    distribution_is_active = (
        bool(roulette and roulette.is_active)
        if mode == 'roleta'
        else bool(operation.on_duty)
    )

    if request.method == 'POST':
        if request.POST.get('action') == 'save_ta':
            redirect_url = '/settings/distributions/operators/?mode={}'.format(mode)
            if selected_company:
                redirect_url += '&company={}'.format(selected_company.pk)
            try:
                version = int(request.POST.get('ta_version', ''))
                raw_minutes = request.POST.get('ta_minutes', '').strip()
                minutes = int(raw_minutes) if raw_minutes else None
                if minutes is not None and minutes < 5:
                    raise ValueError
            except ValueError:
                messages.error(request, 'Informe minutos inteiros a partir de 5.')
                return redirect(redirect_url)
            if not selected_company:
                messages.error(request, 'Selecione uma equipe.')
                return redirect(redirect_url)
            from distributions.configuration import (
                TAConfigurationConflict,
                TAWindowClosed,
                update_ta_configuration,
            )
            try:
                update_ta_configuration(
                    selected_company.pk, version, minutes, request.user,
                )
            except TAConfigurationConflict:
                messages.error(request, 'A configuração mudou. Recarregue a página.')
            except TAWindowClosed:
                messages.error(
                    request,
                    'Não é permitido ajustar o TA fora do horário programado.',
                )
            else:
                messages.success(request, 'Tempo de atendimento atualizado.')
            return redirect(redirect_url)
        if mode == 'roleta' and roulette_enabled:
            action = request.POST.get('action')
            redirect_url = '/settings/distributions/operators/?mode=roleta'
            if selected_company:
                redirect_url += '&company={}'.format(selected_company.pk)
                if not selected_company.manual_roulette_enabled:
                    messages.error(request, 'A roleta não está habilitada para esta equipe.')
                    return redirect(redirect_url)

            if action == 'start_roulette':
                if not selected_company:
                    messages.error(request, 'Selecione uma company para iniciar a roleta.')
                elif not roulette:
                    messages.error(
                        request,
                        'Salve as prioridades antes de iniciar a roleta.'
                    )
                elif roulette.is_active:
                    messages.info(request, 'A roleta já está ativa.')
                else:
                    with distribution_transaction(
                        'roulette_start',
                        company_id=selected_company.pk,
                        central_id=selected_company.central_id,
                    ):
                        lock_central_shared(selected_company.central_id)
                        Company.objects.select_for_update(
                            of=('self',),
                        ).get(pk=selected_company.pk)
                        roulette = ManualRouletteDistribution.objects.select_for_update(
                            of=('self',),
                        ).get(pk=roulette.pk)
                        if request.POST.get('roulette_version') != str(roulette.version):
                            messages.error(request, 'A roleta mudou. Recarregue a página.')
                            return redirect(redirect_url)
                        schedule = CentralRouletteSchedule.objects.filter(
                            central_id=selected_company.central_id,
                        ).first()
                        if not can_adjust(schedule, now()):
                            messages.error(
                                request,
                                'Não é permitido ajustar a roleta fora do horário programado.',
                            )
                            return redirect(redirect_url)
                        if roulette.is_active:
                            messages.info(request, 'A roleta já está ativa.')
                            return redirect(redirect_url)
                        if not roulette.priorities.filter(
                            is_current=True,
                            operator__isnull=False,
                            operator__is_active=True,
                            operator__company=selected_company,
                            operator__groups__name='operadores',
                        ).exists():
                            messages.error(
                                request,
                                'Cadastre pelo menos um corretor nas prioridades antes de iniciar a roleta.',
                            )
                            return redirect(redirect_url)
                        roulette.is_active = True
                        roulette.activated_at = now()
                        roulette.active_day = roulette.activated_at.date()
                        roulette.takeover_at = roulette.activated_at
                        roulette.control_generation += 1
                        roulette.version += 1
                        roulette.save(update_fields=[
                            'is_active', 'activated_at', 'active_day',
                            'takeover_at', 'control_generation', 'version',
                        ])
                        record_roulette_event(
                            roulette, request.user, RouletteControlEvent.Action.START,
                            {'is_active': False}, {'is_active': True},
                        )
                    messages.success(request, 'Roleta iniciada com sucesso.')
                return redirect(redirect_url)

            if action == 'stop_roulette':
                if not selected_company:
                    messages.error(request, 'Selecione uma company para parar a roleta.')
                elif not roulette:
                    messages.error(request, 'A roleta ainda não possui configuração salva.')
                else:
                    with distribution_transaction(
                        'roulette_stop',
                        company_id=selected_company.pk,
                        central_id=selected_company.central_id,
                    ):
                        lock_central_shared(selected_company.central_id)
                        Company.objects.select_for_update(
                            of=('self',),
                        ).get(pk=selected_company.pk)
                        roulette = ManualRouletteDistribution.objects.select_for_update(
                            of=('self',),
                        ).get(pk=roulette.pk)
                        if request.POST.get('roulette_version') != str(roulette.version):
                            messages.error(request, 'A roleta mudou. Recarregue a página.')
                            return redirect(redirect_url)
                        if not roulette.is_active:
                            messages.info(request, 'A roleta já está parada.')
                            return redirect(redirect_url)
                        roulette.is_active = False
                        roulette.active_day = None
                        roulette.version += 1
                        roulette.save(update_fields=['is_active', 'active_day', 'version'])
                        schedule = CentralRouletteSchedule.objects.filter(
                            central_id=selected_company.central_id,
                        ).first()
                        if can_adjust(schedule, now()):
                            record_roulette_event(
                                roulette, request.user, RouletteControlEvent.Action.STOP,
                                {'is_active': True}, {'is_active': False},
                            )
                    messages.success(request, 'Roleta parada com sucesso.')
                return redirect(redirect_url)

            if action != 'save_priorities':
                messages.error(request, 'Ação de roleta inválida.')
                return redirect(redirect_url)

            positions = request.POST.getlist('priority_positions')
            values = request.POST.getlist('priority_users')
            selected = [value for value in values if value]

            if not selected_company:
                messages.error(request, 'Selecione uma company para configurar a roleta.')
            elif len(positions) != len(values):
                messages.error(request, 'A configuração das prioridades é inválida.')
            else:
                try:
                    parsed_positions = [int(position) for position in positions]
                except (TypeError, ValueError):
                    parsed_positions = []

                if positions and (
                    not parsed_positions
                    or any(position < 1 for position in parsed_positions)
                ):
                    messages.error(request, 'As posições devem ser números positivos.')
                elif len(parsed_positions) != len(set(parsed_positions)):
                    messages.error(request, 'As posições não podem ser repetidas.')
                else:
                    operator_ids = set(
                        str(pk) for pk in operators.values_list('pk', flat=True)
                    )
                    if any(value not in operator_ids for value in selected):
                        messages.error(
                            request,
                            'Selecione apenas corretores ativos da company escolhida.'
                        )
                    else:
                        with distribution_transaction(
                            'roulette_priorities',
                            company_id=selected_company.pk,
                            central_id=selected_company.central_id,
                        ):
                            lock_central_shared(selected_company.central_id)
                            locked_company = Company.objects.select_for_update(
                                of=('self',),
                            ).get(
                                pk=selected_company.pk,
                            )
                            schedule = CentralRouletteSchedule.objects.filter(
                                central_id=selected_company.central_id,
                            ).first()
                            if not can_adjust(schedule, now()):
                                messages.error(
                                    request,
                                    'Não é permitido ajustar a roleta fora do horário programado.',
                                )
                                return redirect(redirect_url)
                            roulette = ManualRouletteDistribution.objects.select_for_update(
                                of=('self',),
                            ).filter(
                                company=selected_company,
                            ).first()
                            current_version = roulette.version if roulette else 0
                            if request.POST.get('roulette_version') != str(current_version):
                                messages.error(request, 'A roleta mudou. Recarregue a página.')
                                return redirect(redirect_url)
                            proposed = [
                                int(operator_id) if operator_id else None
                                for operator_id in values
                            ]
                            previous = list(
                                roulette.priorities.filter(is_current=True)
                                .order_by('position')
                                .values_list('operator_id', flat=True)
                            ) if roulette else []
                            reset_needed = not any(proposed) and (
                                locked_company.redistribution is not None
                                or bool(roulette and roulette.is_active)
                                or bool(
                                    roulette
                                    and roulette.delivery_marker_reset_at is None
                                )
                                or LeadTAState.objects.filter(
                                    company=locked_company, status='waiting',
                                ).exists()
                            )
                            if previous == proposed and not reset_needed:
                                messages.info(request, 'As prioridades não foram alteradas.')
                                return redirect(redirect_url)
                            if not roulette:
                                roulette = ManualRouletteDistribution.objects.create(
                                    company=locked_company,
                                )
                            before = {
                                'priorities': snapshot_priorities(roulette),
                                'next_position': roulette.next_position,
                                'is_active': roulette.is_active,
                                'ta_minutes': locked_company.redistribution,
                            }
                            roulette.priorities.all().delete()
                            ManualRoulettePriority.objects.bulk_create([
                                ManualRoulettePriority(
                                    roulette=roulette,
                                    position=index,
                                    operator_id=operator_id or None,
                                )
                                for index, operator_id in enumerate(values, start=1)
                            ])
                            roulette.next_position = 1
                            roulette.priorities_revision += 1
                            roulette.version += 1
                            roulette.save(update_fields=['next_position', 'priorities_revision', 'version'])
                            if not any(proposed):
                                reset_empty_roulette_locked(
                                    locked_company, roulette, request.user,
                                )
                            after = {
                                'priorities': snapshot_priorities(roulette),
                                'next_position': roulette.next_position,
                                'is_active': roulette.is_active,
                                'ta_minutes': locked_company.redistribution,
                            }
                            record_roulette_event(
                                roulette, request.user, RouletteControlEvent.Action.PRIORITIES,
                                before, after,
                            )
                        if not any(proposed):
                            messages.success(
                                request,
                                'Roleta limpa e parada. TA desativado. '
                                'Leads mantidos com seus responsáveis.',
                            )
                        else:
                            messages.success(
                                request, 'Prioridades salvas com sucesso.',
                            )
                        return redirect(redirect_url)

            return redirect(redirect_url)

        if user_role == 'clientes':
            selected_users = request.POST.getlist('users')
            User.objects.filter(company=user.company, is_active=True).update(on_duty=False)
            User.objects.filter(
                company=user.company, is_active=True, pk__in=selected_users
            ).update(on_duty=True)
        else:
            selected_companies = request.POST.getlist('companies')
            Company.objects.filter(central=user.central, active=True).update(on_duty=False)
            Company.objects.filter(
                central=user.central, active=True, pk__in=selected_companies
            ).update(on_duty=True)
        return redirect('/settings/distributions/operators/')

    if request.GET.get('duty'):
        if user_role == 'clientes':
            operation.on_duty = request.GET.get('duty')
            operation.save(update_fields=['on_duty'])
        else:
            operation.on_duty = request.GET.get('duty')
            operation.save(update_fields=['on_duty'])
        return redirect('/settings/distributions/operators/')

    return render(request, 'pages/distributions/operators.html', {
        'user': user,
        'user_role': user_role,
        'users': users,
        'menu': 4,
        'operation': operation,
        'distribution_is_active': distribution_is_active,
        'mode': mode,
        'roulette_enabled': roulette_enabled,
        'roulette': roulette,
        'selected_company': selected_company,
        'operators': operators,
        'priority_rows': priority_rows,
        'roulette_companies': roulette_companies,
        'roulette_configs': roulette_configs,
        'roulette_schedule': roulette_schedule,
        'history_rows': history_rows,
        'ta_can_adjust': roulette_schedule['can_adjust'],
    })

@login_required(login_url='/login/')
def distribution_whatsapp(request):
	user = User.objects.select_related("central", "company").get(pk=request.user)
	user_role = user.role

	if user_role == "clientes":
		campaigns = WhatsappDistributionUser.objects.filter(company=user.company).order_by('-pk')
		users_companies = User.objects.filter(company=user.company, groups__name='operadores', is_active=True)
	else:
		campaigns = WhatsappDistributionUser.objects.filter(central=user.central, company__isnull=True).order_by('-pk')
		users_companies = Company.objects.filter(central=user.central, active=True)

	if request.GET.get('duty'):
		if user_role == "clientes":
			duty = Company.objects.get(pk=user.company.pk)
		else:
			duty = Central.objects.get(pk=user.central.pk)
		duty.whatsapp_on_duty = request.GET.get('duty')
		duty.save()
		
		return redirect('/settings/distributions/whatsapp/')
	
	if request.GET.get('delete'):
		WhatsappDistributionUser.objects.get(pk=request.GET.get('delete')).delete()
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	if request.POST:
		name = request.POST.get('name')
		if user_role == "clientes":
			users = request.POST.getlist('users')
			lp = WhatsappDistributionUser(central=user.central, company=user.company, name=name)
			lp.save()

			for u in users:
				user = User.objects.get(pk=u)
				print (user)
				lp.base_users.add(user)
				lp.users.add(user)
		else:
			companies = request.POST.getlist('companies')
			lp = WhatsappDistributionUser(central=user.central, name=name)
			lp.save()

			for c in companies:
				company = Company.objects.get(pk=c)
				lp.base_companies.add(company)
				lp.companies.add(company)

		return redirect('/settings/distributions/whatsapp/')

	return render(request, 'pages/distributions/whatsapp.html', {
		"menu": 4,
		"user": user,
		'user_role': user_role,
		"campaigns": campaigns,
		"users_companies": users_companies
	})

@login_required(login_url='/login/')
def distribution_landingpage(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if user_role == "clientes":
		landingpages = LandingPageDistribution.objects.filter(company=user.company).order_by('-pk')
		users_companies = User.objects.filter(company=user.company, groups__name='operadores', is_active=True)
	else:
		landingpages = LandingPageDistribution.objects.filter(central=user.central, company__isnull=True).order_by('-pk')
		users_companies = Company.objects.filter(central=user.central, active=True)

	if request.GET.get('duty'):
		if user_role == "clientes":
			duty = Company.objects.get(pk=user.company.pk)
		else:
			duty = Central.objects.get(pk=user.central.pk)
		
		duty.landingpages_on_duty = request.GET.get('duty')
		duty.save()
		return redirect('/settings/distributions/landingpage/')
	
	if request.GET.get('delete'):
		LandingPageDistribution.objects.get(pk=request.GET.get('delete')).delete()
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	if request.POST:
		name = request.POST.get('name')
		url = request.POST.get('url')
		if user_role == "clientes":
			users = request.POST.getlist('users')
			lp = LandingPageDistribution(central=user.central, company=user.company, name=name, url=url)
			lp.save()

			for u in users:
				user = User.objects.get(pk=u)
				lp.base_users.add(user)
				lp.users.add(user)
		else:
			companies = request.POST.getlist('companies')
			lp = LandingPageDistribution(central=user.central, name=name, url=url)
			lp.save()

			for c in companies:
				company = Company.objects.get(pk=c)
				lp.base_companies.add(company)
				lp.companies.add(company)

		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	return render(request, 'pages/distributions/landingpage.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"landingpages": landingpages,
		"users_companies": users_companies
	})

@login_required(login_url='/login/')
def distribution_landingpage_edit(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	
	if user_role == "centrais":
		landingpage = LandingPageDistribution.objects.get(central=user.central, company__isnull=True, pk=id)
	else:
		landingpage = LandingPageDistribution.objects.get(central=user.central, company=user.company, pk=id)
	

	return render(request, 'pages/distributions/landingpage_edit.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"landingpage": landingpage,
	})

@login_required(login_url='/login/')
def distribution_facebook(request):
	user = User.objects.select_related("central", "company").get(pk=request.user)
	user_role = user.role

	if user_role == "clientes":
		campaigns = CampaignFacebookDistribution.objects.filter(company=user.company).order_by('-pk')
		users_companies = User.objects.filter(company=user.company, groups__name='operadores', is_active=True)
	else:
		campaigns = CampaignFacebookDistribution.objects.filter(central=user.central, company__isnull=True).order_by('-pk')
		users_companies = Company.objects.filter(central=user.central, active=True)

	if request.GET.get('duty'):
		if user_role == "clientes":
			duty = Company.objects.get(pk=user.company.pk)
		else:
			duty = Central.objects.get(pk=user.central.pk)
		duty.campaign_on_duty = request.GET.get('duty')
		duty.save()
		
		return redirect('/settings/distributions/facebook/')
	
	if request.GET.get('delete'):
		CampaignFacebookDistribution.objects.get(pk=request.GET.get('delete')).delete()
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	if request.POST:
		fb_id = request.POST.get('fb_id')
		name = request.POST.get('name')
		if user_role == "clientes":
			users = request.POST.getlist('users')
			lp = CampaignFacebookDistribution(central=user.central, company=user.company, name=name, fbid=fb_id)
			lp.save()

			for u in users:
				user = User.objects.get(pk=u)
				lp.base_users.add(user)
				lp.users.add(user)
		else:
			companies = request.POST.getlist('companies')
			lp = CampaignFacebookDistribution(central=user.central, name=name, fbid=fb_id)
			lp.save()

			for c in companies:
				company = Company.objects.get(pk=c)
				lp.base_companies.add(company)
				lp.companies.add(company)

		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	return render(request, 'pages/distributions/facebook.html', {
		"menu": 4,
		"user": user,
		'user_role': user_role,
		"campaigns": campaigns,
		"users_companies": users_companies
	})

@login_required(login_url='/login/')
def distribution_facebook_edit(request, id):
	user = User.objects.select_related("central", "company").get(pk=request.user)
	user_role = user.role

	if user_role == "centrais":
		facebook = CampaignFacebookDistribution.objects.get(central=user.central, company__isnull=True, pk=id)
		users_companies = Company.objects.filter(central=user.central, active=True)
	else:
		facebook = CampaignFacebookDistribution.objects.get(central=user.central, company=user.company, pk=id)
		users_companies = User.objects.filter(company=user.company, groups__name='operadores', is_active=True)

	if request.GET.get('delete'):
		CampaignFacebookDistribution.objects.get(pk=request.GET.get('delete')).delete()
		return HttpResponseRedirect('/settings/distributions/facebook/')
	
	if request.POST:
		fb_id = request.POST.get('fb_id')
		name = request.POST.get('name')
		
		facebook.name = name
		facebook.fbid = fb_id
		facebook.save()

		if user_role == "clientes":
			users = request.POST.getlist('users')
			facebook.save()
			
			if users:
				facebook.users.clear()
				facebook.base_users.clear()
				for u in users:
					user = User.objects.get(pk=u)
					facebook.base_users.add(user)
					facebook.users.add(user)
		else:
			companies = request.POST.getlist('companies')
			
			if companies:
				facebook.base_companies.clear()
				facebook.companies.clear()
				for c in companies:
					company = Company.objects.get(pk=c)
					facebook.base_companies.add(company)
					facebook.companies.add(company)
		messages.success(request, 'success')
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))


	return render(request, 'pages/distributions/facebook_edit.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"facebook": facebook,
		"users_companies": users_companies
	})

@login_required(login_url='/login/')
@group_required(["centrais", "clientes"])
def settings_central__status(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if request.POST:
		all_status = ""
		status_list = request.POST.getlist('status')
		for s in status_list:
			status = Condition.objects.get(pk=s)
			all_status = all_status + ", " + status.name
		user.central.conditions = all_status
		user.central.save()
		messages.success(request, 'successs')

	return render(request, 'pages/central/settings_central__status.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 0,
		"status": Condition.get_status_by_flow()
	})

def replace_mask_money(value):
    if value:
        # Primeiro remove o prefixo
        cleaned = value.replace("R$ ", "")
        # Depois remove os pontos (milhares) ANTES de trocar a vírgula
        cleaned = cleaned.replace(".", "")
        # Por fim troca a vírgula por ponto (decimal)
        cleaned = cleaned.replace(",", ".")
        return float(cleaned) if cleaned else 0.0
    return 0.0
	
@login_required(login_url='/login/')
def settings_central__teams(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not user_role == "clientes" and not user_role == "centrais":
		return HttpResponseRedirect('/blog/')
	
	teams = []
	for c in Central.getCompaniesFromCentral(user.central):
		teams.append({
			"company": c,
			# prefetch: o template lê u.groups.all.0 de cada usuário (antes, 1 query por usuário)
			"users": User.objects.filter(company=c.pk).prefetch_related("groups")
		})

	if request.POST.get("type") == "company":
		company = Company.objects.get(pk=request.POST.get("company"))
		company.name = request.POST.get("value")
		company.save()
	
	if request.POST.get("type") == "operator":
		try:
			selected_user = request.POST.get("user", None)
			selected_user = User.objects.get(pk=selected_user) if selected_user else None
			if selected_user:
				if request.POST.get("field") == "name":
					selected_user.first_name = request.POST.get("value")
					
				if request.POST.get("field") == "username":
					username = request.POST.get("value")
					if selected_user.username != username:
						if User.objects.filter(username=username).exists():
							return JsonResponse({ "error": "already_exist"}, safe=False)
						token = generate_uuid()
						user.is_active = False
						if user.activate_token != None:
							token = user.activate_token
						user.activate_token = token
						
						is_token_exist = Token.objects.filter(user=selected_user).first()
						if is_token_exist:
							is_token_exist.delete()
						active_user_mail.delay(user.username, token, user.central.type)

					selected_user.username = username
				selected_user.save()
		except Exception as ex:
			return JsonResponse({ "error": "error"}, safe=False)

	if request.GET.get("user") and request.GET.get("status"):
		selected_user = User.objects.get(pk=request.GET.get("user"))
		status = True if request.GET.get("status") == "True" else False
		selected_user.is_active = status
		selected_user.save()
		if status == False:
			distribute_operators_leads.delay(json.dumps({ "user": selected_user.pk }))
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))
	
	if request.GET.get("team") and request.GET.get("status"):
		company = Company.objects.get(pk=request.GET.get("team"))
		status = True if request.GET.get("status") == "True" else False
		company.active = status
		company.save()
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	return render(request, 'pages/central/settings_central__equipes.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 2,
		"teams": teams,
		"central_users": User.objects.filter(central=user.central, company__isnull=True).order_by('first_name').prefetch_related("groups")
	})

@login_required(login_url='/login/')
@group_required(["centrais", "clientes", "vendas", "operadores"])
def settings_central__empreendimentos(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	
	if not any(x in user.central.get_modules for x in ['salesmanagement', 'provisional_products']):
		return HttpResponseRedirect('/blog/')
		
	empreendimentos = Empreendimento.objects.filter(central=user.central, is_deleted=False)

	if request.POST:
		empreendimento = Empreendimento(
			central=user.central,
			name=request.POST.get("name"), 
			social_reason=request.POST.get("social_reason"), 
			registration_id=request.POST.get("registration_id"), 
			comercial_status=request.POST.get("comercial_status"), 
			work_status=request.POST.get("work_status"), 
			segment=request.POST.get("segment"), 
			construction_type=request.POST.get("construction_type"), 
			cep=request.POST.get("cep"), 
			address=request.POST.get("address"), 
			address_number=request.POST.get("address_number"), 
			pickup=request.POST.get("pickup"), 
			neighborhood=request.POST.get("neighborhood"), 
			state=request.POST.get("state"),
			city=request.POST.get("city"),
			characteristics=request.POST.get("characteristics"),
			details=request.POST.get("benefits")
		)
		empreendimento.save()

		if request.FILES:
			if 'logo' in request.FILES:
				logo = upload_file_to_bucket_path_v2(request.FILES['logo'], f'default/salesmanagement/empreendimentos/{empreendimento.pk}/')
				empreendimento.logo = logo

			if 'logo_construtora' in request.FILES:
				logo_construtora = upload_file_to_bucket_path_v2(request.FILES['logo_construtora'], f'default/salesmanagement/empreendimentos/{empreendimento.pk}/')
				empreendimento.logo_construtora = logo_construtora

			if 'image_url' in request.FILES:
				image_url = upload_file_to_bucket_path_v2(request.FILES['image_url'], f'default/salesmanagement/empreendimentos/{empreendimento.pk}/')
				empreendimento.image_url = image_url

		empreendimento.save()

		# Criar Company automaticamente com o mesmo nome do empreendimento.
		# Falhas aqui não devem quebrar a criação do empreendimento.
		try:
			from pages.netiv_utils import ensure_company_for_empreendimento
			ensure_company_for_empreendimento(empreendimento)
		except Exception as exc:
			import logging
			logging.getLogger(__name__).exception(
				"[empreendimentos] Falha ao criar Company automática para Empreendimento %s: %s",
				empreendimento.pk, exc
			)

	return render(request, 'pages/salesmanagement/empreendimentos/empreendimentos.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 4,
		"empreendimentos": empreendimentos
	})

@login_required(login_url='/login/')
# @group_required(["centrais", "clientes", "vendas", "operadores"])
def settings_central__empreendimentos_details(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not any(x in user.central.get_modules for x in ['salesmanagement', 'provisional_products']):
		return HttpResponseRedirect('/blog/')
	
	empreendimento = Empreendimento.objects.get(pk=id, central=user.central)
	unidades = Unit.objects.filter(empreendimento=empreendimento).order_by("block")

	if request.GET.get('delete') == "true":
		empreendimento.is_deleted = True
		empreendimento.save()
		
		return HttpResponseRedirect('/settings/central/empreendimentos/')

	if request.POST:
		empreendimento.name = request.POST.get("name")
		empreendimento.social_reason = request.POST.get("social_reason")
		empreendimento.registration_id = request.POST.get("registration_id")
		empreendimento.comercial_status = request.POST.get("comercial_status")
		empreendimento.work_status = request.POST.get("work_status")
		empreendimento.segment = request.POST.get("segment")
		empreendimento.construction_type = request.POST.get("construction_type")
		empreendimento.cep = request.POST.get("cep")
		empreendimento.address = request.POST.get("address")
		empreendimento.address_number = request.POST.get("address_number")
		empreendimento.neighborhood = request.POST.get("neighborhood")
		empreendimento.state = request.POST.get("state")
		empreendimento.city = request.POST.get("city")
		empreendimento.pickup = request.POST.get("pickup")
		empreendimento.characteristics = request.POST.get("characteristics")
		empreendimento.details = request.POST.get("benefits")

		if request.FILES:
			if 'logo' in request.FILES:
				logo = upload_file_to_bucket_path_v2(request.FILES['logo'], f'default/salesmanagement/empreendimentos/{empreendimento.pk}/')
				empreendimento.logo = logo
			
			if 'logo_construtora' in request.FILES:
				logo_construtora = upload_file_to_bucket_path_v2(request.FILES['logo_construtora'], f'default/salesmanagement/empreendimentos/{empreendimento.pk}/')
				empreendimento.logo_construtora = logo_construtora
			
			if 'image_url' in request.FILES:
				image_url = upload_file_to_bucket_path_v2(request.FILES['image_url'], f'default/salesmanagement/empreendimentos/{empreendimento.pk}/')
				empreendimento.image_url = image_url
		
		empreendimento.save()
		return HttpResponseRedirect(f'/settings/central/empreendimentos/{empreendimento.pk}/')

	return render(request, 'pages/salesmanagement/empreendimentos/details.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 1,
		"empreendimento": empreendimento,
		"unidades": unidades
	})

@login_required(login_url='/login/')
@group_required(["centrais", "clientes", "vendas", "operadores"])
def settings_central__empreendimentos_viability(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	
	if not any(x in user.central.get_modules for x in ['salesmanagement', 'provisional_products']):
		return HttpResponseRedirect('/blog/')
	
	empreendimento = Empreendimento.objects.get(pk=id, central=user.central)
	viability, created = ProposalMinimumViability.objects.get_or_create(empreendimento=empreendimento)

	if request.POST:
		viability.parametro_min_entrada_chaves = replace_mask_money(request.POST.get('parametro_min_entrada_chaves', None))
		viability.qtd_parcelas = request.POST.get('qtd_parcelas')
		viability.intercalada = replace_mask_money(request.POST.get('intercalada', None))
		viability.comprometimento_renda = request.POST.get('comprometimento_renda')

		viability.save()

	return render(request, 'pages/salesmanagement/empreendimentos/viability.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 6,
		"empreendimento": empreendimento,
		"viability": viability
	})

@login_required(login_url='/login/')
def settings_central__empreendimentos_units(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	
	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/blog/')

	empreendimento = Empreendimento.objects.get(pk=id, central=user.central)
	from django.db.models import Count
	unidades = (
		Unit.objects
		.select_related("block")
		.filter(empreendimento=empreendimento)
		.annotate(reservation_count=Count("reservation"))
		.order_by("block")
	)
	blocks = SalesBlock.objects.filter(empreendimento=empreendimento)

	if request.GET.get('delete'):
		unit = Unit.objects.get(pk=request.GET.get('delete'))
		unit.delete()
		return redirect(f"/settings/central/empreendimentos/{empreendimento.pk}/units/")

	if request.POST and user_role != "operadores":
		is_edit = request.POST.get("is_edit", None)
		name = request.POST.get("name")
		number = request.POST.get("number")
		floor = request.POST.get("floor")
		status = request.POST.get("status")
		characteristics = request.POST.get("characteristics")
		block = request.POST.get("block")
		block = SalesBlock.objects.get(pk=block) if block else None
		total_area = request.POST.get("total_area").replace(",", ".")
		price = request.POST.get("price").replace(".", "").replace("R$ ", "").replace(",", ".")
		average_price = None
		if request.POST.get("average_price"):
			average_price = request.POST.get("average_price").replace(".", "").replace("R$ ", "").replace(",", ".")

		if not is_edit:
			unit = Unit(empreendimento=empreendimento, name=name, number=request.POST.get("number"), floor=request.POST.get("floor"), total_area=total_area, price=price, average_price=average_price, status=request.POST.get("status"), block=block, characteristics=request.POST.get("characteristics"))
		else:
			unit = Unit.objects.get(empreendimento=empreendimento, pk=request.POST.get("unit_id"))
			unit.name = name
			unit.number = number
			unit.floor = floor
			unit.status = status
			unit.characteristics = characteristics
			unit.block = block
			unit.total_area = total_area
			unit.price = price
			unit.average_price = average_price
	
		unit.save()

		if request.POST.get('redirect') and request.POST.get('redirect') == "true":
			return HttpResponseRedirect('/chat/' + request.POST.get('lead'))
		
	return render(request, 'pages/salesmanagement/empreendimentos/units.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 2,
		"empreendimento": empreendimento,
		"unidades": unidades,
		"blocks": blocks
	})

@login_required(login_url='/login/')
def settings_central__empreendimentos_blocks(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/blog/')

	empreendimento = Empreendimento.objects.get(pk=id, central=user.central)

	if request.GET.get("delete"):
		SalesBlock.objects.get(empreendimento=empreendimento, pk=request.GET.get("id")).delete()
		return redirect(f"/settings/central/empreendimentos/{empreendimento.pk}/blocks/")
		
	if request.POST:
		is_edit = request.POST.get("is_edit", None)
		name = request.POST.get("name")

		if not is_edit:
			block = SalesBlock(empreendimento=empreendimento, name=name)
		else:
			block = SalesBlock.objects.get(empreendimento=empreendimento, pk=request.POST.get("block_id"))
			block.name = name

		block.save() 

	blocks = SalesBlock.objects.filter(empreendimento=empreendimento).order_by("name")
		
	return render(request, 'pages/salesmanagement/empreendimentos/blocks.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 3,
		"empreendimento": empreendimento,
		"blocks": blocks
	})

@login_required(login_url='/login/')
def settings_central__empreendimentos_documents(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not any(x in user.central.get_modules for x in ['salesmanagement', 'provisional_products']):
		return HttpResponseRedirect('/blog/')
	
	empreendimento = Empreendimento.objects.get(pk=id, central=user.central)

	if request.GET.get("delete"):
		SalesDocument.objects.get(empreendimento=empreendimento, pk=request.GET.get("id")).delete()
		return redirect(f"/settings/central/empreendimentos/{empreendimento.pk}/documents/")

	if request.POST and request.FILES:
		for f in request.FILES.getlist('file'):
			url = upload_file_to_bucket_path_v2(f, f'default/salesmanagement/{user.central.pk}/empreendimentos/{empreendimento.pk}/{request.POST.get("doc_type")}/')

			document = SalesDocument(empreendimento=empreendimento, name=request.POST.get('name'), doc_type=request.POST.get("doc_type"), source=url)
			document.save()
			return HttpResponseRedirect(f'/settings/central/empreendimentos/{empreendimento.pk}/documents/')

	documents = SalesDocument.objects.filter(empreendimento=empreendimento).order_by("doc_type")
		
	return render(request, 'pages/salesmanagement/empreendimentos/documents.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 5,
		"empreendimento": empreendimento,
		"documents": documents
	})

@login_required(login_url='/login/')
@group_required(["centrais", "clientes", "vendas", "operadores"])
def settings_central__empreendimentos_mirror_sales(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/blog/')
	
	empreendimento = Empreendimento.objects.get(pk=id, central=user.central)
	blocks = list(SalesBlock.objects.filter(empreendimento=empreendimento))

	# Contagens por status, unidades e pré-reservas em 3 queries agregadas
	# (antes: 4 COUNT + 1 query de unidades por bloco + 1 COUNT de reservas
	# por unidade — 165 queries num empreendimento de 145 unidades).
	status_counts = dict(Unit.objects.filter(empreendimento=empreendimento).order_by().values_list("status").annotate(n=Count("pk")))
	mirror_values = {
		"reserved": status_counts.get("reservada", 0),
		"available": status_counts.get("ativa", 0),
		"vendida": status_counts.get("vendida", 0),
		"desativada": status_counts.get("desativada", 0),
	}

	units_by_block = {b.pk: [] for b in blocks}
	for u in Unit.objects.filter(empreendimento=empreendimento, block__in=blocks).order_by('number'):
		units_by_block[u.block_id].append(u)
	mirror = [{"block": b.name, "units": units_by_block[b.pk]} for b in blocks]

	reservations_per_unit = dict(
		Reservation.objects.filter(unit__empreendimento=empreendimento, unit__status="ativa")
		.order_by().values_list("unit_id").annotate(n=Count("pk"))
	)

	mirror_values["prereservation"] = 0
	prereservations_for_count = 0
	for m in mirror:
		for u in m["units"]:
			count_prereservations = reservations_per_unit.get(u.pk, 0)
			if count_prereservations > 0:
				prereservations_for_count += 1
				u.prereservation = True
				mirror_values["prereservation"] += count_prereservations

	mirror_values["available"] = mirror_values["available"] - prereservations_for_count

	return render(request, 'pages/salesmanagement/empreendimentos/mirror.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 7,
		"empreendimento": empreendimento,
		"mirror": mirror,
		"mirror_values": mirror_values
	})

@login_required(login_url='/login/')
def settings_central__empreendimentos_commission_tables(request, id):
    """
    Gerencia tabelas de comissão por empreendimento.
    """
    user = User.getUser_by_id(request.user.pk)
    user_role = user.role

    if not any(x in user.central.get_modules for x in ['salesmanagement', 'provisional_products']):
        return HttpResponseRedirect('/blog/')

    can_approve_sales = user_can_approve_sales(request.user)
    if not can_approve_sales:
        return HttpResponseRedirect('/blog/')

    empreendimento = Empreendimento.objects.get(pk=id, central=user.central)
    can_edit = can_approve_sales

    if request.POST and can_edit:
        action = request.POST.get('action')

        # ── APPLY: copia template → cria instância no banco ──
        if action == 'apply':
            template_key = request.POST.get('template_key')
            if template_key and template_key in COMMISSION_TEMPLATES:
                tpl = COMMISSION_TEMPLATES[template_key]
                from decimal import Decimal
                table = EmpreendimentoCommissionTable.objects.create(
                    empreendimento=empreendimento,
                    template_key=template_key,
                    name=tpl['name'],
                    comissao_total=Decimal('0.00'),
                )
                for role in tpl['roles']:
                    EmpreendimentoCommissionRole.objects.create(
                        commission_table=table,
                        role_key=role['role_key'],
                        role_display_name=role['role_display_name'],
                        percentage=Decimal(role['percentage']),
                    )
                table.recalculate_total()

                if not EmpreendimentoCommissionTable.objects.filter(
                    empreendimento=empreendimento, is_default=True
                ).exists():
                    table.is_default = True
                    table.save(update_fields=['is_default'])

                messages.success(request, f'Tabela "{tpl["name"]}" aplicada com sucesso!')

        # ── SAVE: atualiza porcentagens de uma tabela ──
        elif action == 'save':
            table_id = request.POST.get('table_id')
            try:
                table = EmpreendimentoCommissionTable.objects.get(
                    pk=table_id, empreendimento=empreendimento
                )
                new_name = request.POST.get(f'table_name_{table_id}')
                if new_name:
                    table.name = new_name
                    table.save(update_fields=['name'])

                from decimal import Decimal, InvalidOperation
                saved_roles = []
                for role in table.roles.all():
                    pct_value = request.POST.get(f'role_{role.pk}')
                    if pct_value is not None:
                        try:
                            pct_clean = pct_value.strip().replace(',', '.')
                            if pct_clean:
                                role.percentage = Decimal(pct_clean)
                                role.save(update_fields=['percentage'])
                                saved_roles.append(f'{role.role_display_name}: {role.percentage}%')
                        except (InvalidOperation, ValueError, AttributeError) as e:
                            messages.warning(
                                request,
                                f'Valor inválido para o campo "{role.role_display_name}": {pct_value}'
                            )
                table.recalculate_total()
                messages.success(
                    request,
                    f'Tabela "{table.name}" salva com sucesso! Total: {table.comissao_total}%'
                )
            except EmpreendimentoCommissionTable.DoesNotExist:
                messages.error(request, 'Tabela não encontrada.')

        # ── DELETE: exclui instância (hard delete) ──
        elif action == 'delete':
            table_id = request.POST.get('table_id')
            try:
                table = EmpreendimentoCommissionTable.objects.get(
                    pk=table_id, empreendimento=empreendimento
                )
                table_name = table.name
                was_default = table.is_default
                table.delete()
                if was_default:
                    remaining = EmpreendimentoCommissionTable.objects.filter(
                        empreendimento=empreendimento
                    ).first()
                    if remaining:
                        remaining.is_default = True
                        remaining.save(update_fields=['is_default'])
                messages.success(request, f'Tabela "{table_name}" excluída com sucesso!')
            except EmpreendimentoCommissionTable.DoesNotExist:
                messages.error(request, 'Tabela não encontrada.')

        # ── SET_DEFAULT: marca uma tabela como padrão ──
        elif action == 'set_default':
            table_id = request.POST.get('table_id')
            try:
                EmpreendimentoCommissionTable.objects.filter(
                    empreendimento=empreendimento, is_default=True
                ).update(is_default=False)
                table = EmpreendimentoCommissionTable.objects.get(
                    pk=table_id, empreendimento=empreendimento
                )
                table.is_default = True
                table.save(update_fields=['is_default'])
                messages.success(request, f'"{table.name}" definida como tabela padrão!')
            except EmpreendimentoCommissionTable.DoesNotExist:
                messages.error(request, 'Tabela não encontrada.')

        # ── ADD_ROLE: adiciona novo campo/função a uma tabela ──
        elif action == 'add_role':
            table_id = request.POST.get('table_id')
            new_role_name = request.POST.get('new_role_name', '').strip()
            new_role_pct = request.POST.get('new_role_percentage', '0')
            if table_id and new_role_name:
                try:
                    from decimal import Decimal
                    table = EmpreendimentoCommissionTable.objects.get(
                        pk=table_id, empreendimento=empreendimento
                    )
                    role_key = new_role_name.lower().replace(' ', '_').replace('+', '_')
                    EmpreendimentoCommissionRole.objects.create(
                        commission_table=table,
                        role_key=role_key,
                        role_display_name=new_role_name,
                        percentage=Decimal(new_role_pct.replace(',', '.')),
                    )
                    table.recalculate_total()
                    messages.success(request, f'Campo "{new_role_name}" adicionado!')
                except EmpreendimentoCommissionTable.DoesNotExist:
                    messages.error(request, 'Tabela não encontrada.')

        # ── DELETE_ROLE: remove um campo/função de uma tabela ──
        elif action == 'delete_role':
            role_id = request.POST.get('role_id')
            try:
                role = EmpreendimentoCommissionRole.objects.get(pk=role_id)
                if role.commission_table.empreendimento == empreendimento:
                    table = role.commission_table
                    role_name = role.role_display_name
                    role.delete()
                    table.recalculate_total()
                    messages.success(request, f'Campo "{role_name}" removido!')
            except EmpreendimentoCommissionRole.DoesNotExist:
                messages.error(request, 'Campo não encontrado.')

        # ── CREATE_CUSTOM: cria tabela vazia do zero (sem template) ──
        elif action == 'create_custom':
            new_name = (request.POST.get('new_table_name') or '').strip()
            if not new_name:
                messages.error(request, 'Informe um nome para a tabela.')
            elif EmpreendimentoCommissionTable.objects.filter(
                empreendimento=empreendimento, name__iexact=new_name
            ).exists():
                messages.error(request, f'Já existe uma tabela "{new_name}" neste empreendimento.')
            else:
                from decimal import Decimal
                slug = re.sub(r'[^a-z0-9]+', '_', new_name.lower()).strip('_') or 'tabela'
                template_key = f'custom_{empreendimento.pk}_{slug}'
                EmpreendimentoCommissionTable.objects.create(
                    empreendimento=empreendimento,
                    template_key=template_key,
                    name=new_name,
                    comissao_total=Decimal('0.00'),
                )
                messages.success(request, f'Tabela "{new_name}" criada. Adicione os campos abaixo.')

        return HttpResponseRedirect(f'/settings/central/empreendimentos/{empreendimento.pk}/commission-tables/')

    # ── GET: lista tabelas aplicadas + templates disponíveis ──
    tables = EmpreendimentoCommissionTable.objects.filter(
        empreendimento=empreendimento
    ).prefetch_related('roles')

    applied_keys = set(tables.values_list('template_key', flat=True))
    available_templates = {
        k: v for k, v in COMMISSION_TEMPLATES.items() if k not in applied_keys
    }

    return render(request, 'pages/salesmanagement/empreendimentos/commission_tables.html', {
        "user": user,
        "user_role": user_role,
        "menu": 4,
        "sub_menu": 8,
        "empreendimento": empreendimento,
        "tables": tables,
        "available_templates": available_templates,
        "can_approve_sales": can_approve_sales,
        "can_edit": can_edit,
    })

@login_required(login_url='/login/')
def get_commission_table_for_sale(request):
    """
    Retorna a tabela de comissões padrão do empreendimento +
    os valores customizados da venda (se existirem).

    GET /salesmanagement/api/commission-table/?empreendimento=XXX&venda_id=YYY
    """
    try:
        empreendimento_name = request.GET.get('empreendimento', '').strip()
        venda_id = request.GET.get('venda_id', '').strip()

        if not empreendimento_name:
            return JsonResponse({'roles': [], 'sale_roles': [], 'has_default_table': False})

        # Buscar empreendimento pelo nome
        try:
            empreendimento = Empreendimento.objects.get(name=empreendimento_name)
        except Empreendimento.DoesNotExist:
            return JsonResponse({'roles': [], 'sale_roles': [], 'has_default_table': False})

        # Buscar TODAS as tabelas do empreendimento (com suas roles)
        tables_qs = EmpreendimentoCommissionTable.objects.filter(
            empreendimento=empreendimento
        ).prefetch_related('roles').order_by('-is_default', 'name')

        tables = []
        default_table = None
        for tbl in tables_qs:
            if tbl.is_default and default_table is None:
                default_table = tbl
            tables.append({
                'id': tbl.pk,
                'name': tbl.name,
                'is_default': tbl.is_default,
                'comissao_total': float(tbl.comissao_total or 0),
                'roles': [
                    {
                        'role_key': r.role_key,
                        'role_display_name': r.role_display_name,
                        'percentage': float(r.percentage),
                    }
                    for r in tbl.roles.all()
                ],
            })

        # Compatibilidade: roles da tabela padrão (mantém contrato antigo)
        roles = []
        if default_table:
            for role in default_table.roles.all():
                roles.append({
                    'role_key': role.role_key,
                    'role_display_name': role.role_display_name,
                    'percentage': float(role.percentage),
                })

        # Buscar valores customizados da venda + tabela selecionada
        sale_roles = []
        selected_table_id = None
        saved_installments = []
        lead = None
        if venda_id:
            try:
                lead = Context.objects.get(id=venda_id)
                for sale_role in SaleCommissionRole.objects.filter(sale=lead):
                    sale_roles.append({
                        'role_key': sale_role.role_key,
                        'role_display_name': sale_role.role_display_name,
                        'percentage': float(sale_role.percentage),
                        'recipient_name': sale_role.recipient_name or '',
                    })
                if lead.selected_commission_table_id:
                    selected_table_id = lead.selected_commission_table_id

                for installment in SaleCommissionInstallment.objects.filter(
                    sale=lead
                ).prefetch_related('receivables').order_by('number'):
                    saved_installments.append({
                        'number': installment.number,
                        'due_date': installment.due_date.strftime('%Y-%m-%d')
                        if installment.due_date else '',
                        'receivables': [
                            {
                                'role_key': receivable.role_key,
                                'role_display_name': receivable.role_display_name,
                                'recipient_name': receivable.recipient_name,
                                'value': str(receivable.value),
                            }
                            for receivable in installment.receivables.all()
                        ],
                    })
            except Context.DoesNotExist:
                pass

        # Fallback: se não há tabela explicitamente selecionada na venda,
        # usar a default do empreendimento (se existir).
        if selected_table_id is None and default_table is not None:
            selected_table_id = default_table.pk

        return JsonResponse({
            'roles': roles,
            'sale_roles': sale_roles,
            'tables': tables,
            'selected_table_id': selected_table_id,
            'empreendimento': empreendimento_name,
            'has_default_table': default_table is not None,
            'installments': saved_installments,
        })

    except Exception as e:
        return JsonResponse({
            'error': str(e),
            'roles': [],
            'sale_roles': [],
            'has_default_table': False
        }, status=500)

@login_required(login_url='/login/')
# @group_required(["centrais", "clientes", "vendas", "operadores"])
def settings_central__reservations(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/blog/')

	if user_role == "centrais":
		reservations = Reservation.objects.select_related("unit", "lead").filter(
			lead__central=user.central,
		).order_by("-created_date")
	elif user_role == "clientes":
		reservations = Reservation.objects.select_related("unit", "lead").filter(
			lead__central=user.central, lead__company=user.company,
		).order_by("-created_date")
	else:
		reservations = Reservation.objects.select_related("unit", "lead").filter(
			lead__central=user.central, lead__responsible=user,
		).order_by("-created_date")

	if request.method == "POST" and request.POST.get("status"):
		status = request.POST.get("status")
		if status not in {"approved", "rejected", "exclude"}:
			return HttpResponseBadRequest("Status de reserva inválido.")
		reservation = get_object_or_404(reservations, pk=request.POST.get("reservation"))
		
		if status == "approved":
			reservation.status = status
			ContextHistory(lead=reservation.lead, field='Responsavel', change="Reserva Aprovada", responsible=user.first_name).save()
			reservation.save()
		else:
			from salesmanagement.views import _detach_reservation_from_credit_analyses
			_detach_reservation_from_credit_analyses(reservation)
			lead = reservation.lead
			reservation.delete()
			reason = request.POST.get('rejectReason', '').strip()
			change = f"Reserva rejeitada por: {reason}" if status == "rejected" and reason else "Reserva excluída"
			ContextHistory(lead=lead, field='Responsavel', change=change, responsible=user.first_name).save()

		return redirect("/settings/central/reservations/")

	if request.GET.get('lead_name'):
		reservations = reservations.filter(lead__name__icontains=request.GET.get('lead_name'))
	
	if request.GET.get('number'):
		reservations = reservations.filter(unit__number=str(request.GET.get('number')))
	
	if request.GET.get('empreendimento'):
		reservations = reservations.filter(unit__empreendimento__name__icontains=request.GET.get('broker'))
	
	if request.GET.get('unit_status'):
		unit_status = request.GET.get('unit_status')
		if unit_status != "pre-approved":
			reservations = reservations.filter(unit__status__in=["reservada", "vendida", "desativada"]).filter(status=request.GET.get('unit_status'))
		else:
			new_reservations = []
			for r in reservations:
				if Reservation.objects.filter(unit=r.unit).filter(unit__status="ativa").exists():
					new_reservations.append(r)
			reservations = new_reservations
	# if request.GET.get('created_date'):
	# 	date = datetime.strptime(request.GET.get('created_date'), "%d/%m/%Y")
	# 	analysis = analysis.filter(created_date__gte=date.date(), created_date__lt=date.date()+timedelta(days=1))

	return render(request, 'pages/salesmanagement/empreendimentos/reservations.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"reservations": reservations
	})

@login_required(login_url='/login/')
@group_required(["centrais", "clientes", "vendas", "operadores"])
def settings_central__proposal(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/blog/')

	if user_role == "centrais":
		proposals = Proposal.objects.select_related("reservation").filter(reservation__lead__central=user.central).order_by("-created_date")
	elif user_role == "clientes":
		proposals = Proposal.objects.select_related("reservation").filter(reservation__lead__central=user.central, reservation__lead__company=user.company).order_by("-created_date")
	else:
		proposals = Proposal.objects.select_related("reservation").filter(reservation__lead__central=user.central, reservation__lead__responsible=user).order_by("-created_date")

	
	return render(request, 'pages/salesmanagement/proposal/proposals.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"proposals": proposals,
	})

@login_required(login_url='/login/')
@group_required(["centrais", "clientes"])
def settings_central__proposal_simulation(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules and user_role in ["centrais", "clientes"]:
		return HttpResponseRedirect('/blog/')

	if user_role == "centrais":
		proposals_simulations = ProposalSimulation.objects.select_related("reservation").filter(reservation__lead__central=user.central).order_by("-created_date")
	if user_role == "clientes":
		proposals_simulations = ProposalSimulation.objects.select_related("reservation").filter(reservation__lead__central=user.central, reservation__lead__company=user.company).order_by("-created_date")

	if request.GET.get('initial_created_date') and request.GET.get('final_created_date'):		
		initial_date = datetime.strptime(request.GET.get('initial_created_date'), "%d/%m/%Y")
		final_created_date = datetime.strptime(request.GET.get('final_created_date'), "%d/%m/%Y")
		
		proposals_simulations = proposals_simulations.filter(created_date__range=(initial_date, final_created_date))

	return render(request, 'pages/salesmanagement/proposal/simulations.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"proposals": proposals_simulations,
	})

@login_required(login_url='/login/')
@group_required(["centrais", "clientes", "vendas", "operadores"])
def settings_central__proposal_details(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/auth/logout/')
	
	proposals = Proposal.objects.select_related("reservation", "reservation__lead")
	if user_role == "centrais":
		proposals = proposals.filter(reservation__lead__central=user.central)
	elif user_role == "clientes":
		proposals = proposals.filter(
			reservation__lead__central=user.central,
			reservation__lead__company=user.company,
		)
	else:
		proposals = proposals.filter(
			reservation__lead__central=user.central,
			reservation__lead__responsible=user,
		)
	proposal = get_object_or_404(proposals, id=id)
	proposal_values = ProposalValues.objects.filter(proposal=proposal).order_by('payment_type', 'payment_date')
	
	# Get credit analysis - try to find one that includes the proposal's reservation
	credit_analysis = DocumentationAnalysis.objects.filter(reservations=proposal.reservation).first()
	
	# If not found, try the legacy field for backward compatibility
	if not credit_analysis:
		credit_analysis = DocumentationAnalysis.objects.filter(reservation=proposal.reservation).last()
	
	# Get all reservations from the credit analysis if it exists
	reservations = []
	if credit_analysis:
		reservations = credit_analysis.reservations.all()
	
	if request.method == "POST" and request.POST.get("action") == "approve":
		if user_role == "operadores":
			return HttpResponseForbidden()
		proposal.status = "approved"
		proposal.save()

		# Marca a unidade como VENDIDA ao aprovar a proposta
		with transaction.atomic():
			unit = Unit.objects.select_for_update().get(pk=proposal.reservation.unit.pk)
			unit.status = "vendida"
			unit.save(update_fields=["status"])

		ContextHistory(lead=proposal.reservation.lead, field='Responsavel', change=f"Proposta Aprovada - Unidade {unit.name} marcada como VENDIDA", responsible=user.first_name).save()

		return redirect(f"/settings/central/proposals/{proposal.id}")

	if request.POST and user_role != "operadores":
		registro = request.POST.get("registro", None)
		custos_banco = request.POST.get("custos_banco", None)
		outros = replace_mask_money(request.POST.get("outros", None))
		valor_total_venda = replace_mask_money(request.POST.get("valor_total_venda", None))
		valor_total_comissao = replace_mask_money(request.POST.get("valor_total_comissao", None))
		observations = request.POST.get("observations", None)
		valor_avaliacao = replace_mask_money(request.POST.get("valor_avaliacao", None))

		proposal.registro = registro
		proposal.custos_banco = custos_banco
		proposal.outros = outros
		proposal.valor_total_venda = valor_total_venda
		proposal.valor_total_comissao = valor_total_comissao
		proposal.observations = observations
		proposal.valor_avaliacao = valor_avaliacao
		proposal.pdf = "loading"

		proposal.save()

		generate_proposal_pdf.delay(proposal.id)
		
		ContextHistory(lead=proposal.reservation.lead, field='Responsavel', change=f"Proposta alterada valores", responsible=user.first_name).save()

	
	return render(request, 'pages/salesmanagement/proposal/proposal_details.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"proposal": proposal,
		"proposal_values": proposal_values,
		"credit_analysis": credit_analysis,
		"reservations": reservations
	})


@login_required(login_url='/login/')
def export_csv(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	if user_role == 'recepcionistas':
		return HttpResponseForbidden()
	range_from = request.GET.get('from', '') + " 00:01"
	range_to = request.GET.get('to', '') + " 23:59"
	company = request.GET.get('companies', None)
	email = request.GET.get('email', '')
	schedule = request.GET.get('schedule', '')		
	filterType = request.GET.get('filterType', '')		

	q = None
	if schedule:
		q = request.GET.getlist('q', None)

	c = json.dumps({ 
		"user": str(user.pk),
		"email": email,
		"range_from": range_from,
		"range_to": range_to,
		"company": company,
		"schedule": schedule,
		"isOperator": user_role == "operadores",
		"q": q,
		"filterType": filterType
	})
	
	if schedule:
		export_schedule.delay(c)
	else:
		export_reports.delay(c)

	return JsonResponse(True, safe=False)

#################### SCHEDULES ####################
SCHEDULE_GRAY = "#9ca3af"

SCHEDULE_TEXT_COLORS = {
	SCHEDULE_GRAY: "#1f2937",
	"#FAD02C": "#3f2d00",
}

MONTH_NAMES_PT = (
	"",
	"Janeiro",
	"Fevereiro",
	"Março",
	"Abril",
	"Maio",
	"Junho",
	"Julho",
	"Agosto",
	"Setembro",
	"Outubro",
	"Novembro",
	"Dezembro",
)


def is_completed_visit(schedule):
	return schedule.outcome == ScheduleOutcome.COMPLETED or (
		schedule.schedule_type == "common"
		and schedule.outcome == ScheduleOutcome.UNKNOWN
		and schedule.finished
	)


def check_schedule_type(schedule):
	if schedule.schedule_type in VISIT_TYPES:
		if is_completed_visit(schedule):
			first_id = getattr(schedule, "first_completed_id", None) or schedule.pk
			return "#2CBD67" if first_id == schedule.pk else "#EC4899"
		if schedule.is_history or schedule.outcome in (
			ScheduleOutcome.NO_SHOW, ScheduleOutcome.CANCELLED,
		):
			return SCHEDULE_GRAY
		if schedule.schedule_type == "netiv_ia":
			return "#9333EA"
		return "rgb(16, 129, 160)"
	if schedule.is_history:
		return SCHEDULE_GRAY
	if schedule.schedule_type == "return_call":
		return "#FF6D01"
	if schedule.schedule_type == "marked_signature":
		return "#FAD02C"
	return "rgb(16, 129, 160)"


def _schedule_scope_querysets(user, user_role, query_filter):
	clean_filter = [int(v) for v in query_filter if str(v).isdecimal()]
	schedule_query = LeadSchedule.objects.select_related(
		'lead', 'lead__condition', 'lead__responsible',
	)
	if user_role in {"clientes", "recepcionistas"}:
		schedule_query = schedule_query.filter(
			central=user.central,
			company=user.company,
		)
		important_dates = ImportantDate.objects.filter(
			Q(company=user.company)
			| Q(company__isnull=True, central=user.central)
			| Q(central__isnull=True)
		)
		if clean_filter:
			operators = User.objects.filter(
				pk__in=clean_filter,
				central=user.central,
				company=user.company,
				groups__name='operadores',
				is_active=True,
			)
			schedule_query = schedule_query.filter(
				lead__responsible__in=operators,
			)
	elif user_role == "centrais":
		schedule_query = schedule_query.filter(central=user.central)
		important_dates = ImportantDate.objects.filter(
			Q(central=user.central) | Q(central__isnull=True),
		)
		if clean_filter:
			schedule_query = schedule_query.filter(
				company_id__in=Company.objects.filter(
					central=user.central,
					pk__in=clean_filter,
				).values('pk'),
			)
	else:
		schedule_query = schedule_query.filter(
			lead__responsible=user,
			archived_at__isnull=True,
		)
		important_dates = ImportantDate.objects.filter(
			Q(company=user.company)
			| Q(central__isnull=True)
			| Q(company__isnull=True),
		)
	return schedule_query, important_dates


def _schedule_month_summary(schedule_query, year, month):
	month_start = datetime(year, month, 1)
	month_end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
	effective_q = (
		Q(outcome=ScheduleOutcome.COMPLETED)
		| Q(schedule_type="common", outcome=ScheduleOutcome.UNKNOWN, finished=True)
	)
	counts = schedule_query.filter(
		publish_at__isnull=False,
		publish_at__gte=month_start,
		publish_at__lt=month_end,
	).aggregate(
		total=Count('pk'),
		effective=Count('pk', filter=effective_q),
	)
	total = counts['total'] or 0
	effective = counts['effective'] or 0
	rate = round((effective / total) * 100) if total else 0
	ring_offset = f"{138.23 * (1 - rate / 100):.2f}"
	return {
		'year': year,
		'month': month,
		'month_key': f"{year:04d}-{month:02d}",
		'month_label': f"{MONTH_NAMES_PT[month]} de {year}",
		'total': total,
		'effective': effective,
		'rate': rate,
		'ring_offset': ring_offset,
	}


@login_required(login_url='/login/')
def schedule(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if request.GET.get("getMonthSummary"):
		raw_month = request.GET.get("month", "")
		try:
			parsed = datetime.strptime(raw_month, "%Y-%m")
		except ValueError:
			return HttpResponseBadRequest("Informe o mês no formato AAAA-MM.")
		schedule_query, _ = _schedule_scope_querysets(
			user, user_role, request.GET.getlist('q', []),
		)
		return JsonResponse(
			_schedule_month_summary(schedule_query, parsed.year, parsed.month),
		)

	if request.GET.get("getPosts"):
		query_filter = request.GET.getlist('q', [])
		visible_range = {}
		try:
			if request.GET.get('start') and request.GET.get('end'):
				visible_range = {
					'publish_at__gte': datetime.strptime(request.GET['start'][:10], '%Y-%m-%d'),
					'publish_at__lt': datetime.strptime(request.GET['end'][:10], '%Y-%m-%d'),
				}
		except ValueError:
			visible_range = {}

		schedule_query, important_dates = _schedule_scope_querysets(
			user, user_role, query_filter,
		)

		first_completed = LeadSchedule.objects.filter(
			lead=OuterRef("lead"), schedule_type__in=VISIT_TYPES,
		).filter(
			Q(outcome=ScheduleOutcome.COMPLETED)
			| Q(schedule_type="common", outcome=ScheduleOutcome.UNKNOWN, finished=True)
		).order_by("publish_at", "pk").values("pk")[:1]
		schedule_query = schedule_query.annotate(first_completed_id=Subquery(first_completed))

		schedule = schedule_query.filter(publish_at__isnull=False, **visible_range).order_by(
			'lead__responsible', 'publish_at', 'pk',
		)
		sch = []
		for item in schedule:
			snapshot = item.ticket_snapshot or {}
			full_name = (
				snapshot.get('lead_name') if item.is_history else item.lead.name
			) or 'Lead'
			start = (
				snapshot.get('publish_at') or item.publish_at
				if item.is_history else item.publish_at
			)
			start_str = str(start)
			date_key = (
				start.strftime('%Y-%m-%d')
				if isinstance(start, datetime) else start_str[:10]
			)
			color = check_schedule_type(item)
			sch.append({
				"title": full_name.split()[0],
				"fullTitle": full_name,
				"start": start_str,
				"end": start_str,
				"dateKey": date_key,
				"isSchedule": True,
				"isEffective": is_completed_visit(item),
				"url": f"/schedules/{item.pk}/",
				"color": color,
				"textColor": SCHEDULE_TEXT_COLORS.get(color, "#ffffff"),
				"editable": False,
				"className": (
					"schedule-history"
					if item.is_history and color == SCHEDULE_GRAY
					else "schedule-active"
				),
			})

		important_dates = important_dates.filter(**visible_range)
		for i in important_dates:
			sch.append({
				"title": i.name,
				"start": str(i.publish_at),
				"end": str(i.publish_at),
				"isSchedule": False,
				"isEffective": False,
				"url": "",
				"color": "#00186C"
			})

		 
		return HttpResponse(json.dumps(sch), content_type='application/json')

	now = date_now()
	last_month = now - timedelta(days=30)
	
	raw_range_from = request.GET.get('from', '')
	raw_range_to = request.GET.get('to', '')
	range_from = raw_range_from
	range_to = raw_range_to

	if range_from and range_to:
		range_from = range_from + " 00:01"
		range_to = range_to + " 23:59"
		try:
			range_from = datetime.strptime(range_from, "%d/%m/%Y %H:%M")
			range_to = datetime.strptime(range_to, "%d/%m/%Y %H:%M")
		except ValueError:
			return HttpResponseBadRequest("Informe as datas no formato dd/mm/aaaa.")
	else:
		range_from = last_month - timedelta(days=400)
		range_to = now + timedelta(days=1)

	filter_options = (
		Company.objects.filter(central=user.central, active=True).order_by('name')
		if user_role == "centrais"
		else User.getUsers_by_companie(user)
	)
	selected_filter_ids = []
	filter_scope = (
		Company.objects.filter(central=user.central)
		if user_role == "centrais"
		else User.objects.filter(
			central=user.central,
			company=user.company,
			groups__name='operadores',
			is_active=True,
		)
	)
	for value in request.GET.getlist('q'):
		if value.isdecimal() and filter_scope.filter(pk=int(value)).exists():
			selected_filter_ids.append(int(value))

	active_month_date = range_from if (raw_range_from and raw_range_to) else now
	summary_qs, _ = _schedule_scope_querysets(
		user, user_role, [str(pk) for pk in selected_filter_ids],
	)
	month_summary = _schedule_month_summary(
		summary_qs, active_month_date.year, active_month_date.month,
	)
	summary_params = [('getMonthSummary', 'true')]
	for filter_id in selected_filter_ids:
		summary_params.append(('q', str(filter_id)))
	month_summary_url = f"/schedules/?{urlencode(summary_params)}"

	today_schedules = []
	if user_role == "recepcionistas":
		current_moment = timezone.now()
		today_qs = (
			LeadSchedule.objects.active()
			.select_related('lead', 'lead__condition', 'lead__responsible', 'company')
			.filter(
				central=user.central,
				company=user.company,
				publish_at__isnull=False,
				publish_at__date=now.date(),
			)
			.order_by('publish_at', 'pk')
		)
		if selected_filter_ids:
			today_qs = today_qs.filter(lead__responsible_id__in=selected_filter_ids)

		today_items = list(today_qs)
		revisions = dict(
			VisitBookingCredit.objects.filter(
				lead_id__in=[item.lead_id for item in today_items],
			).values_list('lead_id', 'revision')
		)
		for item in today_items:
			today_schedules.append({
				'schedule': item,
				'ticket': schedule_ticket(item),
				'can_mark_outcome': item.publish_at <= current_moment,
				'booking_revision': revisions.get(item.lead_id, 0),
			})

	return render(request, 'pages/schedule.html', {
		"user": user,
		'user_role': user_role,
		"menu": 2,
		"range_from": range_from,
		"range_to": range_to,
		"filter": filter_options,
		"selected_filter_ids": selected_filter_ids,
		"calendar_url": f"/schedules/?getPosts=true&{request.GET.urlencode()}",
		"month_summary_url": month_summary_url,
		"month_summary": month_summary,
		"can_export_schedule": user_role in {"clientes", "centrais"},
		"today_schedules": today_schedules,
	})


@login_required(login_url='/login/')
def notifications(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	notifications = Notifications.objects.filter(Q(central=user.central, user__isnull=True) | Q(company=user.company, user__isnull=True) | Q(user=user)).filter(read=False).order_by('-created_date')

	return render(request, 'pages/notifications/notifications.html', {
		"user": user,
		'user_role': user_role,
		"menu": 2,
		"notifications": notifications
	})


@login_required(login_url='/login/')
def notification_details(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	notifications = Notifications.objects.get(id=id)

	notifications.read = True
	notifications.save()

	if notifications.not_type == "return_call" or notifications.not_type == "new_proposal" or notifications.not_type == "normal_link":
		return redirect(notifications.link)

	return render(request, 'pages/notifications/notifications.html', {
		"user": user,
		'user_role': user_role,
		"menu": 2,
		"notifications": notifications
	})

@login_required(login_url='/login/')
def schedule_details(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if user_role in {"clientes", "recepcionistas"}:
		schedule_query = Q(central=user.central, company=user.company)
	elif user_role == "centrais":
		schedule_query = Q(central=user.central)
	else:
		schedule_query = Q(lead__responsible=user)
	schedule = get_object_or_404(
		LeadSchedule.objects.select_related(
			"lead", "lead__condition", "lead__responsible", "company",
		),
		Q(pk=id) & schedule_query,
	)
	is_history = schedule.is_history
	can_edit_schedule = not is_history
	can_delete_schedule = can_edit_schedule and user_role != "recepcionistas"
	can_mark_outcome = (
		can_edit_schedule
		and schedule.publish_at is not None
		and schedule.publish_at <= now()
	)

	if request.method == 'POST':
		if is_history:
			return HttpResponse('Agendamentos históricos são somente leitura.', status=409)
		action = request.POST.get('action')
		if action == 'delete':
			if not can_delete_schedule:
				return HttpResponseForbidden()
			try:
				revision = int(request.POST.get('booking_revision', ''))
			except (TypeError, ValueError):
				return HttpResponseBadRequest('Revisão da agenda inválida.')
			try:
				save_schedule(
					lead_id=schedule.lead_id,
					schedule_id=schedule.pk,
					actor=user,
					source='crm',
					operation_id=request.POST.get('booking_operation_id') or generate_uuid(),
					expected_revision=revision,
					values={},
					booking_action=False,
					delete=True,
				)
			except BookingConflict as exc:
				return HttpResponse(str(exc), status=409)
			return redirect('/schedules/')

		if action == 'outcome':
			finished_values = request.POST.getlist('finished')
			if not can_mark_outcome or len(finished_values) != 1:
				return HttpResponseBadRequest('Selecione Sim ou Não após o horário da visita.')
			if finished_values[0] not in {'sim', 'nao'}:
				return HttpResponseBadRequest('Resultado de visita inválido.')
			outcome = (
				'completed' if finished_values[0] == 'sim' else 'no_show'
			)
			try:
				revision = int(request.POST.get('booking_revision', ''))
				save_schedule(
					lead_id=schedule.lead_id,
					schedule_id=schedule.pk,
					actor=user,
					source='crm',
					operation_id=request.POST.get('booking_operation_id') or generate_uuid(),
					expected_revision=revision,
					values={'outcome': outcome},
					booking_action=False,
				)
			except (TypeError, ValueError):
				return HttpResponseBadRequest('Revisão da agenda inválida.')
			except BookingConflict as exc:
				return HttpResponse(str(exc), status=409)
			except ValidationError as exc:
				return HttpResponse(str(exc), status=400)
			next_url = request.POST.get('next', '')
			if next_url == '/schedules/':
				return redirect('/schedules/')
			return redirect(f'/schedules/{schedule.pk}/')

		if action == 'reschedule':
			try:
				publish_at = datetime.strptime(
					request.POST.get('date') or '',
					"%d/%m/%Y %H:%M",
				)
				revision = int(request.POST.get('booking_revision', ''))
			except (TypeError, ValueError):
				return HttpResponseBadRequest('Informe uma data válida no formato dd/mm/aaaa hh:mm.')
			try:
				next_schedule, _, _, _ = save_schedule(
					lead_id=schedule.lead_id,
					schedule_id=schedule.pk,
					actor=user,
					source='crm',
					operation_id=request.POST.get('booking_operation_id') or generate_uuid(),
					expected_revision=revision,
					values={'publish_at': publish_at},
				)
			except BookingConflict as exc:
				return HttpResponse(str(exc), status=409)
			except ValidationError as exc:
				return HttpResponse(str(exc), status=400)
			return redirect(f'/schedules/{next_schedule.pk}/')

		return HttpResponseBadRequest('Ação de agenda inválida.')

	replacement_schedule = (
		getattr(schedule, 'next_schedule', None)
		if is_history else None
	)
	return render(request, 'pages/schedule_details.html', {
		'menu':2,
		'user':user,
		'user_role': user_role,
		'schedule':schedule,
		'ticket': schedule_ticket(schedule),
		'is_history': is_history,
		'can_edit_schedule': can_edit_schedule,
		'can_mark_outcome': can_mark_outcome,
		'can_delete_schedule': can_delete_schedule,
		'can_open_lead': True,
		'replacement_schedule': replacement_schedule,
		'booking_revision': VisitBookingCredit.objects.filter(lead_id=schedule.lead_id).values_list('revision', flat=True).first() or 0,
		'booking_operation_id': generate_uuid(),
		'now': now()
	})


def history_context(context, request, responsible):
	if request.get('responsible'):
		if responsible.is_central:
			company = Company.objects.get(pk=request.get('responsible'))
			if not context.company:
				ContextHistory(lead=context, field='Responsavel', change='Adicionou: ' + company.name + ' como responsavel', responsible=responsible.first_name).save()
			elif context.company and str(context.company.pk) != str(request.get('responsible')):
				ContextHistory(lead=context, field='Responsavel', change='Tranferiu para: ' + company.name, responsible=responsible.first_name).save()				
		else:
			user = User.objects.get(pk=request.get('responsible'))
			if not context.responsible:
				ContextHistory(lead=context, field='Responsavel', change='Adicionou: ' + user.first_name + ' como responsavel', responsible=responsible.first_name).save()
			elif context.responsible and str(context.responsible.pk) != str(request.get('responsible')):
				ContextHistory(lead=context, field='Responsavel', change='Tranferiu para: ' + user.first_name, responsible=responsible.first_name).save()

	if request.get('comments'):
		ContextHistory(lead=context, field='Obs.', change='Adicionou: ' + request.get('comments'), responsible=responsible.first_name).save()
	
	if request.get('category'):
		condition = Condition.objects.get(pk=request.get('category')) if request.get('category') else None
		if not context.condition:
			ContextHistory(lead=context, field='Status', change='Adicionou: ' + condition.name, responsible=responsible.first_name).save()
		elif context.condition and str(context.condition.pk) != str(request.get('category')):
			ContextHistory(lead=context, field='Status', change=condition.name, responsible=responsible.first_name).save()
	
	if request.get('date'):
		date = datetime.strptime(request.get('date'), "%d/%m/%Y %H:%M")
		new_schedule_date = date.strftime("%d/%m/%Y %H:%M")

		schedule = LeadSchedule.get_schedule_by_lead(context)
		if schedule:
			old_schedule_date = schedule.publish_at.strftime("%d/%m/%Y %H:%M")
			if old_schedule_date != new_schedule_date:
				title = "Reagendou: " + str(new_schedule_date)
				ContextHistory(lead=context, field='Agendamento: ', change=title, responsible=responsible).save()
		else:
			ContextHistory(lead=context, field='Agendamento', change='Adicionou um agendamento: ' + str(new_schedule_date), responsible=responsible).save()

#################### WEBHOOKS ####################
@csrf_exempt
@require_http_methods(['POST'])
def forms_webook(request):
	if request.method == 'POST':
		process_website_lead.delay(request.body.decode("utf-8"))
	return HttpResponse(status=200)

@csrf_exempt
@require_http_methods(['POST', 'GET'])
def facebookads_webhook(request):
	if request.method == 'POST':
		# Verifica assinatura HMAC-SHA256 enviada pela Meta
		signature_header = request.headers.get("X-Hub-Signature-256", "")
		app_secret = os.environ.get("FB_APPSECRET", "")
		if app_secret:
			import hmac as _hmac
			import hashlib as _hashlib
			expected = "sha256=" + _hmac.new(
				app_secret.encode(), request.body, _hashlib.sha256
			).hexdigest()
			if not _hmac.compare_digest(expected, signature_header):
				return HttpResponse(status=403)

		webhook = json.loads(request.body.decode("utf-8"))
		webhook = webhook['entry'][0]['changes'][0]['field']

		if webhook == 'leadgen':
			process_fb_ads_leads.delay(request.body.decode("utf-8"))
		return HttpResponse(status=200)
	else:
		if request.GET.get('hub.verify_token') == os.environ.get('FB_VERIFY_TOKEN', ''):
			return HttpResponse(request.GET['hub.challenge'])
		return HttpResponse(status=400)


@csrf_exempt
@require_http_methods(['POST', 'GET'])
def whatsapp_atom_webhook(request):
	if request.method == 'POST':
		webhook = json.loads(request.body.decode("utf-8"))
		
		if webhook["event"] == "message":
			process_whatsapp_atom_message.delay(webhook)

		return HttpResponse(status=200)
	else:
		if request.GET.get('hub.verify_token') == os.environ.get('FB_VERIFY_TOKEN', ''):
			return HttpResponse(request.GET['hub.challenge'])
		return HttpResponse(status=400)


@csrf_exempt
@require_http_methods(['POST'])
def applestore_subcription(request):
	return HttpResponse(status=200)

def try_to_decode_base64_hash(str_hash):
    try:
        return b64decode(str_hash).decode('utf-8')
    except Exception:
        return None




@login_required(login_url='/login/')
@require_http_methods(['POST'])
def lead_transfer(request):
	user = User.objects.select_related("central", "company").get(pk=request.user.pk)
	user_role = user.role
	contexts = request.POST.getlist('contexts[]')
	
	try:
		contexts.remove('on')
	except:
		pass
	
	if request.POST.get("type") == "transferAll":
		userTransfer = request.POST.getlist('users[]')
		if user_role == "centrais":
			dist = ProvisionalDistribution(central=user.central)
			dist.save()

			for u in userTransfer:
				target_company = Company.objects.get(pk=u)
				dist.base_companies.add(target_company)
				dist.companies.add(target_company)
		else:
			if "gestor" in userTransfer:
				from distributions.strategic import manual_transfer_context_to_pool
				try:
					for c in contexts:
						manual_transfer_context_to_pool(
							c, user, expected_company_id=user.company_id,
						)
				except DistributionBusy:
					return JsonResponse(
						{'error': 'A operação não foi concluída. Aguarde e tente novamente.'},
						status=503,
					)
				return JsonResponse(True, safe=False)

			dist = ProvisionalDistribution(central=user.central, company=user.company)
			dist.save()
			
			for u in userTransfer:
				target_user = User.objects.get(pk=u)
				dist.base_users.add(target_user)
				dist.users.add(target_user)
			
		try:
			provisional_distribution(contexts, dist, user_role, performed_by=user)
		except DistributionBusy:
			return JsonResponse(
				{'error': 'A operação não foi concluída. Aguarde e tente novamente.'},
				status=503,
			)
		
	else:
		for c in contexts:
			if user_role == "centrais":
				queryset = Context.objects.filter(central=user.central, pk=c)
			else:
				queryset = Context.objects.filter(central=user.central, company=user.company, pk=c)
			delete_leads_with_log(queryset, user, 'bulk')

	return JsonResponse(True, safe=False)
				
########################################################################
#################### INTERNAL API (JSON RESPONSE) ######################
@csrf_exempt
@login_required(login_url='/login/')
@require_http_methods(['GET', 'POST'])
def companies_api(request):
	actor = User.getUser_by_id(request.user.pk)
	user = actor

	if request.method == "GET":
		if request.GET.get('pk'):
			user = User.objects.filter(
				central=actor.central,
				company=actor.company,
				pk=request.GET.get('pk'),
			).first()
			if user is None:
				return HttpResponseForbidden()
			return JsonResponse({
				"pk": user.pk,
				"name": user.first_name,
				"email": user.username,
				"phone": user.phone,
				"full_name": user.full_name,
			}, safe=False)
	
	if request.method == "POST":
		if request.POST.get('create_team'):
			if actor.role not in {"clientes", "centrais"}:
				return HttpResponseForbidden()
			Company(central=user.central, name=request.POST.get('name'), active=True, max_user=200, max_date_plan=None).save()

		elif request.POST.get('create_central_user'):
			if actor.role != "centrais":
				return HttpResponseForbidden()
			name = request.POST.get('name')
			email = request.POST.get('email')
			phone = request.POST.get('phone', None)
			full_name = request.POST.get('full_name', None)
			role = request.POST.get('role')
			if role == 'recepcionistas':
				return HttpResponseForbidden()
			if not role:
				return redirect(f"{request.META.get('HTTP_REFERER', '/settings/central/teams/')}?err=true&missing_permission=true")
			permission = Group.objects.filter(name=role).first()
			if not permission:
				return redirect(f"{request.META.get('HTTP_REFERER', '/settings/central/teams/')}?err=true&invalid_permission=true")

			user_exist = User.objects.filter(username=email).exists()
			if not user_exist:
				token = generate_uuid()
				user = User(central=user.central, first_name=name[:20], phone=phone, full_name=full_name, username=email, password=generate_uuid(), activate_token=token, is_active=False)
				user.save()
				user.groups.add(permission)
				
				active_user_mail.delay(user.username, token, user.central.type)

		elif request.POST.get('create_user'):
			if actor.role not in {"clientes", "centrais"}:
				return HttpResponseForbidden()
			email = request.POST.get('email')
			phone = request.POST.get('phone', None)
			full_name = request.POST.get('full_name', None)
			name = (full_name or "").split(" ")[0]
			role = request.POST.get('role')
			if role not in {"clientes", "operadores", "recepcionistas"}:
				return HttpResponseForbidden()
			if not role:
				return redirect(f"{request.META.get('HTTP_REFERER', '/settings/')}?err=true&missing_permission=true")
			permission = Group.objects.filter(name=role).first()
			if not permission:
				return redirect(f"{request.META.get('HTTP_REFERER', '/settings/')}?err=true&invalid_permission=true")
			company = Company.objects.filter(
				pk=request.POST.get('company'),
				central=actor.central,
			).first()
			if not company or (
				actor.role == "clientes" and company.pk != actor.company_id
			):
				return HttpResponseForbidden()

			if user.is_proxia_user and company.total_user_company >= company.max_user:
				return redirect('/settings/?err=true&max_user=true')
			if not user.is_proxia_user and user.central.total_user_central >= user.central.max_user:
				return redirect(f"{request.META.get('HTTP_REFERER')}?err=true&max_user=true")

			users = User.objects.filter(username=email).exists()
			if not users:
				token = generate_uuid()
				user = User(central=user.central, company=company, phone=phone, first_name=name[:20], full_name=full_name, username=email, password=generate_uuid(), activate_token=token, is_active=False)
				user.save()
				user.groups.add(permission)
				
				active_user_mail.delay(user.username, token, user.central.type)
				cache.delete(f"users.companie.{company.pk}")

		elif request.POST.get("resend_mail"):
			user_query = User.objects.filter(
				central=actor.central,
				pk=request.POST.get('pk'),
			)
			if actor.role == 'clientes':
				user_query = user_query.filter(company=actor.company)
			user = user_query.first()
			if user is None or actor.role not in {"clientes", "centrais"}:
				return HttpResponseForbidden()
			user.activate_token = generate_uuid() if not user.activate_token else user.activate_token
			user.save()

			active_user_mail.delay(user.username, user.activate_token, user.central.type)

			return JsonResponse(True, safe=False)
		
		elif request.POST.get("edit_user"):
			if actor.role not in {"clientes", "centrais"}:
				return HttpResponseForbidden()
			try:
				with transaction.atomic():
					target_query = User.objects.filter(
						central=actor.central,
						pk=request.POST.get('editUser'),
					)
					if actor.role == 'clientes':
						target_query = target_query.filter(company=actor.company)
					target = target_query.select_for_update().first()
					if target is None:
						return HttpResponseForbidden()

					is_receptionist = target.groups.filter(
						name='recepcionistas',
					).exists()
					requested_role = request.POST.get('role')
					if is_receptionist and requested_role not in (None, '', 'recepcionistas'):
						return HttpResponseForbidden()

					phone = request.POST.get('phone')
					full_name = request.POST.get('full_name')
					company_id = request.POST.get('company')
					company = None
					if company_id:
						company_query = Company.objects.filter(
							pk=company_id,
							central=actor.central,
						)
						if actor.role == 'clientes':
							company_query = company_query.filter(pk=actor.company_id)
						company = company_query.first()
						if company is None:
							return HttpResponseForbidden()
						if (
							is_receptionist
							and company.pk != target.company_id
						):
							return HttpResponseForbidden()

					permission = None
					if requested_role:
						if requested_role not in {
							'clientes', 'operadores', 'recepcionistas',
						}:
							return HttpResponseForbidden()
						permission = Group.objects.filter(
							name=requested_role,
						).first()
						if permission is None:
							return HttpResponseForbidden()

					profile_changed = bool(
						permission
						and not target.groups.filter(pk=permission.pk).exists()
					)
					company_changed = bool(
						company and company.pk != target.company_id
					)
					if company_changed:
						target.company = company
					if phone:
						target.phone = phone
					if full_name:
						target.full_name = full_name
					if profile_changed:
						target.groups.clear()
						target.groups.add(permission)
					target.save()

					if profile_changed or company_changed:
						transaction.on_commit(
							lambda target_id=target.pk, actor_id=actor.pk:
							remove_user_leads.delay(target_id, actor_id)
						)
					if company_changed:
						cache.delete(f"users.companie.{company.pk}")
			except User.DoesNotExist:
				return HttpResponseForbidden()
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@csrf_exempt
@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_notifications(request):
	user = User.getUser_by_id(request.user.pk)

	notifications = Notifications.objects.filter(Q(central=user.central, user__isnull=True) | Q(company=user.company, user__isnull=True) | Q(user=user)).filter(read=False, publish_date__lte=timezone.now()).order_by('-created_date')

	nots = [{
		"pk": str(n.pk),
		"title": n.title,
		"description": n.description,
		"type": n.not_type,
		"link": n.link,
		"not_type": n.not_type
	} for n in notifications]
	return HttpResponse(json.dumps(nots), content_type='application/json')


@login_required(login_url='/login/')
@require_http_methods(['POST'])
def alerts_api(request):
	user = User.getUser_by_id(request.user.pk)
	lead = request.POST.get('lead')

	# Data vazia/inválida (modal salvo sem preencher) gerava 500 no strptime.
	try:
		date = datetime.strptime(request.POST.get('date') or '', "%d/%m/%Y %H:%M")
	except ValueError:
		return JsonResponse({'error': 'Informe a data e a hora do alerta (dd/mm/aaaa hh:mm).'}, status=400)

	schedule = LeadSchedule.objects.active().filter(lead__pk=lead).first()
	if schedule:
		lead_obj = schedule.lead
	else:
		lead_obj = Context.objects.get(pk=lead)

	alert_type = request.POST.get('alertType') or 'common'
	revision = VisitBookingCredit.objects.filter(
		lead_id=lead_obj.pk,
	).values_list('revision', flat=True).first() or 0
	try:
		schedule, _, _, _ = save_schedule(
			lead_id=lead_obj.pk,
			schedule_id=schedule.pk if schedule else None,
			create_new=schedule is None,
			actor=user,
			source='crm',
			operation_id=generate_uuid(),
			expected_revision=revision,
			values={
				'schedule_type': alert_type,
				'publish_at': date,
				'outcome': 'pending',
			},
			booking_action=alert_type in {"common", "netiv_ia"},
		)
	except BookingConflict as exc:
		return JsonResponse({'error': str(exc)}, status=409)
	except ValidationError as exc:
		return JsonResponse({'error': str(exc)}, status=400)
	
	if alert_type == "return_call":
		Notifications(central=user.central, company=user.company, user=schedule.lead.responsible, title="Retornar ligacão", description="Você tem um lead para retornar a ligação", link=f"/chat/{schedule.lead.pk}/", not_type="return_call", publish_date=date).save()

	return JsonResponse(True, safe=False)

@login_required(login_url='/login/')
@require_http_methods(['POST'])
@login_required(login_url='/login/')
@csrf_exempt
@require_http_methods(['POST'])
def create_sales(request):
	# DEBUG: Log dos dados recebidos
	import logging
	logger = logging.getLogger(__name__)
	logger.warning(f"create_sales chamado - POST data: {request.POST}")
	logger.warning(f"create_sales chamado - user: {request.user.username}")

	# BUG #7 CORRIGIDO: Validação de permissões B2B
	user = User.getUser_by_id(request.user.pk)
	logger.warning(f"Central type: {user.central.type}")
	if user.central.type != "b2b":
		return JsonResponse({'error': 'Acesso negado'}, status=403)
	
	# BUG #3 CORRIGIDO: Usar transação atômica
	from django.db import transaction
	
	try:
		with transaction.atomic():
			lead = Context.objects.get(central=user.central, pk=request.POST.get('lead'))
			
			# BUG #2 CORRIGIDO: Tratamento de exceção em conversão de data
			date_str = request.POST.get('date')
			if not date_str:
				return JsonResponse({'error': 'Data é obrigatória'}, status=400)
			
			try:
				lead.date_of_sale = datetime.strptime(date_str, "%d/%m/%Y %H:%M")
			except (ValueError, TypeError) as e:
				return JsonResponse({'error': f'Data inválida. Use o formato DD/MM/YYYY HH:MM'}, status=400)
			
			# BUG #8 CORRIGIDO: Validação de valor da venda
			price_str = request.POST.get('price', None)
			if price_str:
				try:
					lead.selling_price = replace_mask_money(price_str)
					if lead.selling_price is None or lead.selling_price <= 0:
						return JsonResponse({'error': 'Valor da venda deve ser maior que zero'}, status=400)
				except (ValueError, TypeError):
					return JsonResponse({'error': 'Valor inválido'}, status=400)
			else:
				lead.selling_price = None

			# Preencher enterprise automaticamente se vazio
			if not lead.enterprise:
				if lead.campaign:
					lead.enterprise = lead.campaign
				elif lead.source:
					lead.enterprise = lead.source

			# Snapshot dos dados do corretor que registrou a venda
			lead.sale_broker_name = lead.sale_broker_name or user.full_name

# ========== VINCULAR COM RESERVA EXISTENTE ==========
			# Verificar se o lead já tem reserva e vincular a venda
			try:
				from salesmanagement.models import Reservation
				existing_reservation = Reservation.objects.filter(lead=lead).first()
				
				# VALIDAÇÃO: Impedir venda sem reserva
				if not existing_reservation:
					return JsonResponse({'error': 'O lead não possui reserva vinculada. Crie uma reserva antes de registrar a venda.'}, status=400)
				
				if existing_reservation:
					# Opcional: atualizar status da reserva para refletir a venda
					if existing_reservation.status == 'in_progress':
						existing_reservation.status = 'approved'
						existing_reservation.approved_date = timezone.now()
						existing_reservation.save()
					
					# Preencher dados da unidade no lead se estiverem vazios
					if not lead.enterprise and existing_reservation.unit:
						lead.enterprise = existing_reservation.unit.empreendimento.name if existing_reservation.unit.empreendimento else 'Reserva Vinculada'
			except ImportError:
				# Se o app salesmanagement não estiver disponível, ignora o vínculo
				pass
			except Exception as e:
				# Log erro mas não impede a venda
				logger.warning(f"Erro ao vincular reserva: {e}")

			# ========== VINCULAR CONDITION "Comprou" E CRIAR HISTÓRICO ==========
			try:
				from chats.models import Condition, ContextHistory
				comprou_condition = Condition.objects.get(name="Comprou")
				lead.condition = comprou_condition
				lead.end_condition = comprou_condition
				
				# ========== ATUALIZAR STATUS DO ÍCONE ==========
				# Se data e valor estão preenchidos, muda status para '3' (ícone verde)
				if lead.date_of_sale and lead.selling_price and lead.selling_price > 0:
					lead.status = '3'  # Concluído (ícone verde)
				else:
					lead.status = '2'  # Em andamento (ícone amarelo)
				
				# Criar histórico da alteração
				ContextHistory(
					lead=lead,
					field='Status',
					change=f'Status alterado para: Comprou (Data: {date_str}, Valor: {price_str or "Não informado"})',
					responsible=user.first_name
				).save()
				
				logger.warning(f"Condition 'Comprou' vinculado ao lead {lead.pk} com status {lead.status}")
			except Condition.DoesNotExist:
				logger.warning("Condition 'Comprou' não encontrada no sistema")
			except Exception as e:
				logger.warning(f"Erro ao vincular condition 'Comprou': {e}")

			lead.save()
			return JsonResponse({'success': True}, safe=False)
			
	except Context.DoesNotExist:
		return JsonResponse({'error': 'Lead não encontrado'}, status=404)
	except Exception as e:
		return JsonResponse({'error': 'Erro ao salvar venda'}, status=500)
	
@login_required(login_url='/login/')
@require_http_methods(['POST'])
def set_user_workspace(request):
	user = User.getUser_by_id(request.user.pk)
	user.workspace = request.POST.get("space")
	user.save()

	WorkspaceHistory(central=user.central, company=user.company, user=user, workspace=request.POST.get("space"), created_date=timezone.now()).save()
	
	return JsonResponse(True, safe=False)
	
@login_required(login_url='/login/')
def training(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if request.method == "GET":
		if request.GET.get('pk'):
			user = User.objects.get(central=user.central, company=user.company, pk=request.GET.get('pk'))
			return JsonResponse({
				"pk": user.pk,
				"name": user.first_name,
				"email": user.username,
			}, safe=False)

	return render(request, 'pages/trainings/training.html', {
		"user": user,
		'user_role': user_role,
		"menu": 7,
	})

@login_required(login_url='/login/')
def training_details(request, type, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	training = cache.get(f"training.{str(id)}")
	if not training:
		training = Training.objects.select_related("module").get(pk=id)
		cache.set(f"training.{str(id)}", training, timeout=None)
	
	if request.GET.get("complete"):
		training.users_complete.add(user)
		cache.set(f"training.user.{user.pk}.complete.{str(id)}", True, timeout=None)
		return redirect(f"/training/{type}/{str(id)}/")

	materials = cache.get(f"training.materials.{str(training.pk)}")
	if not materials:
		materials = TrainingMaterials.objects.filter(training=training)
		cache.set(f"training.materials.{str(training.pk)}", materials, timeout=None)

	modules = []
	completed_trainings = 0
	total_trainings = Training.get_all_trainings().count()

	if type == "imob":
		modules_list = cache.get("training.modules.imob")
		if not modules_list:
			modules_list = Module.objects.filter(training_type="imob")
			cache.set("training.modules.imob", modules_list, timeout=None)
		
	if type == "broker":
		modules_list = cache.get("training.modules.broker")
		if not modules_list:
			modules_list = Module.objects.filter(training_type="broker")
			cache.set("training.modules.broker", modules_list, timeout=None)

	for m in modules_list:
		module = {
			"pk": m.pk,
			"order": m.order_module,
			"title": m.title,
			"trainings": []
		}
	
		training_list = cache.get(f"training.module.{str(m.pk)}")
		if not training_list:
			training_list = Training.objects.filter(module=m)
			if training_list:
				cache.set(f"training.module.{str(m.pk)}", training_list, timeout=None)

		for t in training_list:
			user_complete = False
			get_complete_user = cache.get(f"training.user.{user.pk}.complete.{str(t.pk)}")
			if get_complete_user != None:
				user_complete = True
				completed_trainings += 1

			module["trainings"].append({
				"pk": t.pk,
				"title": t.title,
				"complete": user_complete
			})
		
		modules.append(module)
		
	total = round((completed_trainings * 100) / total_trainings, 2)
	
	return render(request, 'pages/trainings/training_details.html', {
		"user": user,
		'user_role': user_role,
		"menu": 7,
		"modules": modules,
		"training": training,
		"materials": materials,
		"total": total,
		"training_complete": cache.get(f"training.user.{user.pk}.complete.{str(training.pk)}"),
		"type": type
	})


#### HOTMART ####
@csrf_exempt
@require_http_methods(['POST'])
def hotmart_webhook(request):
	payload = json.loads(json.dumps(parse_qs(request.body.decode("utf-8"))))
	if "hottok" in payload:
		email = payload["email"][0].lower()
		status = payload["status"][0]
		plan = "#1 - Plano Basico"
		name = str(payload["first_name"][0]).title()
		last_name = str(payload["last_name"][0]).title()

		if "name_subscription_plan" in payload:
			plan = payload["name_subscription_plan"][0]
			
		if "#" in plan:
			plan = plan.split("-")
			plan = plan[0].strip().replace("#", "")

		if status == "approved":
			print ("compra aprovada")
			token = generate_uuid()
			user = User.objects.filter(username=email).first()
			send_purchase_approved.delay(email)

			max_date = timezone.now() + timedelta(days=365)

			if not user:
				company_name = f"{name} {last_name}"
				
				central = Central.objects.get(name="PROXIA 2.0")
				company = Company(central=central, name=company_name, max_user=int(plan), max_date_plan=max_date, active=True, is_subscriber=True)
				company.save()
				
				user = User(central=central, company=company, first_name=name, username=email, password=generate_uuid())
				user.save()

				permission = Group.objects.get(name="clientes")
				user.groups.add(permission)
			else:
				user.company.max_date_plan = max_date
				user.company.max_user = int(plan)
				user.company.is_subscriber = True
				user.company.active = True
				user.company.save()
				user.save()

			send_purchase_created_account.delay(email, token)
			user.activate_token = token
			user.is_active = True
			user.save()

		elif status == "canceled":
			print ("compra recusada")

			
			send_purchase_refused.delay(email)

	return HttpResponse(status=200)

@csrf_exempt
@require_http_methods(['POST'])
def hotmart_webhook_signature(request):
	payload = str(request.body).replace("xea", "").replace("\\", "")
	payload = json.loads(payload.replace("b'", "").replace("'", ""))

	user = User.objects.filter(username=payload["userEmail"]).first()
	if user:
		user.company.active = False
		user.company.save()
		user.save()

		for u in User.objects.filter(company=user.company):
			u.is_active = False
			u.save()
			is_token_exist = Token.objects.filter(user=u).first()
			if is_token_exist:
				is_token_exist.delete()
	
		return HttpResponse(status=200)
	return HttpResponse(status=404)


@login_required(login_url='/login/')
def marketing_ads(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	errors = []

	fb_token = FacebookProvider.get_facebook_first_by_companie(user)
	if user_role == "centrais":
		fb_token = FacebookProvider.objects.filter(central=user.central, company__isnull=True, responsible__isnull=True).first()
	elif user_role == "clientes":
		fb_token = FacebookProvider.objects.filter(company=user.company, responsible__isnull=True).first()
	else:
		fb_token = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible=user).first()
	
	if not fb_token:
		messages.warning(request, 'page_is_required')
		return redirect("/settings/entrance")
	
	api = FacebookAdsAPI(fb_token.token)

	if request.POST:
		create_bm = api.create_business_manager(request.POST.get("bm_name"), request.POST.get("page_id"))
		if "error" in create_bm:
			errors.append(create_bm)
			
	return render(request, 'pages/marketing/ads/ads_facebook.html', {
		"menu": 8,
		"user": user,
		"errors": errors,
		"pages": api.get_facebook_pages_list()
	})

@login_required(login_url='/login/')
def marketing_ads_campaigns_list(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	errors = []

	if request.GET.get("mock") == "1" and FeatureFlag.is_enabled(FeatureFlag.KEY_MARKETING_MOCK):
		bm = {
			"name": "Mock Business Manager",
			"id": id,
			"owned_pages": {
				"data": [
					{"id": "123", "name": "Página Teste", "leadgen_tos_accepted": True, "access_token": "token"}
				]
			},
			"owned_ad_accounts": {
				"data": [
					{"id": "act_123", "name": "Conta Teste", "account_id": "123", "account_status": 1}
				]
			}
		}
		pages = [{"id": "123", "name": "Página Teste"}]
		return render(request, 'pages/marketing/ads/facebook_campaigns.html', {
			"menu": 8,
			"user": user,
			"user_role": user_role,
			"bm": bm,
			"pages": pages,
			"errors": errors
		})

	if user_role == "centrais":
		fb_token = FacebookProvider.objects.filter(central=user.central, company__isnull=True, responsible__isnull=True).first()
	elif user_role == "clientes":
		fb_token = FacebookProvider.objects.filter(company=user.company, responsible__isnull=True).first()
	else:
		fb_token = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible=user).first()
	if not fb_token:
		return redirect("/settings/entrance")
	
	api = FacebookAdsAPI(fb_token.token)
	if request.POST.get("addPageBM"):
		add_page = api.add_page_to_bm(id, request.POST.get("page_id"))
		if "error" in add_page:
			errors.append(add_page)

	bm = api.get_business_by_id(id)

	return render(request, 'pages/marketing/ads/facebook_campaigns.html', {
		"menu": 8,
		"user": user,
		"user_role": user_role,
		"bm": bm,
		"pages": api.get_facebook_pages_list(),
		"errors": errors
	})

@login_required(login_url='/login/')
def marketing_ads_campaign(request, bm, campaign):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role
	erros = []
	base_bm = bm
	base_campaign = campaign

	if request.GET.get("mock") == "1" and FeatureFlag.is_enabled(FeatureFlag.KEY_MARKETING_MOCK):
		campaign = {
			"name": "Campanha Teste",
			"status": "ACTIVE",
			"special_ad_categories": ["HOUSING"],
			"account_id": "123",
			"adsets": {
				"data": [{
					"id": "adset_1",
					"name": "Conjunto Teste",
					"status": "ACTIVE",
					"targeting": {
						"age_min": 25,
						"age_max": 55,
						"geo_locations": {
							"cities": [{"name": "São Paulo", "region": "SP", "key": "123"}],
							"neighborhoods": [],
							"places": [],
							"countries": []
						},
						"flexible_spec": [{
							"interests": [{"id": "1", "name": "Imóveis"}],
							"life_events": [{"id": "1", "name": "Comprou casa"}],
							"behaviors": [{"id": "1", "name": "Viajantes"}]
						}]
					},
					"promoted_object": {"page_id": "123"},
					"delivery_estimate": {"data": [{"estimate_dau": 1500000}]},
					"ads": {
						"data": [{
							"id": "ad_1",
							"name": "Anúncio Teste",
							"creative": {
								"id": "creative_1",
								"body": "Descrição do anúncio",
								"image_url": "",
								"instagram_actor_id": "",
								"object_story_spec": {
									"link_data": {
										"call_to_action": {
											"value": {"lead_gen_form_id": "form_1"}
										}
									}
								}
							}
						}]
					}
				}]
			}
		}
		bm = {
			"name": "Mock Business Manager",
			"id": base_bm,
			"owned_pages": {
				"data": [
					{"id": "123", "name": "Página Teste", "leadgen_tos_accepted": True, "access_token": "token"}
				]
			},
			"owned_instagram_accounts": {
				"data": [
					{"id": "456", "username": "teste.insta"}
				]
			}
		}
		geo_locations = campaign["adsets"]["data"][0]["targeting"]["geo_locations"]
		return render(request, 'pages/marketing/ads/facebook_campaign_details.html', {
			"google_maps_api_key": django_config.GOOGLE_MAPS_API_KEY,
			"menu": 8,
			"user": user,
			"user_role": user_role,
			"erros": erros,
			"campaign": campaign,
			"bm": bm,
			"geo_locations": geo_locations
		})

	if user_role == "centrais":
		fb = FacebookProvider.objects.filter(central=user.central, company__isnull=True, responsible__isnull=True).first()
	elif user_role == "clientes":
		fb = FacebookProvider.objects.filter(company=user.company, responsible__isnull=True).first()
	else:
		fb = FacebookProvider.objects.filter(central=user.central, company=user.company, responsible=user).first()
	if not fb:
		return redirect("/settings/entrance")
	
	api = FacebookAdsAPI(fb.token)
	campaign = api.campaigns_details(campaign)
	bm = api.get_business_by_id(bm)

	if campaign is None:
		return redirect(f"/marketing/ads/{base_bm}/")

	if request.POST and request.FILES and "HOUSING" not in {
		str(category).upper() for category in campaign.get("special_ad_categories", [])
	}:
		erros.append(
			"Esta campanha existente não está marcada como Housing. Atualize a categoria no Meta antes de editar o público."
		)

	if request.POST and request.FILES and "HOUSING" in {
		str(category).upper() for category in campaign.get("special_ad_categories", [])
	}:
		is_update = True if request.POST.get("updateCampaign", None) != None else False
		ad_title = request.POST.get("ads_title")
		ad_description = request.POST.get("ads_description")
		instagram = request.POST.get("instagram", None)
		page_id, page_token = map(str.strip, request.POST.get("page_id").split("@"))
		
		targeting = {
			"locations": format_targeting_values("location", is_update, request.POST.get("locations")),
		}
		advantage_audience = 1
		
		if not is_update:
			adset = api.create_adsets(campaign["account_id"], campaign["name"], campaign["id"], page_id, targeting, advantage_audience)
		else:
			adset = api.update_adsets(campaign["adsets"]["data"][0]["id"], campaign["account_id"], campaign["name"], campaign["id"], page_id, targeting, advantage_audience)
		
		print (f"adsets: {adset}")
		if "error" in adset:
			erros.append(adset)

		image = upload_archive_path(request.FILES['image'])
		adimage = api.upload_image(campaign["account_id"], image)
		print (f"adimage: {adimage}")
		if "error" in adimage:
			erros.append(adimage)

		if not is_update:
			formgen = api.create_formgen(page_id, page_token, f"{campaign['name']} {randrange(0, 400)}")
		else:
			formgen = campaign["adsets"]["data"][0]["ads"]["data"][0]["creative"]["object_story_spec"]["link_data"]["call_to_action"]["value"]["lead_gen_form_id"]
		
		print (f"formgen: {formgen}")
		if "error" in formgen:
			erros.append(formgen)

		if is_update:
			api.delete_adcreative(campaign["adsets"]["data"][0]["ads"]["data"][0]["creative"]["id"])
		
		# print ("creating adcreative")
		# print (campaign["account_id"])
		# print (page_id)
		# print (ad_title)
		# print (ad_description)
		# print (adimage)
		# print (formgen)
		# print ("end creating adcreative")
		
		adcreative = api.create_adcreative(campaign["account_id"], page_id, ad_title, ad_description, adimage, formgen, instagram)
		print (f"adcreative: {adcreative}")
		if "error" in adcreative:
			erros.append(adcreative)

		if not is_update:
			if "id" in adset:
				print ("create ads")
				print (campaign["account_id"])
				print (adset["id"])
				print (adcreative)
				print(adset)
				print ("end create ads")
				ad = api.create_ad(campaign["account_id"], ad_title, adset["id"], adcreative)
				print (ad)
				if "error" in ad:
					erros.append(ad)
		else:
			print ("updating ads")
			if "id" in campaign["adsets"]["data"][0]:
				ad = api.update_ad(campaign["adsets"]["data"][0]["ads"]["data"][0]["id"], campaign["account_id"], ad_title, campaign["adsets"]["data"][0]["id"], adcreative)
				print (ad)
				if "error" in ad:
					erros.append(ad)

		if len(erros) == 0: 
			return redirect(f"/marketing/ads/{base_bm}/campaign/{base_campaign}/")

	if request.POST and not request.FILES and not request.POST.get("updateCampaign", None):
		campaign["status"] = request.POST.get("status")
		api.campaign_edit(campaign)
		return redirect(f"/marketing/ads/{base_bm}/campaign/{base_campaign}/")

	geo_locations = None
	if "adsets" in campaign: 
		geo_locations = campaign["adsets"]["data"][0]["targeting"]["geo_locations"]
	
	return render(request, 'pages/marketing/ads/facebook_campaign_details.html', {
		"google_maps_api_key": django_config.GOOGLE_MAPS_API_KEY,
		"menu": 8,
		"user": user,
		"user_role": user_role,
		"erros": erros,
		"campaign": campaign,
		"bm": bm,
		"geo_locations": geo_locations
	})

@login_required(login_url='/login/')
def settings_permissions(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if user_role != "clientes" and user_role != "centrais":
		return redirect('/')
	
	company = None
	users = None
	central = Central.objects.get(pk=user.central.pk)
	if user_role == "clientes":
		company = Company.objects.get(pk=user.company.pk)
		if request.POST:
			company.can_use_facebook = request.POST.get("fb_ads_permission", False)
			company.can_delete_lead = request.POST.get("can_delete_lead", False)
			company.can_export_reports = request.POST.get("can_export_reports", False)
			company.can_see_lead_history = request.POST.get("can_see_lead_history", False)
			company.can_transfer_leads = request.POST.get("can_transfer_leads", False)
			
			company.save(update_fields=[
				"can_use_facebook", "can_delete_lead", "can_export_reports",
				"can_see_lead_history", "can_transfer_leads",
			])
		
			return redirect('/settings/permissions/')
	
	if user_role == "centrais":
		users = User.objects.filter(central=user.central, phone__isnull=False, groups__name='operadores')

		if request.POST:
			central.can_delete_lead = request.POST.get("can_delete_lead", False)
			central.can_export_reports = request.POST.get("can_export_reports", False)
			phonecall = request.POST.get('phonecall', None)
			if phonecall:
				for u in phonecall.split(","):
					userPhone = User.objects.get(pk=u)
					userPhone.can_receive_phonecall = True
					
					userPhone.save()

			central.save()
			return redirect('/settings/permissions/')
					
	
	return render(request, 'pages/settings/settings_permissions.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"sub_menu": 3,
		"company": company,
		"central": central,
		"users": users,
		"ta_can_adjust": can_adjust(
			CentralRouletteSchedule.objects.filter(central=central).first(),
			now(),
		),
	})


@login_required(login_url='/login/')
@group_required(["centrais", "clientes", "credito", "operadores"])
def credit_analysis(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/auth/logout/')
	
	if user_role in ["centrais", "credito"]:
		analysis = DocumentationAnalysis.objects.filter(lead__central=user.central).order_by("-created_date")
	elif user_role == "clientes":
		analysis = DocumentationAnalysis.objects.filter(lead__central=user.central, lead__company=user.company).order_by("-created_date")
	elif user_role == "operadores":
		analysis = DocumentationAnalysis.objects.filter(lead__central=user.central, lead__company=user.company, lead__responsible=user).order_by("-created_date")
	else:
		analysis = DocumentationAnalysis.objects.filter(responsible=user).order_by("-created_date")

	if request.GET.get('client_name'):
		analysis = analysis.filter(lead__name__icontains=request.GET.get('client_name'))
	
	if request.GET.get('status'):
		analysis = analysis.filter(status=request.GET.get('status'))
	
	if request.GET.get('broker'):
		analysis = analysis.filter(lead__responsible__first_name__icontains=request.GET.get('broker'))
	
	if request.GET.get('created_date'):
		date = datetime.strptime(request.GET.get('created_date'), "%d/%m/%Y")
		analysis = analysis.filter(created_date__gte=date.date(), created_date__lt=date.date()+timedelta(days=1))

	analysis = analysis.select_related(
		'lead',
		'lead__company',
		'lead__responsible',
		'responsible',
		'reservation',
		'reservation__lead',
		'reservation__lead__company',
		'reservation__lead__responsible',
		'reservation__unit',
	).prefetch_related(
		Prefetch(
			'reservations',
			queryset=Reservation.objects.select_related(
				'lead', 'lead__company', 'lead__responsible', 'unit'
			),
		),
	)

	paginator = Paginator(analysis, 20)
	page = request.GET.get('page', 1)
	try:
		analysis = paginator.page(page)
	except PageNotAnInteger:
		analysis = paginator.page(1)
	except EmptyPage:
		analysis = paginator.page(paginator.num_pages)

	get_params = request.GET.copy()
	if 'page' in get_params:
		del get_params['page']
	querystring = get_params.urlencode()

	return render(request, 'pages/salesmanagement/credit/analysis.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"analysis": analysis,
		"querystring": querystring,
	})


def _primary_reservation_for_documentation_analysis(analysis):
	"""Reserva principal: M2M (novo) ou FK legacy quando o M2M está vazio."""
	res = analysis.reservations.first()
	if res is not None:
		return res
	if analysis.reservation_id:
		if getattr(analysis, 'reservation', None):
			return analysis.reservation
		return Reservation.objects.select_related('unit', 'unit__empreendimento', 'unit__block', 'lead').filter(
			pk=analysis.reservation_id
		).first()
	return None


def _all_reservations_queryset_for_documentation_analysis(analysis):
	"""Todas as reservas para o template (inclui registro só na FK antiga)."""
	qs = analysis.reservations.all()
	if qs.exists():
		return qs.select_related('unit', 'unit__empreendimento', 'unit__block', 'lead')
	if analysis.reservation_id:
		return Reservation.objects.filter(pk=analysis.reservation_id).select_related(
			'unit', 'unit__empreendimento', 'unit__block', 'lead'
		)
	return Reservation.objects.none()


def _lead_for_analysis_context_history(analysis, primary_reservation):
	"""Lead para ContextHistory: via reserva ou FK direta na análise."""
	if primary_reservation is not None:
		return primary_reservation.lead
	if analysis.lead_id:
		return analysis.lead
	return None


@login_required(login_url='/login/')
def credit_analysis_details(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/auth/logout/')

	analysis = get_object_or_404(
		DocumentationAnalysis.objects.select_related(
			'reservation',
			'reservation__unit',
			'reservation__unit__empreendimento',
			'reservation__unit__block',
			'reservation__lead',
			'lead',
		).prefetch_related(
			Prefetch(
				'reservations',
				queryset=Reservation.objects.select_related('unit', 'unit__empreendimento', 'unit__block', 'lead'),
			)
		),
		pk=id,
	)

	
	if request.POST and user_role != "operadores":
		analysis.status = request.POST.get('status', analysis.status)
		analysis.client_name = request.POST.get("client_name")
		analysis.renda_total = replace_mask_money(request.POST.get("renda_total", None))
		analysis.status_solicitacao = request.POST.get('status_solicitacao')
		analysis.eligibilidade = request.POST.get("eligibilidade")
		analysis.classificacao = request.POST.get("classificacao")
		analysis.observacoes = request.POST.get("observacoes")
		analysis.updated_date = timezone.now()
		analysis.observations = request.POST.get('optionBox')

		if user_role == "credito" and analysis.responsible == None:
			analysis.responsible = user

		analysis.save()

		if request.POST.get('status') == "waiting_documents":
			primary = _primary_reservation_for_documentation_analysis(analysis)
			lead_ctx = _lead_for_analysis_context_history(analysis, primary)
			if lead_ctx:
				ContextHistory(lead=lead_ctx, field='Responsavel', change=f"Foi solicitado mais documentos:\n\n {request.POST.get('pending_documents')}", responsible=user.first_name).save()
		
		if request.POST.get('status') in ["approved", "rejected", "conditioned", "approved_wexception"]:
			status = "Aprovada" if request.POST.get('status') == "approved" else "Rejeitada"

			if status == "Aprovada" or request.POST.get('status') == "conditioned":
				for b in BidderPAC.objects.filter(documentation=analysis):
					LeadDocuments.objects.filter(bidder=b).update(status="document_accepted")

			primary = _primary_reservation_for_documentation_analysis(analysis)
			lead_ctx = _lead_for_analysis_context_history(analysis, primary)
			if lead_ctx:
				ContextHistory(lead=lead_ctx, field='Responsavel', change=f"Análise {status}", responsible=user.first_name).save()

			# ──────────────────────────────────────────────────────────────
			# Promoção de status da unidade para "reservada" ao aprovar análise
			# ──────────────────────────────────────────────────────────────
			if request.POST.get('status') == "approved" and primary:
				with transaction.atomic():
					unit = Unit.objects.select_for_update().get(pk=primary.unit.pk)
					if unit.status == "ativa":
						unit.status = "reservada"
						unit.save(update_fields=["status"])
						ContextHistory(
							lead=lead_ctx, field='Responsavel',
							change=f"Unidade {unit.name} marcada como RESERVADA após aprovação da análise.",
							responsible=user.first_name,
						).save()
	

	bidders_documents = []
	for b in BidderPAC.objects.filter(documentation=analysis):
		docs = LeadDocuments.objects.filter(bidder=b).order_by('doc_type')
		bidders_documents.append({
			"bidder": b,
			"documents": docs
		})
	
	if request.GET.get('download_files'):
		files_url = []
		docs = LeadDocuments.objects.filter(bidder__documentation=analysis).order_by('bidder')
		for d in docs:
			files_url.append(d.source)
		
		download_dir = os.path.join(django_config.MEDIA_ROOT, 'downloads')
		if not os.path.exists(download_dir):
			os.makedirs(download_dir)

		downloaded_files = []
		for url in files_url:
			file_name = os.path.join(download_dir, os.path.basename(url))
			download_file(url, file_name)
			downloaded_files.append(file_name)

		zip_name = os.path.join(django_config.MEDIA_ROOT, 'documentos.zip')
		create_zip(downloaded_files, zip_name)

		for file in downloaded_files:
			os.remove(file)

		with open(zip_name, 'rb') as zip_file:
			response = HttpResponse(zip_file.read(), content_type='application/zip')
			response['Content-Disposition'] = f'attachment; filename={os.path.basename(zip_name)}'

		os.remove(zip_name)

		return response


	primary_reservation = _primary_reservation_for_documentation_analysis(analysis)
	reservation = primary_reservation
	unit = primary_reservation.unit if primary_reservation else None

	return render(request, 'pages/salesmanagement/credit/analysis_details.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"analysis": analysis,
		"bidders_documents": bidders_documents,
		"reservation": reservation,
		"unit": unit,
		"reservations": _all_reservations_queryset_for_documentation_analysis(analysis),
		"crm": {
			"documentations": {
				"doc_types": DocumentType.get_documentsType()
			}
		}
	})



@login_required(login_url='/login/')
def contract(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if not 'salesmanagement' in user.central.get_modules:
		return HttpResponseRedirect('/auth/logout/')
	
	if user_role == "centrais" or user_role == "contrato":
		contracts = Contract.objects.filter(proposal__reservation__lead__central=user.central).order_by("-created_date")
	elif user_role == "clientes":
		contracts = Contract.objects.filter(
			proposal__reservation__lead__central=user.central,
			proposal__reservation__lead__company=user.company,
		).order_by("-created_date")
	else:
		contracts = Contract.objects.filter(
			proposal__reservation__lead__central=user.central,
			proposal__reservation__lead__responsible=user,
		).order_by("-created_date")
	
	return render(request, 'pages/salesmanagement/contract/contract.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"contracts": contracts,
	})

@login_required(login_url='/login/')
def contract_details(request, id):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if user.central.type != "b2b" and user_role != "contrato":
		return HttpResponseRedirect('/auth/logout/')
	
	contracts = Contract.objects.select_related("proposal__reservation__lead")
	if user_role in {"centrais", "contrato"}:
		contracts = contracts.filter(proposal__reservation__lead__central=user.central)
	elif user_role == "clientes":
		contracts = contracts.filter(
			proposal__reservation__lead__central=user.central,
			proposal__reservation__lead__company=user.company,
		)
	else:
		contracts = contracts.filter(
			proposal__reservation__lead__central=user.central,
			proposal__reservation__lead__responsible=user,
		)
	contract = get_object_or_404(contracts, id=id)

	if request.method == "POST" and request.POST.get("action") == "complete":
		contract.status  = 'signed'
		contract.save()
		return redirect('contract_details', id=contract.pk)

	if request.POST and not request.FILES:
		contract.status = "waiting_signature"
		contract.save()
		
		ContextHistory(lead=contract.proposal.reservation.lead, field='Responsavel', change=f"Aprovou e enviou para assinatura do cliente", responsible=user.first_name).save()

	if request.POST and request.FILES:
		for f in request.FILES.getlist('contract_files'):
			url = upload_file_to_bucket_path(f, user, 'default/salesmanagement/contracts/uploaded/')
			ContractDocuments(url=url, contract=contract, doc_type="central_uploaded").save()

	proposal = Proposal.objects.filter(id=contract.proposal.id).first()
	proposal_values = ProposalValues.objects.filter(proposal=proposal).order_by('payment_type', 'payment_date')
	reservation = Reservation.objects.select_related('unit', 'lead').get(pk=proposal.reservation.pk)
	analysis = DocumentationAnalysis.objects.get(reservation=reservation)
	
	bidders_documents = []
	for b in BidderPAC.objects.filter(documentation=analysis):
		documents = LeadDocuments.objects.filter(bidder=b)
		bidders_documents.append({
			"bidder": b,
			"documents": documents
		})
	unit = Unit.objects.select_related('empreendimento', 'block').get(pk=reservation.unit.pk)
	documents_contract = ContractDocuments.objects.filter(contract=contract)
	
	return render(request, 'pages/salesmanagement/contract/contract_details.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"contract": contract,
		"proposal": proposal,
		"reservation": reservation,
		"credit_analysis": analysis,
		"bidders_documents": bidders_documents,
		"unit": unit,
		"documents_contract": documents_contract,
		"proposal_values": proposal_values
	})

@login_required(login_url='/login/')
def salesmanagement_timeline(request):
	user = User.getUser_by_id(request.user.pk)
	user_role = user.role

	if user.central.type != "b2b":
		return HttpResponseRedirect('/auth/logout/')
	
	if user_role == "centrais":
		prereservations = Reservation.objects.select_related("unit", "lead").filter(lead__central=user.central).order_by("-created_date")
		analysis = DocumentationAnalysis.objects.filter(lead__central=user.central).order_by("-created_date")
		proposals = Proposal.objects.select_related("reservation").filter(reservation__lead__central=user.central).order_by("-created_date")
		contracts = Contract.objects.filter(proposal__reservation__lead__central=user.central).order_by("-created_date")
	elif user_role == "clientes":
		prereservations = Reservation.objects.select_related("unit", "lead").filter(lead__central=user.central, lead__company=user.company).order_by("-created_date")
		analysis = DocumentationAnalysis.objects.filter(lead__central=user.central, lead__company=user.company).order_by("-created_date")
		proposals = Proposal.objects.select_related("reservation").filter(reservation__lead__central=user.central, reservation__lead__company=user.company).order_by("-created_date")
		contracts = Contract.objects.filter(proposal__reservation__lead__central__company=user.company).order_by("-created_date")
	else:
		prereservations = Reservation.objects.select_related("unit", "lead").filter(lead__central=user.central, lead__responsible=user).order_by("-created_date")
		analysis = DocumentationAnalysis.objects.filter(lead__central=user.central, lead__company=user.company, lead__responsible=user, status='in_revision').order_by("-created_date")
		proposals = Proposal.objects.select_related("reservation").filter(reservation__lead__central=user.central, reservation__lead__responsible=user).order_by("-created_date")
		contracts = Contract.objects.filter(proposal__reservation__lead__responsible=user).order_by("-created_date")

	# Get reservation IDs from analysis for exclusion
	analysis_reservation_ids = []
	for a in analysis:
		analysis_reservation_ids.extend([res.id for res in a.reservations.all()])
	
	prereservations = prereservations.exclude(id__in=analysis_reservation_ids)
	analysis = analysis.exclude(reservations__in=[a.reservation.id for a in proposals])
	reservations = proposals.exclude(id__in=[a.proposal.id for a in contracts]).filter(status='approved')

	return render(request, 'pages/salesmanagement/timeline/timeline.html', {
		"user": user,
		'user_role': user_role,
		"menu": 4,
		"prereservations": prereservations,
		"analysis": {
			"pending": analysis.filter(status='waiting_documents'),
			"approved": analysis.filter(status='approved')
		},
		"proposal": proposals.exclude(status='approved'),
		"reservations": reservations,
		"contracts": {
			"in_progress": contracts.exclude(status="signed"),
			"complete": contracts.filter(status='signed') 
		}
	})

def user_can_approve_sales(user):
    """Autoriza alteracoes/aprovacao pelas permissoes efetivas do Django."""
    return user.has_perm('clients.can_approve_sales')


def user_can_view_sale_data(user):
    """Autoriza somente a consulta dos dados da venda."""
    return user.has_perm('clients.can_view_sale_data')


def user_can_edit_managers(user):
    """Autoriza a atribuicao de gestores, sem liberar outras alteracoes."""
    return user.has_perm('clients.can_edit_sale_managers')


def user_can_use_restricted_status(user):
    """Autoriza os status DEVOLVIDO e EDITAR."""
    return user.has_perm('clients.can_use_restricted_status')


@login_required(login_url='/login/')
@require_http_methods(['GET'])
def sales_list(request):
    """
    Lista de vendas faturadas:
    1. Contratos assinados (trilha salesmanagement completa)
    2. Vendas marcadas como "Comprou" no chat (date_of_sale preenchido)
    """
    schedule_company = request.GET.get('schedule_company')
    schedule_scope = None
    if schedule_company is not None:
        scoped_user = _schedule_report_user(request)
        if scoped_user is None or scoped_user.central.type != 'b2b':
            return HttpResponseForbidden()
        if any(key in request.GET for key in ('mes', 'empreendimento', 'status', 'export')):
            return HttpResponseBadRequest('Use apenas os filtros do Relatório de Agendamentos.')
        try:
            filters = parse_schedule_filters(request.GET, central_id=scoped_user.central_id)
            company_id = parse_report_company_id(schedule_company)
        except ValueError as exc:
            return HttpResponseBadRequest(str(exc))
        company = _schedule_company(scoped_user, company_id)
        origin = _schedule_origin_params(request, filters)
        if not origin.getlist('company'):
            origin.setlist('company', [str(company.pk)])
        schedule_scope = {
            'company': company,
            'from': date.fromisoformat(filters['sales_from']),
            'to': date.fromisoformat(filters['sales_to']),
            'back_url': reverse('schedule_report', query=origin),
            'channel_label': _schedule_channel_label(filters),
        }

    export_format = request.GET.get("export")
    export_xls = export_format == "xls"
    if export_format is not None:
        if not user_can_approve_sales(request.user):
            return HttpResponseForbidden("Sem permissao para exportar vendas.")
        if not export_xls:
            return HttpResponseBadRequest("Formato de exportacao invalido.")
        month = request.GET.get("mes", "")
        development_id = request.GET.get("empreendimento", "")
        if month and not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
            return HttpResponseBadRequest("Selecione um mes valido.")
        if month:
            try:
                datetime.strptime(month, "%Y-%m")
            except ValueError:
                return HttpResponseBadRequest("Selecione um mes valido.")
        if development_id and not re.fullmatch(r"[0-9]{1,18}", development_id):
            return HttpResponseBadRequest("Selecione um empreendimento valido.")
        if development_id and int(development_id) < 1:
            return HttpResponseBadRequest("Selecione um empreendimento valido.")

    user = scoped_user if schedule_scope else User.getUser_by_id(request.user.pk)
    user_role = 'centrais' if schedule_scope else user.role
    
    # Validação: apenas usuários B2B podem acessar
    if user.central.type != "b2b":
        return HttpResponseRedirect('/blog/')
    
    # ========== NOVA VALIDAÇÃO: Permissão para visualizar dados da venda ==========
    can_view_sale_data = user_can_view_sale_data(request.user)
    
    # ========== PARTE 1: CONTRATOS ASSINADOS ==========
    contracts_query = Contract.objects.select_related(
        'proposal',
        'proposal__reservation',
        'proposal__reservation__unit',
        'proposal__reservation__unit__empreendimento',
        'proposal__reservation__lead',
        'proposal__reservation__lead__responsible',
        'proposal__reservation__lead__company'
    ).filter(status='signed')
    
    # ========== PARTE 2: VENDAS "COMPROU" SIMPLES ==========
    # Leads com date_of_sale preenchido (marcados como "Comprou" no chat)
    simple_sales_query = Context.objects.select_related(
        'responsible',
        'company'
    ).filter(date_of_sale__isnull=False)
    
    # FILTROS POR PERFIL (aplicados em ambas as queries)
    if user_role == "centrais":
        contracts = contracts_query.filter(
            proposal__reservation__lead__central=user.central
        )
        simple_sales = simple_sales_query.filter(central=user.central)
        empreendimentos = Empreendimento.objects.filter(central=user.central)
        
    elif user_role == "clientes":
        contracts = contracts_query.filter(
            proposal__reservation__lead__company=user.company
        )
        simple_sales = simple_sales_query.filter(company=user.company)
        # Empreendimentos disponíveis: os que existem nas vendas (contratos + Comprou)
        empreendimentos_contratos = Empreendimento.objects.filter(
            unit__reservation__proposal__contract__in=contracts
        )
        empreendimentos_comprou = Empreendimento.objects.filter(
            unit__reservation__lead__in=simple_sales
        )
        empreendimentos = (empreendimentos_contratos | empreendimentos_comprou).distinct()
        
    elif user_role == "operadores":
        contracts = contracts_query.filter(
            proposal__reservation__lead__responsible=user
        )
        simple_sales = simple_sales_query.filter(responsible=user)
        # Empreendimentos: apenas os que o corretor vendeu (contratos + Comprou)
        empreendimentos_contratos = Empreendimento.objects.filter(
            unit__reservation__proposal__contract__in=contracts
        )
        empreendimentos_comprou = Empreendimento.objects.filter(
            unit__reservation__lead__in=simple_sales
        )
        empreendimentos = (empreendimentos_contratos | empreendimentos_comprou).distinct()
        
    else:
        contracts = contracts_query.filter(
            proposal__reservation__lead__central=user.central
        )
        simple_sales = simple_sales_query.filter(central=user.central)
        empreendimentos = Empreendimento.objects.filter(central=user.central)

    emp_filter = request.GET.get('empreendimento')
    if export_xls and emp_filter and not empreendimentos.filter(pk=int(emp_filter)).exists():
        raise Http404("Empreendimento nao encontrado.")
    
    # FILTRO POR EMPREENDIMENTO (agora funciona para contratos e vendas "Comprou")
    if emp_filter:
        contracts = contracts.filter(
            proposal__reservation__unit__empreendimento__id=emp_filter
        )
        # BUG #5 CORRIGIDO: Tratamento de exceção ao buscar empreendimento
        try:
            emp = Empreendimento.objects.get(pk=int(emp_filter))
            emp_name = emp.name
            # Para "Comprou", filtrar usando a relação Reservation → Unit → Empreendimento
            from salesmanagement.models import Reservation
            leads_with_reservation_in_emp = Reservation.objects.filter(
                unit__empreendimento__id=emp_filter
            ).values_list('lead_id', flat=True)
            simple_sales = simple_sales.filter(id__in=leads_with_reservation_in_emp)
        except (Empreendimento.DoesNotExist, ValueError, TypeError):
            # Se o empreendimento não existir ou ID inválido, ignora o filtro para simple_sales
            pass
    
    simple_sales = simple_sales.exclude(
        id__in=contracts.values_list('proposal__reservation__lead_id', flat=True)
    )

    # ========== FILTRO POR MÊS ==========
    month_filter = request.GET.get('mes')
    if month_filter:
        try:
            year, month = map(int, month_filter.split('-'))
            contracts = contracts.filter(
                Q(
                    proposal__reservation__lead__date_of_sale__year=year,
                    proposal__reservation__lead__date_of_sale__month=month,
                )
                | Q(
                    proposal__reservation__lead__date_of_sale__isnull=True,
                    created_date__year=year,
                    created_date__month=month,
                )
            )
            simple_sales = simple_sales.filter(
                date_of_sale__year=year,
                date_of_sale__month=month
            )
        except (ValueError, AttributeError):
            pass
    
    if schedule_scope:
        contracts, simple_sales = sales_rows_by_company(
            user.central_id, [company.pk],
            filters['sales_range_from'], filters['sales_range_to_exclusive'],
            acquisition_channel=filters['channel'] or None,
            campaign_option=filters['campaign_option'],
        )
        contracts = contracts.select_related(
            'proposal__reservation__unit__empreendimento',
            'proposal__reservation__lead__responsible',
            'proposal__reservation__lead__company',
        )
        simple_sales = simple_sales.select_related('responsible', 'company')

    # ========== UNIFICAÇÃO: Criar lista única de vendas ==========
    sales_list = []
    lead_ids_with_contracts = set()


    # Adicionar contratos assinados
    for contract in contracts:
        lead_ids_with_contracts.add(contract.proposal.reservation.lead.id)

        lead_obj = contract.proposal.reservation.lead
        effective_sale_date = lead_obj.date_of_sale or contract.created_date

        sales_list.append({
            'type': 'contract',  # Tipo: contrato completo
            'id': contract.id,
            'lead_id': contract.proposal.reservation.lead.id,
            'lead_name': contract.proposal.reservation.lead.name,
            'lead_phone': contract.proposal.reservation.lead.phone,
            'lead_email': contract.proposal.reservation.lead.email,
            'empreendimento': contract.proposal.reservation.unit.empreendimento.name,
            'unit_name': contract.proposal.reservation.unit.name,
            'unit_number': contract.proposal.reservation.unit.number,
            'responsible': contract.proposal.reservation.lead.responsible.first_name if contract.proposal.reservation.lead.responsible else 'Sem responsável',
            'sale_date': effective_sale_date,  # Data do contrato
            'sale_value': contract.proposal.valor_total_venda,  # Valor da proposta
            'created_date': effective_sale_date,
            'sale_status': lead_obj.sale_status or 'ANÁLISE SUP.',
            'sale_status_display': lead_obj.get_sale_status_display() if lead_obj.sale_status else 'ANÁLISE SUP.',
            # Dados editáveis da venda
            'sale_broker_name': lead_obj.sale_broker_name or '',
            'sale_manager_name': lead_obj.sale_manager_name or '',
            'sale_square_meters': str(lead_obj.sale_square_meters) if lead_obj.sale_square_meters else '',
            'sale_acquisition_channel': lead_obj.sale_acquisition_channel or '',
            # Dados de comissão
            'sale_commission_percent': lead_obj.sale_commission_percent or None,
            'sale_commission_value': lead_obj.sale_commission_value or None,
            # Dados Venda Fifty e Closer
            'sale_is_fifty': lead_obj.sale_is_fifty or False,
            'sale_fifty_observation': lead_obj.sale_fifty_observation or '',
            'sale_is_closer': lead_obj.sale_is_closer or False,
            'sale_closer_observation': lead_obj.sale_closer_observation or '',
        })

    # Adicionar vendas "Comprou" (excluindo leads que já têm contrato)
    # PRÉ-CARREGAR todas as reservas dos leads de uma vez (evita N+1 queries)
    from salesmanagement.models import Reservation
    simple_sale_ids = [lead.id for lead in simple_sales if lead.id not in lead_ids_with_contracts]
    reservations_map = {}
    for res in Reservation.objects.filter(
        lead_id__in=simple_sale_ids
    ).select_related('unit', 'unit__empreendimento').order_by('lead_id', '-created_date'):
        if res.lead_id not in reservations_map:
            reservations_map[res.lead_id] = res

    for lead in simple_sales:
        if lead.id not in lead_ids_with_contracts:
            # ========== BUSCAR RESERVA VINCULADA (do mapa pré-carregado) ==========
            reservation_data = None
            reservation = reservations_map.get(lead.id)
            if reservation:
                reservation_data = {
                    'unit_name': reservation.unit.name if reservation.unit else None,
                    'unit_number': reservation.unit.number if reservation.unit else None,
                    'empreendimento': reservation.unit.empreendimento.name if reservation.unit and reservation.unit.empreendimento else lead.enterprise or 'Não informado',
                    'reservation_id': str(reservation.id),
                    'reservation_status': reservation.status,
                }
            
            sales_list.append({
                'type': 'simple',  # Tipo: venda simples "Comprou"
                'id': lead.id,
                'lead_id': lead.id,
                'lead_name': lead.name,
                'lead_phone': lead.phone,
                'lead_email': lead.email,
                # Se tiver reserva vinculada, mostrar dados da unidade
                'empreendimento': reservation_data['empreendimento'] if reservation_data else (lead.enterprise or 'Não informado'),
                'unit_name': reservation_data['unit_name'] if reservation_data else None,
                'unit_number': reservation_data['unit_number'] if reservation_data else None,
                'reservation_id': reservation_data['reservation_id'] if reservation_data else None,
                'reservation_status': reservation_data['reservation_status'] if reservation_data else None,
                'responsible': lead.responsible.first_name if lead.responsible else 'Sem responsável',
                'sale_date': lead.date_of_sale,  # Data marcada no "Comprou"
                'sale_value': lead.selling_price,  # Valor marcado no "Comprou"
                'created_date': lead.date_of_sale,
                # Status da venda
                'sale_status': lead.sale_status or 'em_analise',
                'sale_status_display': lead.get_sale_status_display() if lead.sale_status else 'ANÁLISE SUP.',
                # Dados editáveis da venda
                'sale_broker_name': lead.sale_broker_name or '',
                'sale_manager_name': lead.sale_manager_name or '',
                'sale_square_meters': str(lead.sale_square_meters) if lead.sale_square_meters else '',
                'sale_acquisition_channel': lead.sale_acquisition_channel or '',
                # Dados de comissão
                'sale_commission_percent': lead.sale_commission_percent or None,
                'sale_commission_value': lead.sale_commission_value or None,
                # Dados Venda Fifty e Closer
                'sale_is_fifty': lead.sale_is_fifty or False,
                'sale_fifty_observation': lead.sale_fifty_observation or '',
                'sale_is_closer': lead.sale_is_closer or False,
                'sale_closer_observation': lead.sale_closer_observation or '',
            })

    # BUG #10 CORRIGIDO: Ordenar por data de venda (mais recentes primeiro) com fallback para datas None
    sales_list = sorted(sales_list, key=lambda x: x['created_date'] or datetime.min, reverse=True)
    
    # ========== FILTRO POR STATUS ==========
    status_filter = request.GET.get('status')
    if status_filter:
        sales_list = [sale for sale in sales_list if sale['sale_status'] == status_filter]

    # Excluir vendas com distrato (elas aparecem na tela própria)
    sales_list = [sale for sale in sales_list if sale['sale_status'] != 'distrato']

    # ========== BUSCAR GESTORES DA EQUIPE PARA CADA VENDA ==========
    from salesmanagement.models import SaleManagerAssignment

    # PRÉ-CARREGAR corretores: montar mapa lead_id -> responsible a partir dos dados já em memória
    # Construir dicionário de contratos por id (O(n)) para evitar loop aninhado O(n²)
    contracts_by_id = {str(c.id): c for c in contracts}
    simple_sales_by_id = {lead.id: lead for lead in simple_sales}

    lead_id_to_responsible = {}
    for s in sales_list:
        if s['type'] == 'contract':
            contract_obj = contracts_by_id.get(str(s['id']))
            if contract_obj:
                lead_id_to_responsible[s['lead_id']] = contract_obj.proposal.reservation.lead.responsible
        else:
            lead_obj = simple_sales_by_id.get(s['lead_id'])
            lead_id_to_responsible[s['lead_id']] = lead_obj.responsible if lead_obj else None

    # PRÉ-CARREGAR SaleManagerAssignments em batch
    all_lead_ids = [s['lead_id'] for s in sales_list]
    assignments_map = {
        a.lead_id: a
        for a in SaleManagerAssignment.objects.filter(lead_id__in=all_lead_ids)
    }

    # PRÉ-CARREGAR gestores por company em batch (evita query por venda)
    company_ids_needed = set()
    for lead_id, corretor in lead_id_to_responsible.items():
        if corretor and corretor.company_id:
            company_ids_needed.add(corretor.company_id)

    gestores_by_company = {}
    if company_ids_needed:
        clientes_ids = set(
            User.objects.filter(
                company_id__in=company_ids_needed,
                is_active=True,
                groups__name='clientes'
            ).values_list('id', flat=True)
        )
        for u in User.objects.filter(
            company_id__in=company_ids_needed,
            is_active=True,
            id__in=clientes_ids
        ).values('id', 'first_name', 'email', 'company_id').order_by('first_name'):
            gestores_by_company.setdefault(u['company_id'], []).append(u)

    for sale in sales_list:
        corretor = lead_id_to_responsible.get(sale['lead_id'])

        if corretor and corretor.company_id:
            sale['team_managers'] = gestores_by_company.get(corretor.company_id, [])
            sale['company_name'] = corretor.company.name
            assignment = assignments_map.get(sale['lead_id'])
            sale['selected_manager_id'] = assignment.assigned_manager_id if assignment and assignment.assigned_manager else None
        else:
            sale['team_managers'] = []
            sale['company_name'] = 'Sem equipe'
            sale['selected_manager_id'] = None


    if export_xls:
        if len(sales_list) > MAX_XLS_SALES:
            return HttpResponse(
                "Ha vendas demais para gerar o XLS nesta solicitacao. "
                "Aplique filtros de mes, empreendimento ou status.",
                status=413,
            )
        return build_sales_xls_response(
            sales_list, month_filter or "todos", emp_filter or "todos",
        )
    
    # ========== GERAR LISTA DE MESES DINAMICAMENTE ==========
    meses_pt = {
        1: 'Janeiro', 2: 'Fevereiro', 3: 'Março', 4: 'Abril',
        5: 'Maio', 6: 'Junho', 7: 'Julho', 8: 'Agosto',
        9: 'Setembro', 10: 'Outubro', 11: 'Novembro', 12: 'Dezembro'
    }
    
    months_list = []
    current_date = timezone.now()
    
    for i in range(12):
        month_date = current_date - relativedelta(months=i)
        months_list.append({
            'value': month_date.strftime('%Y-%m'),
            'label': f"{meses_pt[month_date.month]} de {month_date.year}"
        })
    
    # Renderiza o template com os dados unificados
    response = render(request, 'pages/salesmanagement/sales/sales_list.html', {
        "user": user,
        'user_role': user_role,
        "menu": 4,
        "sales_list": sales_list,
        "empreendimentos": empreendimentos,
        "emp_selected": emp_filter,
        "status_selected": status_filter,
        "months_list": months_list,
        "month_selected": month_filter,
        "total_filtered_sales": len(sales_list),
        "can_view_sale_data": can_view_sale_data,
        "can_approve_sales": user_can_approve_sales(request.user),
        "can_use_restricted_status": user_can_use_restricted_status(request.user),
        "can_edit_managers": user_can_edit_managers(request.user),
        'schedule_scope': schedule_scope,
    })
    if schedule_scope:
        add_never_cache_headers(response)
    return response

@login_required(login_url='/login/')
@require_http_methods(['GET'])
def sales_distrato_list(request):
    """
    Lista de vendas com status 'distrato':
    Exibe APENAS vendas que tiveram o status alterado para 'distrato'.
    Acesso restrito a usuários com permissão de aprovar vendas.
    """
    user = User.getUser_by_id(request.user.pk)
    user_role = user.role

    # Validação: apenas usuários B2B podem acessar
    if user.central.type != "b2b":
        return HttpResponseRedirect('/blog/')

    # CONTROLE DE ACESSO: mesma permissão do botão APROVAR
    if not user_can_approve_sales(request.user):
        return HttpResponseRedirect('/sales/')

    # ========== NOVA VALIDAÇÃO: Permissão para visualizar dados da venda ==========
    can_view_sale_data = user_can_view_sale_data(request.user)

    # ========== PARTE 1: CONTRATOS ASSINADOS ==========
    contracts_query = Contract.objects.select_related(
        'proposal',
        'proposal__reservation',
        'proposal__reservation__unit',
        'proposal__reservation__unit__empreendimento',
        'proposal__reservation__lead',
        'proposal__reservation__lead__responsible',
        'proposal__reservation__lead__company'
    ).filter(status='signed')

    # ========== PARTE 2: VENDAS "COMPROU" SIMPLES ==========
    # Leads com date_of_sale preenchido (marcados como "Comprou" no chat)
    simple_sales_query = Context.objects.select_related(
        'responsible',
        'company'
    ).filter(date_of_sale__isnull=False)

    # FILTROS POR PERFIL (aplicados em ambas as queries)
    if user_role == "centrais":
        contracts = contracts_query.filter(
            proposal__reservation__lead__central=user.central
        )
        simple_sales = simple_sales_query.filter(central=user.central)
        empreendimentos = Empreendimento.objects.filter(central=user.central)

    elif user_role == "clientes":
        contracts = contracts_query.filter(
            proposal__reservation__lead__company=user.company
        )
        simple_sales = simple_sales_query.filter(company=user.company)
        # Empreendimentos disponíveis: os que existem nas vendas (contratos + Comprou)
        empreendimentos_contratos = Empreendimento.objects.filter(
            unit__reservation__proposal__contract__in=contracts
        )
        empreendimentos_comprou = Empreendimento.objects.filter(
            unit__reservation__lead__in=simple_sales
        )
        empreendimentos = (empreendimentos_contratos | empreendimentos_comprou).distinct()

    elif user_role == "operadores":
        contracts = contracts_query.filter(
            proposal__reservation__lead__responsible=user
        )
        simple_sales = simple_sales_query.filter(responsible=user)
        # Empreendimentos: apenas os que o corretor vendeu (contratos + Comprou)
        empreendimentos_contratos = Empreendimento.objects.filter(
            unit__reservation__proposal__contract__in=contracts
        )
        empreendimentos_comprou = Empreendimento.objects.filter(
            unit__reservation__lead__in=simple_sales
        )
        empreendimentos = (empreendimentos_contratos | empreendimentos_comprou).distinct()

    else:
        contracts = contracts_query.filter(
            proposal__reservation__lead__central=user.central
        )
        simple_sales = simple_sales_query.filter(central=user.central)
        empreendimentos = Empreendimento.objects.filter(central=user.central)

    # FILTRO POR EMPREENDIMENTO (agora funciona para contratos e vendas "Comprou")
    emp_filter = request.GET.get('empreendimento')
    if emp_filter:
        contracts = contracts.filter(
            proposal__reservation__unit__empreendimento__id=emp_filter
        )
        # BUG #5 CORRIGIDO: Tratamento de exceção ao buscar empreendimento
        try:
            emp = Empreendimento.objects.get(pk=int(emp_filter))
            emp_name = emp.name
            # Para "Comprou", filtrar usando a relação Reservation → Unit → Empreendimento
            from salesmanagement.models import Reservation
            leads_with_reservation_in_emp = Reservation.objects.filter(
                unit__empreendimento__id=emp_filter
            ).values_list('lead_id', flat=True)
            simple_sales = simple_sales.filter(id__in=leads_with_reservation_in_emp)
        except (Empreendimento.DoesNotExist, ValueError, TypeError):
            # Se o empreendimento não existir ou ID inválido, ignora o filtro para simple_sales
            pass

    simple_sales = simple_sales.exclude(
        id__in=contracts.values_list('proposal__reservation__lead_id', flat=True)
    )

    # ========== FILTRO POR MÊS ==========
    month_filter = request.GET.get('mes')
    if month_filter:
        try:
            year, month = map(int, month_filter.split('-'))
            contracts = contracts.filter(
                Q(
                    proposal__reservation__lead__date_of_sale__year=year,
                    proposal__reservation__lead__date_of_sale__month=month,
                )
                | Q(
                    proposal__reservation__lead__date_of_sale__isnull=True,
                    created_date__year=year,
                    created_date__month=month,
                )
            )
            simple_sales = simple_sales.filter(
                date_of_sale__year=year,
                date_of_sale__month=month
            )
        except (ValueError, AttributeError):
            pass

    # ========== UNIFICAÇÃO: Criar lista única de vendas ==========
    sales_list = []
    lead_ids_with_contracts = set()


    # Adicionar contratos assinados
    for contract in contracts:
        lead_ids_with_contracts.add(contract.proposal.reservation.lead.id)

        lead_obj = contract.proposal.reservation.lead
        effective_sale_date = lead_obj.date_of_sale or contract.created_date

        sales_list.append({
            'type': 'contract',  # Tipo: contrato completo
            'id': contract.id,
            'lead_id': contract.proposal.reservation.lead.id,
            'lead_name': contract.proposal.reservation.lead.name,
            'lead_phone': contract.proposal.reservation.lead.phone,
            'lead_email': contract.proposal.reservation.lead.email,
            'empreendimento': contract.proposal.reservation.unit.empreendimento.name,
            'unit_name': contract.proposal.reservation.unit.name,
            'unit_number': contract.proposal.reservation.unit.number,
            'responsible': contract.proposal.reservation.lead.responsible.first_name if contract.proposal.reservation.lead.responsible else 'Sem responsável',
            'sale_date': effective_sale_date,  # Data do contrato
            'sale_value': contract.proposal.valor_total_venda,  # Valor da proposta
            'created_date': effective_sale_date,
            'sale_status': lead_obj.sale_status or 'ANÁLISE SUP.',
            'sale_status_display': lead_obj.get_sale_status_display() if lead_obj.sale_status else 'ANÁLISE SUP.',
            # Dados editáveis da venda
            'sale_broker_name': lead_obj.sale_broker_name or '',
            'sale_manager_name': lead_obj.sale_manager_name or '',
            'sale_square_meters': str(lead_obj.sale_square_meters) if lead_obj.sale_square_meters else '',
            'sale_acquisition_channel': lead_obj.sale_acquisition_channel or '',
            # Dados de comissão
            'sale_commission_percent': lead_obj.sale_commission_percent or None,
            'sale_commission_value': lead_obj.sale_commission_value or None,
            # Dados Venda Fifty e Closer
            'sale_is_fifty': lead_obj.sale_is_fifty or False,
            'sale_fifty_observation': lead_obj.sale_fifty_observation or '',
            'sale_is_closer': lead_obj.sale_is_closer or False,
            'sale_closer_observation': lead_obj.sale_closer_observation or '',
        })

    # Adicionar vendas "Comprou" (excluindo leads que já têm contrato)
    # PRÉ-CARREGAR todas as reservas dos leads de uma vez (evita N+1 queries)
    from salesmanagement.models import Reservation
    simple_sale_ids = [lead.id for lead in simple_sales if lead.id not in lead_ids_with_contracts]
    reservations_map = {}
    for res in Reservation.objects.filter(
        lead_id__in=simple_sale_ids
    ).select_related('unit', 'unit__empreendimento').order_by('lead_id', '-created_date'):
        if res.lead_id not in reservations_map:
            reservations_map[res.lead_id] = res

    for lead in simple_sales:
        if lead.id not in lead_ids_with_contracts:
            # ========== BUSCAR RESERVA VINCULADA (do mapa pré-carregado) ==========
            reservation_data = None
            reservation = reservations_map.get(lead.id)
            if reservation:
                reservation_data = {
                    'unit_name': reservation.unit.name if reservation.unit else None,
                    'unit_number': reservation.unit.number if reservation.unit else None,
                    'empreendimento': reservation.unit.empreendimento.name if reservation.unit and reservation.unit.empreendimento else lead.enterprise or 'Não informado',
                    'reservation_id': str(reservation.id),
                    'reservation_status': reservation.status,
                }

            sales_list.append({
                'type': 'simple',  # Tipo: venda simples "Comprou"
                'id': lead.id,
                'lead_id': lead.id,
                'lead_name': lead.name,
                'lead_phone': lead.phone,
                'lead_email': lead.email,
                # Se tiver reserva vinculada, mostrar dados da unidade
                'empreendimento': reservation_data['empreendimento'] if reservation_data else (lead.enterprise or 'Não informado'),
                'unit_name': reservation_data['unit_name'] if reservation_data else None,
                'unit_number': reservation_data['unit_number'] if reservation_data else None,
                'reservation_id': reservation_data['reservation_id'] if reservation_data else None,
                'reservation_status': reservation_data['reservation_status'] if reservation_data else None,
                'responsible': lead.responsible.first_name if lead.responsible else 'Sem responsável',
                'sale_date': lead.date_of_sale,  # Data marcada no "Comprou"
                'sale_value': lead.selling_price,  # Valor marcado no "Comprou"
                'created_date': lead.date_of_sale,
                # Status da venda
                'sale_status': lead.sale_status or 'em_analise',
                'sale_status_display': lead.get_sale_status_display() if lead.sale_status else 'ANÁLISE SUP.',
                # Dados editáveis da venda
                'sale_broker_name': lead.sale_broker_name or '',
                'sale_manager_name': lead.sale_manager_name or '',
                'sale_square_meters': str(lead.sale_square_meters) if lead.sale_square_meters else '',
                'sale_acquisition_channel': lead.sale_acquisition_channel or '',
                # Dados de comissão
                'sale_commission_percent': lead.sale_commission_percent or None,
                'sale_commission_value': lead.sale_commission_value or None,
                # Dados Venda Fifty e Closer
                'sale_is_fifty': lead.sale_is_fifty or False,
                'sale_fifty_observation': lead.sale_fifty_observation or '',
                'sale_is_closer': lead.sale_is_closer or False,
                'sale_closer_observation': lead.sale_closer_observation or '',
            })

    # BUG #10 CORRIGIDO: Ordenar por data de venda (mais recentes primeiro) com fallback para datas None
    sales_list = sorted(sales_list, key=lambda x: x['created_date'] or datetime.min, reverse=True)

    # ========== FILTRAR APENAS DISTRATOS ==========
    sales_list = [sale for sale in sales_list if sale['sale_status'] == 'distrato']

    # ========== BUSCAR GESTORES DA EQUIPE PARA CADA VENDA ==========
    from salesmanagement.models import SaleManagerAssignment

    # PRÉ-CARREGAR corretores: montar mapa lead_id -> responsible a partir dos dados já em memória
    # Construir dicionário de contratos por id (O(n)) para evitar loop aninhado O(n²)
    contracts_by_id = {str(c.id): c for c in contracts}
    simple_sales_by_id = {lead.id: lead for lead in simple_sales}

    lead_id_to_responsible = {}
    for s in sales_list:
        if s['type'] == 'contract':
            contract_obj = contracts_by_id.get(str(s['id']))
            if contract_obj:
                lead_id_to_responsible[s['lead_id']] = contract_obj.proposal.reservation.lead.responsible
        else:
            lead_obj = simple_sales_by_id.get(s['lead_id'])
            lead_id_to_responsible[s['lead_id']] = lead_obj.responsible if lead_obj else None

    # PRÉ-CARREGAR SaleManagerAssignments em batch
    all_lead_ids = [s['lead_id'] for s in sales_list]
    assignments_map = {
        a.lead_id: a
        for a in SaleManagerAssignment.objects.filter(lead_id__in=all_lead_ids)
    }

    # PRÉ-CARREGAR gestores por company em batch (evita query por venda)
    company_ids_needed = set()
    for lead_id, corretor in lead_id_to_responsible.items():
        if corretor and corretor.company_id:
            company_ids_needed.add(corretor.company_id)

    gestores_by_company = {}
    if company_ids_needed:
        clientes_ids = set(
            User.objects.filter(
                company_id__in=company_ids_needed,
                is_active=True,
                groups__name='clientes'
            ).values_list('id', flat=True)
        )
        for u in User.objects.filter(
            company_id__in=company_ids_needed,
            is_active=True,
            id__in=clientes_ids
        ).values('id', 'first_name', 'email', 'company_id').order_by('first_name'):
            gestores_by_company.setdefault(u['company_id'], []).append(u)

    for sale in sales_list:
        corretor = lead_id_to_responsible.get(sale['lead_id'])

        if corretor and corretor.company_id:
            sale['team_managers'] = gestores_by_company.get(corretor.company_id, [])
            sale['company_name'] = corretor.company.name
            assignment = assignments_map.get(sale['lead_id'])
            sale['selected_manager_id'] = assignment.assigned_manager_id if assignment and assignment.assigned_manager else None
        else:
            sale['team_managers'] = []
            sale['company_name'] = 'Sem equipe'
            sale['selected_manager_id'] = None


    # ========== GERAR LISTA DE MESES DINAMICAMENTE ==========
    meses_pt = {
        1: 'Janeiro', 2: 'Fevereiro', 3: 'Março', 4: 'Abril',
        5: 'Maio', 6: 'Junho', 7: 'Julho', 8: 'Agosto',
        9: 'Setembro', 10: 'Outubro', 11: 'Novembro', 12: 'Dezembro'
    }

    months_list = []
    current_date = timezone.now()

    for i in range(12):
        month_date = current_date - relativedelta(months=i)
        months_list.append({
            'value': month_date.strftime('%Y-%m'),
            'label': f"{meses_pt[month_date.month]} de {month_date.year}"
        })

    # Renderiza o template com os dados unificados
    return render(request, 'pages/salesmanagement/sales/sales_distrato_list.html', {
        "user": user,
        'user_role': user_role,
        "menu": 4,
        "sales_list": sales_list,
        "empreendimentos": empreendimentos,
        "emp_selected": emp_filter,
        "months_list": months_list,
        "month_selected": month_filter,
        "total_filtered_sales": len(sales_list),
        "can_view_sale_data": can_view_sale_data,
        "can_approve_sales": user_can_approve_sales(request.user),
        "can_use_restricted_status": user_can_use_restricted_status(request.user),
        "can_edit_managers": user_can_edit_managers(request.user)
    })

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def update_sale_status(request):
    """
    Atualiza o status de uma venda com permissao de aprovacao.

    PROTEÇÃO: Apenas usuários autorizados podem executar.
    """
    user = User.getUser_by_id(request.user.pk)

    # ========== VALIDAÇÃO DE SEGURANÇA ==========
    # Reutilizar a função centralizada de permissão
    if not user_can_approve_sales(request.user):
        return JsonResponse({
            'success': False,
            'error': 'Você não tem permissão para alterar status de vendas.'
        }, status=403)
    
    try:
        lead_id = request.POST.get('lead_id')
        new_status = request.POST.get('sale_status')
        
        # Validações básicas
        if not lead_id or not new_status:
            return JsonResponse({
                'success': False,
                'error': 'Dados incompletos.'
            }, status=400)
        
        # Buscar o lead
        try:
            lead = Context.objects.get(pk=lead_id)
        except Context.DoesNotExist:
            return JsonResponse({
                'success': False,
                'error': 'Venda não encontrada.'
            }, status=404)
        
        # Validar se o status é válido
        valid_statuses = ['em_analise', 'aprovada', 'editar', 'devolvida', 'distrato', 'sicaq_futuro']
        if new_status not in valid_statuses:
            return JsonResponse({
                'success': False,
                'error': 'Status inválido.'
            }, status=400)
        
        # VALIDAÇÃO DE PERMISSÃO PARA STATUS RESTRITOS
        restricted_statuses = ['editar', 'devolvida']
        if new_status in restricted_statuses:
            if not user_can_use_restricted_status(request.user):
                return JsonResponse({
                    'success': False,
                    'error': 'Você não tem permissão para usar este status.'
                }, status=403)
        
        # Salvar no banco de dados
        old_status = lead.sale_status or 'em_analise'
        lead.sale_status = new_status
        lead.sale_status_updated_by = user
        lead.sale_status_updated_at = timezone.now()
        lead.save()
        
        # Registrar no histórico
        status_display = dict(Context.SALE_STATUS_CHOICES).get(new_status, new_status)
        ContextHistory(
            lead=lead,
            field='Status da Venda',
            change=f'Alterou de {old_status.upper()} para {status_display}',
            responsible=user.first_name
        ).save()
        
        return JsonResponse({
            'success': True,
            'message': f'Status alterado para {status_display}',
            'new_status': new_status,
            'new_status_display': status_display
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Erro ao atualizar status: {str(e)}'
        }, status=500)

def _persist_sale_commission_roles(lead, roles_json):
    if not roles_json:
        return []

    try:
        roles_data = json.loads(roles_json)
    except (json.JSONDecodeError, TypeError):
        raise ValueError('Formato inválido de commission_roles_json.')

    if not isinstance(roles_data, list):
        raise ValueError('commission_roles_json deve ser uma lista.')

    SaleCommissionRole.objects.filter(sale=lead).delete()
    warnings = []
    for role_data in roles_data:
        role_key = str(role_data.get('role_key') or '').strip()
        role_display_name = str(role_data.get('role_display_name') or '').strip()
        try:
            percentage = float(role_data.get('percentage') or 0)
        except (TypeError, ValueError):
            percentage = 0

        if not role_key:
            continue

        recipient_name = str(role_data.get('recipient_name') or '').strip()
        SaleCommissionRole.objects.create(
            sale=lead,
            role_key=role_key,
            role_display_name=role_display_name,
            percentage=percentage,
            recipient_name=recipient_name,
        )

        if percentage > 0 and not recipient_name:
            warnings.append(f'{role_display_name}: Nome Completo não preenchido')

    return warnings


def _persist_sale_commission_installments(
    lead,
    mode,
    count,
    installments_json,
):
    warnings = []
    mode = mode if mode in {'integral', 'fracionado'} else 'integral'

    try:
        count = max(1, min(int(count or 1), 5))
    except (TypeError, ValueError):
        count = 1

    if mode == 'integral':
        SaleCommissionInstallment.objects.filter(sale=lead).delete()
        return warnings

    try:
        raw_installments = json.loads(installments_json or '[]')
    except (TypeError, ValueError, json.JSONDecodeError):
        return ['JSON das parcelas da comissão inválido.']

    if not isinstance(raw_installments, list):
        return ['Parcelas da comissão devem ser uma lista.']

    raw_installments = raw_installments[:count]

    with transaction.atomic():
        SaleCommissionInstallment.objects.filter(sale=lead).delete()

        total_value = Decimal('0.00')

        for number in range(1, count + 1):
            data = next(
                (
                    item for item in raw_installments
                    if int(item.get('number', 0) or 0) == number
                ),
                {},
            )
            due_date_raw = data.get('due_date') or ''
            due_date = None
            if due_date_raw:
                try:
                    due_date = datetime.strptime(str(due_date_raw), '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            if not due_date:
                warnings.append(f'Parcela {number}: sem data de vencimento.')
            installment = SaleCommissionInstallment.objects.create(
                sale=lead,
                number=number,
                due_date=due_date,
            )

            for receivable_data in data.get('receivables') or []:
                try:
                    value = Decimal(str(receivable_data.get('value') or '0'))
                except (InvalidOperation, TypeError, ValueError):
                    value = Decimal('0.00')

                value = value.quantize(Decimal('0.01'))
                total_value += value

                SaleCommissionInstallmentReceivable.objects.create(
                    installment=installment,
                    role_key=str(receivable_data.get('role_key') or ''),
                    role_display_name=str(
                        receivable_data.get('role_display_name') or ''
                    ),
                    recipient_name=str(
                        receivable_data.get('recipient_name') or ''
                    ),
                    value=value,
                )

            has_positive = any(
                Decimal(str(item.get('value') or '0')) > 0
                for item in data.get('receivables') or []
            )
            if not has_positive:
                warnings.append(f'Parcela {number}: sem valor maior que zero.')

    calculated_value = lead.sale_commission_value or Decimal('0.00')
    if total_value != calculated_value:
        warnings.append(
            f'Soma das parcelas R$ {total_value:.2f} difere da '
            f'comissão calculada R$ {calculated_value:.2f}.'
        )

    return warnings


@login_required(login_url='/login/')
def save_sale_data(request):
    """
    Salva dados adicionais da venda (corretor, CPF, gerente, etc).
    
    PROTEÇÃO: Exige visualizacao e aprovacao; consulta isolada nao permite salvar.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método não permitido'}, status=405)
    
    user = User.getUser_by_id(request.user.pk)
    
    # ========== VALIDAÇÃO DE SEGURANÇA ==========
    if not (
        user_can_view_sale_data(request.user)
        and user_can_approve_sales(request.user)
    ):
        return JsonResponse({
            'success': False,
            'error': 'Você não tem permissão para modificar dados de vendas.'
        }, status=403)
    
    try:
        # Capturar dados do formulário
        venda_id = request.POST.get('venda_id')
        lead_id = request.POST.get('lead_id')
        tipo_venda = request.POST.get('tipo_venda')
        corretor = request.POST.get('corretor', '').strip()
        gerente = request.POST.get('gerente', '').strip()
        metros_quadrados = request.POST.get('metros_quadrados', '').strip()
        canal_aquisicao = request.POST.get('canal_aquisicao', '').strip()
        status_venda = request.POST.get('sale_status', '').strip()
        valor_unidade = request.POST.get('valor_unidade', '').strip()
        data_venda = request.POST.get('data_venda', '').strip()
        client_name = request.POST.get('cliente', '').strip()
        save_only = request.POST.get('save_only', '').strip().lower() == 'true'
        status_only = request.POST.get('status_only', '').strip().lower() == 'true'
        if (
            status_venda in ('editar', 'devolvida')
            and not user_can_use_restricted_status(request.user)
        ):
            return JsonResponse({
                'success': False,
                'error': 'Você não tem permissão para usar este status.'
            }, status=403)

        if status_only:
            valid_statuses = ['em_analise', 'aprovada', 'editar', 'devolvida', 'distrato', 'sicaq_futuro']
            if not lead_id or status_venda not in valid_statuses:
                return JsonResponse({
                    'success': False,
                    'error': 'Status da venda inválido.'
                }, status=400)

            try:
                lead = Context.objects.get(id=lead_id)
            except Context.DoesNotExist:
                return JsonResponse({
                    'success': False,
                    'error': 'Lead não encontrado.'
                }, status=404)

            status_changed = lead.sale_status != status_venda
            lead.sale_status = status_venda
            lead.sale_status_updated_by = user
            lead.sale_status_updated_at = timezone.now()
            lead.save(update_fields=['sale_status', 'sale_status_updated_by', 'sale_status_updated_at'])

            if status_changed:
                ContextHistory(
                    lead=lead,
                    field='Status da venda',
                    change=f'Status alterado para: {status_venda}',
                    responsible=user.first_name
                ).save()

            return JsonResponse({
                'success': True,
                'message': 'Status da venda salvo com sucesso!'
            })

        data_venda_obj = None
        if data_venda:
            try:
                data_venda_obj = datetime.strptime(data_venda, '%d/%m/%Y')
            except ValueError:
                return JsonResponse({
                    'success': False,
                    'error': 'Data da venda inválida. Use dd/mm/aaaa.',
                }, status=400)

        # Capturar campos Fifty/Closer
        sale_is_fifty = request.POST.get('sale_is_fifty') == 'on'
        sale_fifty_observation = request.POST.get('sale_fifty_observation', '').strip()
        sale_is_closer = request.POST.get('sale_is_closer') == 'on'
        sale_closer_observation = request.POST.get('sale_closer_observation', '').strip()

        save_warnings = []

        commission_payment_mode = request.POST.get('commission_payment_mode', 'integral').strip()
        commission_installments_raw = request.POST.get('commission_installments', '1').strip()
        commission_installments_json = request.POST.get('commission_installments_json', '').strip()

        try:
            commission_installments = max(1, min(int(commission_installments_raw), 5))
        except ValueError:
            commission_installments = 1

        # Validações básicas
        if not venda_id or not lead_id or not tipo_venda:
            return JsonResponse({
                'success': False,
                'error': 'Dados incompletos.'
            }, status=400)

        if save_only:
            required_save_fields = {
                'corretor': corretor,
                'cliente': request.POST.get('cliente', '').strip(),
                'telefone_cliente': request.POST.get('telefone_cliente', '').strip(),
                'email_cliente': request.POST.get('email_cliente', '').strip(),
                'empreendimento': request.POST.get('empreendimento', '').strip(),
                'unidade': request.POST.get('unidade', '').strip(),
                'valor_unidade': valor_unidade,
                'data_venda': data_venda,
            }
            missing_save_fields = [
                field_name for field_name, field_value in required_save_fields.items()
                if not field_value
            ]
            if missing_save_fields:
                return JsonResponse({
                    'success': False,
                    'error': 'Preencha todos os dados essenciais da venda antes de salvar.'
                }, status=400)

        # Avisos de preenchimento não bloqueiam o salvamento dos demais dados.
        if sale_is_fifty and not sale_fifty_observation:
            save_warnings.append('A Venda Fifty foi marcada sem observação.')

        if sale_is_closer and not sale_closer_observation:
            save_warnings.append('A Venda Closer foi marcada sem observação.')
        
        # Buscar o lead para salvar os dados
        try:
            lead = Context.objects.get(id=lead_id)
        except Context.DoesNotExist:
            return JsonResponse({
                'success': False,
                'error': 'Lead não encontrado.'
            }, status=404)
        
        # ========== CAPTURAR VALORES ORIGINAIS PARA AUDITORIA ==========
        valor_antigo_data = lead.date_of_sale.strftime('%d/%m/%Y') if lead.date_of_sale else 'N/A'
            
        # Converter metragem (aceita formato com ponto decimal)
        sale_square_meters = None
        if metros_quadrados:
            if ',' in metros_quadrados:
                metros_quadrados = metros_quadrados.replace('.', '').replace(',', '.')
            try:
                sale_square_meters = float(metros_quadrados)
            except (TypeError, ValueError):
                save_warnings.append('A metragem informada é inválida e não foi registrada.')
        
        # Salvar dados no lead
        lead.sale_broker_name = corretor if corretor else None
        lead.sale_manager_name = gerente if gerente else None
        lead.sale_square_meters = sale_square_meters
        lead.sale_acquisition_channel = canal_aquisicao if canal_aquisicao else None

        # Salvar campos Fifty/Closer
        lead.sale_is_fifty = sale_is_fifty
        lead.sale_fifty_observation = sale_fifty_observation if sale_fifty_observation else None
        lead.sale_is_closer = sale_is_closer
        lead.sale_closer_observation = sale_closer_observation if sale_closer_observation else None

        # ========== ATUALIZAR VALOR DA UNIDADE (APENAS VENDAS SIMPLES) ==========
        if tipo_venda == 'simple' and valor_unidade:
            # Converter valor do formato brasileiro para decimal
            try:
                valor_unidade_limpo = valor_unidade.replace('R$', '').replace('.', '').replace(',', '.').strip()
                valor_unidade_float = float(valor_unidade_limpo)
                
                if valor_unidade_float > 0:
                    lead.selling_price = valor_unidade_float
            except (ValueError, TypeError):
                # Se houver erro na conversão, ignora e mantém o valor atual
                pass
# ========== ATUALIZAR DATA DA VENDA (APENAS VENDAS SIMPLES) ==========
        if data_venda_obj is not None:
            try:
                # Converter data do formato brasileiro dd/mm/yyyy para datetime
                data_venda_obj = datetime.strptime(data_venda, '%d/%m/%Y')
                lead.date_of_sale = data_venda_obj
            except ValueError:
                # Se houver erro na conversão, ignora e mantém o valor atual
                pass
        
        # Salvar status da venda (se fornecido e válido)
        if status_venda:
            valid_statuses = ['em_analise', 'aprovada', 'editar', 'devolvida', 'distrato', 'sicaq_futuro']
            if status_venda in valid_statuses:
                lead.sale_status = status_venda
                lead.sale_status_updated_by = user
                lead.sale_status_updated_at = timezone.now()
        
        # ========== VINCULAR CONDITION "Comprou" PARA VENDAS SIMPLES ==========
        # Se for venda simples e ainda não tiver condition principal, vincular "Comprou"
        if tipo_venda == 'simple' and not lead.condition:
            try:
                from chats.models import Condition
                comprou_condition = Condition.objects.get(name="Comprou")
                lead.condition = comprou_condition
                lead.end_condition = comprou_condition
                
                # ========== ATUALIZAR STATUS DO ÍCONE ==========
                # Verificar se data e valor estão preenchidos para definir o ícone
                if data_venda and valor_unidade:
                    # Converter valor para verificar se é válido
                    try:
                        valor_convertido = float(valor_unidade.replace('R$', '').replace('.', '').replace(',', '.').strip())
                        if valor_convertido > 0:
                            lead.status = '3'  # Concluído (ícone verde)
                        else:
                            lead.status = '2'  # Em andamento (ícone amarelo)
                    except (ValueError, TypeError):
                        lead.status = '2'  # Em andamento (ícone amarelo)
                else:
                    lead.status = '2'  # Em andamento (ícone amarelo)
                
                # Criar histórico se ainda não existir para esta alteração
                ContextHistory(
                    lead=lead,
                    field='Status',
                    change=f'Venda Registrada - Status: Comprou (Data: {data_venda or "Não informada"}, Valor: {valor_unidade or "Não informado"})',
                    responsible=user.first_name		
                ).save()
                
                print(f"✅ Condition 'Comprou' vinculado ao lead {lead.pk} com status {lead.status} via save_sale_data")
                
            except Condition.DoesNotExist:
                print(f"⚠️ Condition 'Comprou' não encontrado no sistema")
                # Se não encontrar o condition, não impede o salvamento
                pass
            except Exception as e:
                print(f"⚠️ Erro ao vincular condition 'Comprou' em save_sale_data: {e}")
                # Log erro mas não impede o salvamento
                pass
        
        # ========== ATUALIZAR ÍCONE SE JÁ FOR "Comprou" ==========
        # Se o lead já tem condition "Comprou", verificar se precisa atualizar o ícone
        elif tipo_venda == 'simple' and lead.condition and lead.condition.name == "Comprou":
            status_anterior = lead.status
            # Verificar se data e valor estão completos para atualizar o ícone
            if data_venda and valor_unidade:
                try:
                    valor_convertido = float(valor_unidade.replace('R$', '').replace('.', '').replace(',', '.').strip())
                    if valor_convertido > 0:
                        lead.status = '3'  # Concluído (ícone verde)
                    else:
                        lead.status = '2'  # Em andamento (ícone amarelo)
                except (ValueError, TypeError):
                    lead.status = '2'  # Em andamento (ícone amarelo)
            else:
                lead.status = '2'  # Em andamento (ícone amarelo)
            
            # Se o status mudou, criar histórico
            if status_anterior != lead.status:
                ContextHistory(
                    lead=lead,
                    field='Situação',
                    change='Status Atualizado',
                    responsible=user.first_name
                ).save()
                print(f"🔄 Ícone do lead {lead.pk} atualizado para status {lead.status}")

        # ========== PROCESSAR COMISSÃO ==========
        commission_percent = request.POST.get('sale_commission_percent', '').strip()

        if commission_percent:
            # Remover símbolo % se o usuário digitou (ex: "5%" vira "5")
            commission_percent = commission_percent.replace('%', '').replace(',', '.')

            try:
                # Converter para decimal
                commission_percent_float = float(commission_percent)

                # Obter valor da venda CORRETO baseado no tipo de venda
                sale_value = 0.0

                if tipo_venda == 'contract':
                    # Venda via contrato: buscar valor da proposta
                    try:
                        # Buscar o contrato associado a esta venda
                        contract = Contract.objects.get(id=venda_id)
                        if contract.proposal and contract.proposal.valor_total_venda:
                            sale_value = float(contract.proposal.valor_total_venda)
                    except (Contract.DoesNotExist, ValueError, TypeError):
                        # Se não encontrar contrato ou erro, fallback para selling_price
                        if lead.selling_price:
                            sale_value = float(lead.selling_price)
                else:
                    # Venda simples ("Comprou"): usar selling_price
                    if lead.selling_price:
                        sale_value = float(lead.selling_price)

                # Calcular valor da comissão: (percentual / 100) × valor_da_venda
                commission_value_float = (commission_percent_float / 100.0) * sale_value

                # Salvar no banco
                lead.sale_commission_percent = commission_percent_float
                lead.sale_commission_value = commission_value_float

            except (ValueError, TypeError) as e:
                # Se houver erro na conversão, não salva a comissão
                pass

        # ========== PROCESSAR TABELA DE COMISSÃO SELECIONADA ==========
        if 'selected_commission_table_id' in request.POST:
            selected_table_id_raw = request.POST.get('selected_commission_table_id', '').strip()
            if selected_table_id_raw in ('', '0', 'null', 'none'):
                lead.selected_commission_table = None
            else:
                try:
                    tbl = EmpreendimentoCommissionTable.objects.get(pk=int(selected_table_id_raw))
                    lead.selected_commission_table = tbl
                except (EmpreendimentoCommissionTable.DoesNotExist, ValueError, TypeError):
                    pass

        # ========== PROCESSAR COMISSÕES E RESPONSÁVEIS ==========
        commission_roles_json = request.POST.get('commission_roles_json', '').strip()
        if commission_roles_json:
            try:
                role_warnings = _persist_sale_commission_roles(
                    lead,
                    commission_roles_json,
                )
                save_warnings.extend([
                    'Responsáveis da comissão: ' + warning
                    for warning in role_warnings
                ])
            except ValueError as exc:
                save_warnings.append(str(exc))

        # ========== PROCESSAR PARCELAS DA COMISSÃO ==========
        try:
            installment_warnings = _persist_sale_commission_installments(
                lead,
                commission_payment_mode,
                commission_installments,
                commission_installments_json,
            )
            if installment_warnings:
                save_warnings.extend(
                    f'Parcelas da comissão: {warning}'
                    for warning in installment_warnings
                )
        except (ValueError, Context.DoesNotExist) as exc:
            save_warnings.append(f'Parcelas da comissão: {exc}')

        lead.save()
        
        # ========== AUDITORIA SIMPLIFICADA - APENAS DATA DA VENDA ==========
        if data_venda_obj is not None and data_venda != valor_antigo_data:
            field_name = "DATA DA VENDA"
            ContextHistory(
                lead=lead,
                field=field_name,
                change=f"Alterado - {field_name}: '{valor_antigo_data}' → '{data_venda}' por {user.first_name}",
                responsible=user.first_name
            ).save()
        
        if save_warnings:
            try:
                ContextHistory(
                    lead=lead,
                    field='Venda',
                    change='Dados salvos com pendências: ' + ' | '.join(save_warnings),
                    responsible=user.first_name
                ).save()
            except Exception:
                logger.exception("Falha ao registrar pendências no histórico do lead %s", lead.pk)

        return JsonResponse({
            'success': True,
            'message': 'Dados salvos com sucesso!' if not save_warnings else 'Dados salvos com pendências.',
            'warning': ' | '.join(save_warnings) if save_warnings else ''
        })
        
    except ValueError as e:
        return JsonResponse({
            'success': False,
            'error': f'Erro no formato dos dados: {str(e)}'
        }, status=400)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Erro ao salvar: {str(e)}'
        }, status=500)


@login_required(login_url='/login/')
@login_required(login_url='/login/')
@require_http_methods(['POST'])
def approve_sale(request):
    """
    Aprova uma ou multiplas vendas mediante permissao de aprovacao.
    
    Aceita dois modos:
    1. SINGLE: lead_id (aprova uma venda)
    2. BATCH: lead_ids (aprova múltiplas vendas em lote)
    
    PROTEÇÃO: Validação de permissão no backend usando função centralizada.
    """
    user = User.getUser_by_id(request.user.pk)
    
    # ========== VALIDAÇÃO DE SEGURANÇA ==========
    if not user_can_approve_sales(request.user):
        return JsonResponse({
            'success': False,
            'error': 'Você não tem permissão para aprovar vendas.'
        }, status=403)
    
    try:
        # MODO 1: Aprovação individual (lead_id)
        lead_id = request.POST.get('lead_id')
        
        # MODO 2: Aprovação em lote (lead_ids - JSON array)
        lead_ids_json = request.POST.get('lead_ids')
        
        leads_to_approve = []
        
        # Determinar modo de operação
        if lead_ids_json:
            # BATCH: Múltiplas vendas
            try:
                lead_ids = json.loads(lead_ids_json)
                if not isinstance(lead_ids, list) or len(lead_ids) == 0:
                    return JsonResponse({
                        'success': False,
                        'error': 'Lista de vendas inválida.'
                    }, status=400)
                
                # Buscar todos os leads de uma vez (otimização)
                leads_to_approve = Context.objects.filter(id__in=lead_ids)
                
                if leads_to_approve.count() != len(lead_ids):
                    return JsonResponse({
                        'success': False,
                        'error': 'Alguns leads não foram encontrados.'
                    }, status=404)
                    
            except json.JSONDecodeError:
                return JsonResponse({
                    'success': False,
                    'error': 'Formato de dados inválido.'
                }, status=400)
                
        elif lead_id:
            # SINGLE: Uma venda
            try:
                lead = Context.objects.get(id=lead_id)
                leads_to_approve = [lead]
            except Context.DoesNotExist:
                return JsonResponse({
                    'success': False,
                    'error': 'Venda não encontrada.'
                }, status=404)
        else:
            return JsonResponse({
                'success': False,
                'error': 'Nenhuma venda identificada para aprovação.'
            }, status=400)

        # Para aprovação individual, salvar os responsáveis de comissão enviados no modal.
        commission_roles_json = request.POST.get('commission_roles_json', '').strip()
        commission_payment_mode = request.POST.get('commission_payment_mode', 'integral').strip()
        commission_installments_raw = request.POST.get('commission_installments', '1').strip()
        commission_installments_json = request.POST.get('commission_installments_json', '').strip()

        if not lead_ids_json and lead_id:
            try:
                lead_for_persist = Context.objects.get(id=lead_id)

                if commission_roles_json:
                    role_warnings = _persist_sale_commission_roles(
                        lead_for_persist,
                        commission_roles_json,
                    )
                    if role_warnings:
                        return JsonResponse({
                            'success': False,
                            'error': (
                                'Pendências nos responsáveis da comissão: ' +
                                '; '.join(role_warnings) +
                                '. Use SALVAR para completar os dados.'
                            ),
                        }, status=400)

                try:
                    commission_installments = max(1, min(int(commission_installments_raw), 5))
                except ValueError:
                    commission_installments = 1

                _persist_sale_commission_installments(
                    lead_for_persist,
                    commission_payment_mode,
                    commission_installments,
                    commission_installments_json,
                )
            except (Context.DoesNotExist, ValueError) as exc:
                return JsonResponse({
                    'success': False,
                    'error': f'Dados dos responsáveis/parcelas inválidos: {exc}',
                }, status=400)

        # ========== APROVAR TODAS AS VENDAS ==========
        approved_count = 0
        now = timezone.now()
        for lead in leads_to_approve:
            was_approved = bool(lead.sale_approved)
            lead.sale_status = 'aprovada'  # Atualiza o status visível na tela
            lead.sale_status_updated_by = user
            lead.sale_status_updated_at = now
            lead.sale_approved = True
            lead.sale_approved_by = user
            lead.sale_approved_date = now
            lead.save()
            
            # ========== ATUALIZAR STATUS DA UNIDADE PARA "VENDIDA" ==========
            # Reutiliza a mesma lógica usada em sales_list para buscar a unidade
            try:
                # Buscar reserva vinculada ao lead (mesma lógica da linha 4096)
                reservation = Reservation.objects.filter(lead=lead).first()
                
                if reservation and reservation.unit:
                    unit = reservation.unit
                    
                    # Validação: verificar se a unidade já não está vendida para outro lead
                    other_reservations = Reservation.objects.filter(
                        unit=unit,
                        lead__sale_approved=True
                    ).exclude(lead=lead)
                    
                    if not other_reservations.exists():
                        # Unidade pode ser marcada como vendida
                        unit.status = 'vendida'
                        unit.save()
                        
                        # Registrar no histórico
                        ContextHistory(
                            lead=lead,
                            field='Status Unidade',
                            change=f'Unidade {unit.name} - Nº {unit.number} marcada como VENDIDA no empreendimento {unit.empreendimento.name}',
                            responsible=user.first_name
                        ).save()
                    else:
                        # Unidade já vendida para outro lead - registrar aviso
                        ContextHistory(
                            lead=lead,
                            field='Status Unidade',
                            change=f'AVISO: Unidade {unit.name} - Nº {unit.number} já está vendida para outro lead',
                            responsible=user.first_name
                        ).save()
                        
            except Exception as e:
                # Registrar erro mas não bloquear a aprovação
                ContextHistory(
                    lead=lead,
                    field='Status Unidade',
                    change=f'Erro ao atualizar status da unidade: {str(e)}',
                    responsible=user.first_name
                ).save()
            
            # Registrar no histórico
            ContextHistory(
                lead=lead,
                field='Status Venda',
                change=f'Venda aprovada por {user.first_name}',
                responsible=user.first_name
            ).save()

            approved_count += 1
        
        # Mensagem de sucesso
        if approved_count == 1:
            message = f'Venda aprovada com sucesso por {user.first_name}!'
        else:
            message = f'{approved_count} vendas aprovadas com sucesso por {user.first_name}!'

        
        return JsonResponse({
            'success': True,
            'message': message,
            'approved_count': approved_count
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Erro ao aprovar: {str(e)}'
        }, status=500)


@login_required(login_url='/login/')
@require_http_methods(['POST'])
def delete_sale(request):
    """
    Exclui o registro de venda de um lead (apenas usuários com permissão de aprovar).
    
    A exclusão limpa todos os campos relacionados à venda do lead,
    mas NÃO deleta o lead do sistema.
    
    REGRAS:
    - Apenas usuários com permissão can_approve_sales podem excluir
    - Não é possível excluir vendas já aprovadas
    """
    user = User.getUser_by_id(request.user.pk)
    
    # ========== VALIDAÇÃO DE SEGURANÇA ==========
    if not user_can_approve_sales(request.user):
        return JsonResponse({
            'success': False,
            'error': 'Você não tem permissão para excluir vendas.'
        }, status=403)
    
    try:
        lead_id = request.POST.get('lead_id')
        
        if not lead_id:
            return JsonResponse({
                'success': False,
                'error': 'ID da venda não informado.'
            }, status=400)
        
        # Buscar lead/venda
        try:
            lead = Context.objects.get(id=lead_id)
        except Context.DoesNotExist:
            return JsonResponse({
                'success': False,
                'error': 'Venda não encontrada.'
            }, status=404)
        
        # ========== VALIDAÇÃO DE STATUS ==========
        if lead.sale_status == 'aprovada':
            return JsonResponse({
                'success': False,
                'error': 'Não é possível excluir uma venda já aprovada.'
            }, status=400)
        
        # ========== EXCLUIR DADOS DA VENDA ==========
        # Limpa todos os campos relacionados à venda
        lead.date_of_sale = None
        lead.selling_price = None
        lead.sale_status = None
        lead.sale_broker_name = None
        lead.sale_manager_name = None
        lead.sale_square_meters = None
        lead.sale_acquisition_channel = None
        lead.sale_approved = False
        lead.sale_approved_by = None
        lead.sale_approved_date = None
        lead.sale_commission_percent = None
        lead.sale_commission_value = None
        lead.sale_status_updated_by = None
        lead.sale_status_updated_at = None
        
        # Reverter condition e status do lead
        lead.condition = None
        lead.end_condition = None
        lead.status = '2'  # Ícone amarelo — indica intervenção

        # Excluir também roles de comissão customizadas da venda
        SaleCommissionRole.objects.filter(sale=lead).delete()

        lead.save()
        
        # ========== REGISTRAR NO HISTÓRICO ==========
        ContextHistory(
            lead=lead,
            field='Venda',
            change=f'Registro de venda excluído por {user.first_name}',
            responsible=user.first_name
        ).save()
        
        return JsonResponse({
            'success': True,
            'message': 'Venda excluída com sucesso!'
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Erro ao excluir venda: {str(e)}'
        }, status=500)


@login_required(login_url='/login/')
@require_http_methods(['POST'])
def assign_sale_manager(request):
	"""
	Endpoint para atribuir um gestor a uma venda.
	
	Apenas usuários com permissão can_edit_managers podem usar.
	Valida que o gestor pertence à mesma equipe do corretor.
	"""
	user = User.getUser_by_id(request.user.pk)
	
	# ========== VALIDAÇÃO DE SEGURANÇA ==========
	if not user_can_edit_managers(request.user):
		return JsonResponse({
			'success': False,
			'error': 'Você não tem permissão para editar gestores de vendas.'
		}, status=403)
	
	try:
		from salesmanagement.models import SaleManagerAssignment
		
		lead_id = request.POST.get('lead_id')
		manager_id = request.POST.get('manager_id')
		
		if not lead_id or not manager_id:
			return JsonResponse({
				'success': False,
				'error': 'Lead ID e Manager ID são obrigatórios.'
			}, status=400)
		
		# Buscar lead/venda
		try:
			lead = Context.objects.select_related('responsible', 'responsible__company').get(id=lead_id)
		except Context.DoesNotExist:
			return JsonResponse({
				'success': False,
				'error': 'Venda não encontrada.'
			}, status=404)
		
		# Buscar gestor
		try:
			manager = User.objects.filter(groups__name='clientes').get(id=manager_id, is_active=True)
		except User.DoesNotExist:
			return JsonResponse({
				'success': False,
				'error': 'Gestor não encontrado ou inativo.'
			}, status=404)
		
		# ========== VALIDAÇÃO: Gestor deve pertencer à mesma equipe do corretor ==========
		if lead.responsible:
			if not lead.responsible.company:
				return JsonResponse({
					'success': False,
					'error': 'O corretor desta venda não está vinculado a nenhuma equipe.'
				}, status=400)
			
			if lead.responsible.company.id != manager.company.id:
				return JsonResponse({
					'success': False,
					'error': f'O gestor {manager.first_name} não pertence à equipe {lead.responsible.company.name}.'
				}, status=400)
		else:
			return JsonResponse({
				'success': False,
				'error': 'Esta venda não possui corretor responsável.'
			}, status=400)
		
		# Salvar ou atualizar atribuição
		assignment, created = SaleManagerAssignment.objects.update_or_create(
			lead=lead,
			defaults={
				'assigned_manager': manager,
				'assigned_by': user
			}
		)
		
		action = 'atribuído' if created else 'atualizado'
		
		return JsonResponse({
			'success': True,
			'message': f'✅ Gestor {manager.first_name} {action} com sucesso!',
			'manager_name': manager.first_name,
			'manager_id': manager.id
		})
		
	except Exception as e:
		return JsonResponse({
			'success': False,
			'error': f'Erro ao atribuir gestor: {str(e)}'
		}, status=500)
