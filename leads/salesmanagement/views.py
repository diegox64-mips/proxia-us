import simplejson as json
from django.utils import timezone

from django.shortcuts import render
from django.http import JsonResponse, HttpResponseRedirect

from django.core.cache import cache
from django.shortcuts import redirect

from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes
from rest_framework.authentication import SessionAuthentication, BasicAuthentication

from salesmanagement.models import DocumentationAnalysis
from salesmanagement.models import BidderPAC
from salesmanagement.models import Block as EmpreendimentoBlock
from salesmanagement.models import Unit
from salesmanagement.models import Reservation
from salesmanagement.models import Proposal
from salesmanagement.models import Contract, ContractDocuments
from salesmanagement.models import LeadDocuments
from salesmanagement.models import DocumentType
from salesmanagement.models import ProposalValues
from salesmanagement.models import AnalysisReservation

from .models import SaleStatus

from salesmanagement.tasks import generate_proposal_pdf

from providers.models import Notifications

from chats.models import Context
from chats.models import ContextHistory

from clients.models import User

from pages.helper import upload_archive, upload_file_to_bucket_path

from datetime import datetime, date

from django.http import HttpResponse
from django.http import JsonResponse
from django.http import HttpResponseRedirect
from django.db.models import Q
from django.db import transaction


def _find_documentation_analysis_for_lead(lead):
	"""Análise de crédito vinculada ao lead: FK direta, M2M ou reserva legacy."""
	analysis = DocumentationAnalysis.objects.filter(lead=lead).order_by('-created_date').first()
	if analysis:
		return analysis
	for res in Reservation.objects.filter(lead=lead).order_by('-created_date'):
		analysis = DocumentationAnalysis.objects.filter(reservations=res).first()
		if analysis:
			return analysis
		analysis = DocumentationAnalysis.objects.filter(reservation=res).first()
		if analysis:
			return analysis
	return None


def _attach_reservation_to_credit_analysis(analysis, reservation, lead):
	"""Inclui a reserva na análise (M2M + legacy) sem duplicar vínculo."""
	if AnalysisReservation.objects.filter(analysis=analysis, reservation=reservation).exists():
		needs_save = False
		if not analysis.lead_id:
			analysis.lead = lead
			needs_save = True
		if not analysis.reservation_id:
			analysis.reservation = reservation
			needs_save = True
		if needs_save:
			analysis.save(update_fields=['lead', 'reservation'])
		return
	AnalysisReservation.objects.create(analysis=analysis, reservation=reservation, is_primary=False)
	if not AnalysisReservation.objects.filter(analysis=analysis, is_primary=True).exists():
		AnalysisReservation.objects.filter(analysis=analysis, reservation=reservation).update(is_primary=True)
	update_fields = []
	if not analysis.lead_id:
		analysis.lead = lead
		update_fields.append('lead')
	if not analysis.reservation_id:
		analysis.reservation = reservation
		update_fields.append('reservation')
	if update_fields:
		analysis.save(update_fields=update_fields)


def _detach_reservation_from_credit_analyses(reservation):
	"""Antes de apagar a reserva: ajusta análise (M2M, primária, FK legacy). O CASCADE remove o vínculo no through."""
	res_pk = reservation.pk
	analyses = DocumentationAnalysis.objects.filter(
		Q(reservation_id=res_pk) | Q(reservations__pk=res_pk)
	).distinct()

	for analysis in analyses:
		others_m2m = analysis.reservations.exclude(pk=res_pk)
		next_res = others_m2m.first()

		was_primary = AnalysisReservation.objects.filter(
			analysis=analysis, reservation_id=res_pk, is_primary=True
		).exists()
		if was_primary:
			AnalysisReservation.objects.filter(analysis=analysis, reservation_id=res_pk).update(is_primary=False)
			promote = AnalysisReservation.objects.filter(analysis=analysis).exclude(
				reservation_id=res_pk
			).order_by('created_date').first()
			if promote:
				promote.is_primary = True
				promote.save(update_fields=['is_primary'])

		if analysis.reservation_id == res_pk:
			analysis.reservation = next_res
			analysis.save(update_fields=['reservation'])


