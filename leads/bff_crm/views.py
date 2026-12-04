import os
from pages.views import contract
from bff_crm import serializers

from chats.models import ContextHistory

from salesmanagement.models import Unit
from salesmanagement.models import Empreendimento
from salesmanagement.models import Reservation
from salesmanagement.models import DocumentationAnalysis
from salesmanagement.models import LeadDocuments
from salesmanagement.models import Proposal
from salesmanagement.models import Contract
from salesmanagement.models import ContractDocuments

from bff_crm.validators import GetProposalValidator
from bff_crm.validators import GetContractValidator

from bff_crm.serializers import ProposalSerializer
from bff_crm.serializers import ContractSerializer
from bff_crm.serializers import ContractDocumentsSerializer
from bff_crm.serializers import DocumentAnalysisSerializer

from rest_framework import views
from rest_framework import status
from rest_framework.response import Response
from rest_framework.decorators import api_view

from pages.helper import upload_archive


@api_view(['GET', 'POST'])
def get_proposal(request):
    journey = GetProposalValidator(data=request.query_params)
    if not journey.is_valid():
        return Response(status=400)
    
    proposal = Proposal.objects.filter(id=journey.data["id"]).first()
    if not proposal:
        return Response(status=404)
    
    if request.method == "GET":
        serializer = ProposalSerializer(proposal)
        analysis = DocumentationAnalysis.objects.filter(reservation=proposal.reservation).first()
        if analysis:
            analysis = DocumentAnalysisSerializer(analysis)

        return Response({
            "logo": proposal.reservation.lead.central.logo,
            "proposal": serializer.data,
            "credit": analysis.data
        })
    
    if request.method == "POST":
        proposal.status = "approved"
        proposal.save()
        
        ContextHistory(lead=proposal.reservation.lead, field='Responsavel', change=f"Aceitou a proposta", responsible=proposal.reservation.lead.name).save()

        return Response(status=200)

@api_view(['GET', 'POST'])
def get_contract(request):
    journey = GetContractValidator(data=request.query_params)
    if not journey.is_valid():
        return Response(status=400)
    
    contract = Contract.objects.filter(id=journey.data["id"]).first()
    if not contract:
        return Response(status=404)
    
    if request.method == "GET":
        serializer = ContractSerializer(contract)
        documents = ContractDocuments.objects.filter(contract=contract).order_by('created_date')
        doc_serializer = ContractDocumentsSerializer(documents, many=True)
        
        return Response({
            "logo": contract.proposal.reservation.lead.central.logo,
            "contract": serializer.data,
            "documents": doc_serializer.data
        })
    
    if request.method == "POST":
        contract.status = "signed"
        contract.save()

        ContractDocuments(contract=contract, url=upload_archive(request.FILES['file']), doc_type="client_uploaded").save()
        
        ContextHistory(lead=contract.proposal.reservation.lead, field='Responsavel', change=f"Cliente subiu um documento de contrato", responsible=contract.proposal.buyers_name).save()

        return Response(status=200)