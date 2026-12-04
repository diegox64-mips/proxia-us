from salesmanagement.models import ContractDocuments, DocumentationAnalysis, Proposal
from salesmanagement.models import Reservation
from salesmanagement.models import Unit
from salesmanagement.models import Empreendimento
from salesmanagement.models import Contract, ContractDocuments

from rest_framework import serializers

class EmmpreendiemntoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Empreendimento
        fields = '__all__'

class UnitSerializer(serializers.ModelSerializer):
    empreendimento = EmmpreendiemntoSerializer()
    class Meta:
        model = Unit
        fields = ('name', 'price', 'floor', 'empreendimento')

class ReservationSerializer(serializers.ModelSerializer):
    unit = UnitSerializer()
    class Meta:
        model = Reservation
        fields = ('id', 'unit')

class ProposalSerializer(serializers.ModelSerializer):
    reservation = ReservationSerializer()
    class Meta:
        model = Proposal
        fields = '__all__'

class ContractSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contract
        fields = '__all__'

class ContractDocumentsSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContractDocuments
        fields = '__all__'

class DocumentAnalysisSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentationAnalysis
        fields = '__all__'