@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_unit(request, id):
	user = User.getUser_by_id(request.user.pk)	

	unit = Unit.objects.get(empreendimento__central=user.central, pk=id)
	return JsonResponse({ "unit": {
		"id": unit.pk,
		"name": unit.name,
		"block": {
			"id": unit.block.id,
			"name": unit.block.name
		},
		"number": unit.number,
		"floor": unit.floor,
		"total_area": unit.total_area,
		"price": unit.price,
		"average_price": unit.average_price,
		"status": unit.status,
		"characteristics": unit.characteristics
	}}, safe=False)

@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_block(request, id):
	user = User.getUser_by_id(request.user.pk)	

	unit = EmpreendimentoBlock.objects.get(empreendimento__central=user.central, pk=id)
	return JsonResponse({ "block": {
		"id": unit.pk,
		"name": unit.name
	}}, safe=False)

@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_empreendimento_units(request, id):
	user = User.getUser_by_id(request.user.pk)

	units_filter = (
		Unit.objects
		.filter(empreendimento__central=user.central, empreendimento__pk=id)
		.exclude(status__in=["vendida", "desativada"])
		.order_by("number")
	)
	units = [{
		"id": u.pk,
		"name": f"{u.name} - número {u.number} - {u.floor} andar, {u.total_area}m2"
	} for u in units_filter]

	return HttpResponse(json.dumps(units), content_type='application/json')

@login_required(login_url='/login/')
@require_http_methods(['GET'])
def get_empreendimento_blocks(request, id):
	blocks_filter = EmpreendimentoBlock.objects.filter(empreendimento__pk=id).order_by("name")
	blocks = [{
		"id": u.pk,
		"name": u.name
	} for u in blocks_filter]

	return HttpResponse(json.dumps(blocks), content_type='application/json')

@login_required(login_url='/login/')
@api_view(['DELETE'])
@authentication_classes([SessionAuthentication])
def reservation_delete(request, id):
	user = User.getUser_by_id(request.user.pk)

	if request.method == "DELETE" and user.get_role == "clientes":
		with transaction.atomic():
			reservation = Reservation.objects.select_for_update().filter(id=id).first()
			if not reservation:
				return JsonResponse({'status': False, 'error': 'Reserva não encontrada'}, status=status.HTTP_404_NOT_FOUND)
			lead = reservation.lead

			# NÃO mexer em unit.status — outras reservas (double-booking)
			# podem existir e a unidade pode estar 'reservada' por outro lead.

			_detach_reservation_from_credit_analyses(reservation)

			ContextHistory(lead=lead, field='Responsavel', change=f"Removeu a pré-reserva para unidade: {reservation.unit.name} - {reservation.unit.number}", responsible=user.first_name).save()

			reservation.delete()

		return JsonResponse({'status': True, "context": str(lead.pk)}, status=status.HTTP_200_OK)

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def create_reservation(request):
	user = User.getUser_by_id(request.user.pk)
	is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

	try:
		unit = Unit.objects.get(
			empreendimento__central=user.central,
			pk=request.POST.get("unit"),
		)
	except Unit.DoesNotExist:
		if is_ajax:
			return JsonResponse({'sucesso': False, 'mensagem': 'Unidade inválida.'}, status=404)
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	# Trava: unidade vendida ou desativada não pode receber novo pré-cadastro.
	BLOCKED_STATUSES = {
		"vendida": f"Unidade {unit.name} já foi vendida.",
		"desativada": f"Unidade {unit.name} está desativada.",
	}
	if unit.status in BLOCKED_STATUSES:
		msg = BLOCKED_STATUSES[unit.status]
		if is_ajax:
			return JsonResponse({'sucesso': False, 'mensagem': msg}, status=409)
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	lead = Context.objects.get(pk=request.POST.get('lead'), central=user.central)

	reservation = Reservation(unit=unit, lead=lead, status="approved")
	reservation.save()

	# IMPORTANTE: NÃO mexer em unit.status. A unidade permanece como está
	# (pode ser 'ativa' OU 'reservada' — ambas permitem novos pré-cadastros
	# por decisão de negócio).

	existing_analysis = _find_documentation_analysis_for_lead(lead)
	if existing_analysis:
		_attach_reservation_to_credit_analysis(existing_analysis, reservation, lead)

	ContextHistory(
		lead=lead, field='Responsavel',
		change=f"Pré-reservou uma unidade: {unit.name}",
		responsible=user.first_name,
	).save()

	if is_ajax:
		return JsonResponse({
			'sucesso': True,
			'reservation_id': str(reservation.id),
			'lead_id': str(lead.pk),
		})
	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def create_analysis(request):
	user = User.getUser_by_id(request.user.pk)

	if user.central.type != "b2b":
		return HttpResponseRedirect('/blog/')
	
	if request.POST and not request.FILES:
		# Get all reservations for this lead
		lead_id = request.POST.get("lead_id")
		lead = Context.objects.get(pk=lead_id)
		reservations = Reservation.objects.filter(lead=lead)
		
		payment_type = request.POST.get('payment_type')
		responsible = request.POST.get('user_analysis', None)
		if not responsible:
			responsible = User.objects.filter(central=user.central, groups__name='credito').order_by("?").first()
		else:
			responsible = User.objects.get(pk=request.POST.get('user_analysis'))
		
		# Check if there's already an analysis for any of these reservations
		existing_analysis = None
		for res in reservations:
			analysis = DocumentationAnalysis.objects.filter(reservations=res).first()
			if analysis:
				existing_analysis = analysis
				break
		
		if existing_analysis:
			# Add any new reservations to the existing analysis
			for res in reservations:
				if res not in existing_analysis.reservations.all():
					existing_analysis.reservations.add(res)
					# Set the first reservation as primary if none exists
					if not AnalysisReservation.objects.filter(analysis=existing_analysis, is_primary=True).exists():
						AnalysisReservation.objects.create(analysis=existing_analysis, reservation=res, is_primary=True)
			analysis = existing_analysis
		else:
			# Create new analysis with all reservations
			analysis = DocumentationAnalysis.objects.create(
				responsible=responsible,
				status="waiting_documents",
				payment_type=payment_type,
				lead=lead,
			)
			analysis.reservations.set(reservations)
			
			# # Set the first reservation as primary
			# if reservations.exists():
			# 	AnalysisReservation.objects.create(analysis=analysis, reservation=reservations.first(), is_primary=True)
			
			# Create bidder for the analysis
			BidderPAC(documentation=analysis, name=lead.name, phone=lead.phone, email=lead.email, classification="principal").save()
			ContextHistory(lead=lead, field='Responsavel', change="Solicitou documentação para o cliente", responsible=user.first_name).save()
		
		print (analysis.payment_type)

		return redirect(f"/chat/{lead.pk}/")

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def analysis_check(request, id):
	user = User.getUser_by_id(request.user.pk)

	if user.central.type != "b2b":
		return HttpResponseRedirect('/blog/')
	
	if request.POST and not request.FILES:
		analysis = DocumentationAnalysis.objects.get(id=id)
		analysis.status = "in_progress"
		analysis.save()

		# Prefer the analysis.lead (permanent link). Fallback to first reservation's lead for legacy analyses.
		lead = analysis.lead
		if not lead:
			first_reservation = analysis.reservations.first()
			lead = first_reservation.lead if first_reservation else None

		if lead:
			ContextHistory(lead=lead, field='Responsavel', change="Enviou documentação para análise de crédito", responsible=user.first_name).save()
			Notifications(central=user.central, company=user.company, user=user, title="Nova análise de crédito", description="Enviou documentação para análise de crédito", link=f"/salesmanagement/credit/analysis/{analysis.pk}/", not_type="normal_link", publish_date=timezone.now()).save()

			return redirect(f"/chat/{lead.pk}/")
		else:
			# Handle case where no lead can be resolved
			return HttpResponseRedirect('/blog/')

	if request.POST and request.FILES:
		analysis = DocumentationAnalysis.objects.get(id=id)

		bidder = BidderPAC.objects.get(id=request.POST.get("bidder"))
		doc_type = DocumentType.objects.get(id=request.POST.get("doc_type"))

		for f in request.FILES.getlist('file'):
			doc = LeadDocuments(bidder=bidder, doc_type=doc_type, document=".", source=upload_archive(f, True))
			doc.save()

			if analysis.status == "approved" or analysis.status == "conditioned":
				doc.status = "document_accepted"
				doc.save()
			

		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def analysis_bidder(request):
	user = User.getUser_by_id(request.user.pk)

	if user.central.type != "b2b":
		return HttpResponseRedirect('/blog/')
	
	analysis = DocumentationAnalysis.objects.get(id=request.POST.get("analysis"))
	BidderPAC(documentation=analysis, name=request.POST.get("name"), phone=request.POST.get("phone"), email=request.POST.get("email"), classification="secondary").save()

	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))
		
def replace_mask_money(value):
	if value:
		return value.replace("R$ ", "").replace(".", "").replace(",", ".")
	return 0.0

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def bidder_details(request, id):
	user = User.getUser_by_id(request.user.pk)

	if user.central.type != "b2b":
		return HttpResponseRedirect('/blog/')
	bidder = BidderPAC.objects.get(id=id)
	bidder.delete()
	
	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login')
@require_http_methods(['GET'])
def analysis_document(request, id):
	user = User.getUser_by_id(request.user.pk)

	document = LeadDocuments.objects.get(id=id)

	if request.GET.get("status") == 'document_rejected':

		document.status = "document_rejected"
		document.save()

	if request.GET.get("status") == 'delete':
		document.delete()

	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def create_proposal(request):
	reservation = Reservation.objects.get(id=request.POST.get("reservation_pk"))

	registro = replace_mask_money(request.POST.get("registro", None))
	custos_banco = replace_mask_money(request.POST.get("custos_banco", None))
	outros = replace_mask_money(request.POST.get("outros", None))
	valor_total_venda = replace_mask_money(request.POST.get("valor_total_venda", None))
	valor_total_comissao = replace_mask_money(request.POST.get("valor_total_comissao", None))
	valor_avaliacao = replace_mask_money(request.POST.get("valor_avaliacao", None))

	proposal, created = Proposal.objects.get_or_create(reservation=reservation)
	proposal.registro = registro
	proposal.custos_banco = custos_banco
	proposal.outros = outros
	proposal.valor_total_venda = valor_total_venda
	proposal.valor_total_comissao = valor_total_comissao
	proposal.valor_avaliacao = valor_avaliacao
	proposal.status = "simulation"
	proposal.pdf = "loading"

	proposal.save()

	for p in ProposalValues.objects.filter(proposal=proposal):
		p.delete()

	proposal_values_total_value = request.POST.getlist("total_value", None)
	proposal_values_payment_date = request.POST.getlist("payment_date", None)
	proposal_values_individual_value = request.POST.getlist("individual_value", None)
	proposal_values_instalment_quantity = request.POST.getlist("instalment_quantity", None)
	proposal_values_payment_type = request.POST.getlist("payment_type", None)
	for t, d, i, q, p in zip(proposal_values_total_value, proposal_values_payment_date, proposal_values_individual_value, proposal_values_instalment_quantity, proposal_values_payment_type):
		ProposalValues(proposal=proposal, total_value=replace_mask_money(t), payment_date=datetime.strptime(d, "%d/%m/%Y"), individual_value=replace_mask_money(i), instalment_quantity=q, payment_type=p).save()
	
	generate_proposal_pdf.delay(proposal.id)

	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def send_proposal_to_approve(request, id):
	user = User.getUser_by_id(request.user.pk)
	
	proposal = Proposal.objects.get(id=id)
	proposal.status = "in_revision"
	proposal.save()

	for u in User.objects.filter(central=user.central, groups__name='clientes'):
		Notifications(central=user.central, company=user.company, user=u, title="Nova Proposta", description="Você tem uma proposta para análisar", link=f"/settings/central/proposals/{proposal.id}/", not_type="new_proposal", publish_date=timezone.now()).save()


	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def create_contract(request, id):
	user = User.getUser_by_id(request.user.pk)
	proposal = Proposal.objects.filter(id=id).first()
	contract, created = Contract.objects.get_or_create(proposal=proposal)
	if created:
		contract.status = "created"
	contract.save()

	if request.FILES:
		for f in request.FILES.getlist('file'):
			url = upload_file_to_bucket_path(f, user, 'default/salesmanagement/contracts/uploaded/')
			
			ContractDocuments(url=url, contract=contract, doc_type="central_uploaded").save()

	ContextHistory(lead=proposal.reservation.lead, field='Responsavel', change=f"Enviou arquivos e solicitou a análise/geração do contrato", responsible=user.first_name).save()

	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login/')
@require_http_methods(['POST'])
def disparar_assinaturas(request, id):
	user = User.getUser_by_id(request.user.pk)
	contract = Contract.objects.get(id=id)
	
	contract.status = "signatures_sent"
	contract.save()
	
	ContextHistory(lead=contract.proposal.reservation.lead, field='Responsavel', change="Disparou assinaturas do contrato", responsible=user.first_name).save()
	
	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

@login_required(login_url='/login/')
@require_http_methods(['GET', 'POST'])
def change_unit(request):
	user = User.getUser_by_id(request.user.pk)

	# ──────────────────────────────────────────────────────────────
	# Caminho 1: delete via querystring (botão "Remover reserva")
	# ──────────────────────────────────────────────────────────────
	if request.GET.get("delete") and request.GET.get("reservation_pk"):
		with transaction.atomic():
			reservation = Reservation.objects.select_for_update().get(
				id=request.GET.get("reservation_pk")
			)
			lead = reservation.lead
			old_unit = reservation.unit

			_detach_reservation_from_credit_analyses(reservation)

			# NÃO mexer em old_unit.status — outras reservas (double-booking)
			# podem existir e a unidade pode estar 'reservada' por outro lead.

			ContextHistory(
				lead=lead, field='Responsavel',
				change=f"Removeu a pré-reserva da unidade {old_unit.name}.",
				responsible=user.first_name,
			).save()
			reservation.delete()
		return HttpResponseRedirect(request.META.get('HTTP_REFERER'))

	# ──────────────────────────────────────────────────────────────
	# Caminho 2: preview via querystring (?preview=1)
	# ──────────────────────────────────────────────────────────────
	if request.GET.get("preview") and request.GET.get("reservation_pk"):
		reservation = Reservation.objects.get(id=request.GET.get("reservation_pk"))
		proposals = Proposal.objects.filter(reservation=reservation)
		proposal_ids = [p.id for p in proposals]
		return JsonResponse({
			'proposal_count': len(proposals),
			'proposal_ids': proposal_ids,
		})

	# ──────────────────────────────────────────────────────────────
	# Caminho 3: troca efetiva da unidade (POST)
	# Pré-condição: o frontend já mostrou o aviso e o corretor confirmou.
	# ──────────────────────────────────────────────────────────────
	with transaction.atomic():
		reservation = Reservation.objects.select_for_update().get(
			id=request.POST.get("reservation_pk")
		)
		old_unit = reservation.unit
		new_unit = Unit.objects.get(id=request.POST.get('unit_pk'))

		if new_unit.pk != old_unit.pk:
			# Única trava: unidade vendida não pode virar destino de troca.
			# Double-booking entre 'ativa' e 'reservada' continua permitido.
			if new_unit.status == "vendida":
				return JsonResponse({'sucesso': False, 'mensagem': f"Unidade {new_unit.name} já foi vendida."}, status=409)

		# Troca apenas a FK — unit.status de ambas não é mexido
		reservation.unit = new_unit
		reservation.save(update_fields=["unit"])

		# Atualiza análise (se existir)
		analysis = (
			DocumentationAnalysis.objects.filter(reservations=reservation).first()
			or DocumentationAnalysis.objects.filter(reservation=reservation).first()
		)
		if analysis:
			analysis.status = "waiting_documents"
			analysis.save(update_fields=["status"])

			# DELETE das propostas (decisão de produto: o usuário foi avisado no modal).
			proposals = Proposal.objects.filter(reservation=reservation)
			for p in proposals:
				# Log granular ANTES de deletar
				ContextHistory(
					lead=reservation.lead, field='Responsavel',
					change=f"Proposta {p.id} excluída ao trocar de unidade (antiga: {old_unit.name}, nova: {new_unit.name}).",
					responsible=user.first_name,
				).save()
				p.delete()

		ContextHistory(
			lead=reservation.lead, field='Responsavel',
			change=f"Alterou a unidade da pré-reserva: {old_unit.name} → {new_unit.name}.",
			responsible=user.first_name,
		).save()

	return HttpResponseRedirect(request.META.get('HTTP_REFERER'))


@login_required(login_url='/login/')
@require_http_methods(['POST'])
def update_sale_status(request):
    """
    Atualiza o status de uma venda via AJAX.
    """
    # 1. Permissão: Apenas usuários autorizados podem alterar o status.
    if not request.user.has_perm('clients.can_approve_sales'):
        return JsonResponse({'success': False, 'error': 'Você não tem permissão para realizar esta ação.'}, status=403)

    # 2. Obter dados da requisição
    venda_id = request.POST.get('venda_id')
    new_status = request.POST.get('new_status')

    if not venda_id or not new_status:
        return JsonResponse({'success': False, 'error': 'Dados incompletos.'}, status=400)

    # 3. Validar o status
    valid_statuses = [choice[0] for choice in SaleStatus.STATUS_CHOICES]
    if new_status not in valid_statuses:
        return JsonResponse({'success': False, 'error': 'Status inválido.'}, status=400)

    if (
        new_status in ('EM_EDICAO', 'DEVOLVIDO')
        and not request.user.has_perm('clients.can_use_restricted_status')
    ):
        return JsonResponse({'success': False, 'error': 'Você não tem permissão para usar este status.'}, status=403)

    try:
        # O ID da venda corresponde ao ID do Context (Lead)
        sale_context = Context.objects.get(pk=venda_id)

        # 4. Atualizar ou criar o status
        status_obj, created = SaleStatus.objects.update_or_create(
            sale=sale_context,
            defaults={
                'status': new_status,
                'updated_by_id': request.user.pk
            }
        )

        # 5. Registrar no histórico (opcional, mas recomendado)
        status_display = dict(SaleStatus.STATUS_CHOICES).get(new_status, new_status)
        ContextHistory.objects.create(
            lead=sale_context,
            field='Status da Venda',
            change=f"Status alterado para: {status_display}",
            responsible=request.user.first_name
        )

        return JsonResponse({'success': True, 'message': 'Status atualizado com sucesso!'})

    except Context.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'A venda não foi encontrada.'}, status=404)
    except Exception as e:
        # Para depuração, você pode querer logar o erro 'e'
        return JsonResponse({'success': False, 'error': 'Ocorreu um erro inesperado no servidor.'}, status=500)

	
