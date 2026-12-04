from django.contrib import admin
from django.db.models import Prefetch

from salesmanagement.models import Empreendimento
from salesmanagement.models import Block
from salesmanagement.models import Unit
from salesmanagement.models import Document
from salesmanagement.models import Reservation
from salesmanagement.models import DocumentationAnalysis
from salesmanagement.models import AnalysisReservation
from salesmanagement.models import LeadDocuments
from salesmanagement.models import Proposal
from salesmanagement.models import Contract
from salesmanagement.models import ContractDocuments
from salesmanagement.models import BidderPAC
from salesmanagement.models import DocumentType
from salesmanagement.models import ProposalValues
from salesmanagement.models import ProposalSimulation

@admin.register(Empreendimento)
class EmpreendimentoAdmin(admin.ModelAdmin):
    list_display = ['name', 'central', 'city', 'is_active', 'netiv_id', 'created_date']
    list_filter = ['is_active', 'comercial_status', 'work_status', 'central']
    search_fields = ['name', 'city', 'neighborhood']
    readonly_fields = ['netiv_id', 'created_date', 'modified_date']
    
    fieldsets = (
        ('Informações Básicas', {
            'fields': ('central', 'name', 'social_reason', 'registration_id', 'is_active')
        }),
        ('Endereço', {
            'fields': ('cep', 'address', 'address_number', 'neighborhood', 'city', 'state')
        }),
        ('Detalhes', {
            'fields': ('comercial_status', 'work_status', 'pickup', 'segment', 'construction_type',
                       'details', 'characteristics')
        }),
        ('Imagens', {
            'fields': ('logo', 'logo_construtora', 'image_url')
        }),
        ('Sincronização NETIV', {
            'fields': ('netiv_id',),
            'classes': ('collapse',)
        }),
        ('Metadados', {
            'fields': ('is_deleted', 'created_date', 'modified_date'),
            'classes': ('collapse',)
        }),
    )
admin.site.register(Block)
admin.site.register(Document)
admin.site.register(Proposal)
admin.site.register(ProposalValues)
admin.site.register(AnalysisReservation)

class ReservationAdmin(admin.ModelAdmin):
	list_display = ['unit', 'lead', 'status', 'created_date']
	list_select_related = ('unit', 'unit__empreendimento', 'unit__block', 'lead')
	search_fields = [
		'lead__name', 'lead__phone', 'lead__email', 'lead__source',
		'unit__name', 'unit__number', 'unit__empreendimento__name',
	]
	list_filter = ['status', 'created_date']
	ordering = ('-created_date',)
	autocomplete_fields = ['unit', 'lead']
	show_full_result_count = False

class AnalysisReservationInline(admin.TabularInline):
	model = AnalysisReservation
	extra = 0
	fields = ['reservation', 'is_primary', 'created_date']
	readonly_fields = ['created_date']
	autocomplete_fields = ['reservation']

	def get_queryset(self, request):
		qs = super().get_queryset(request)
		return qs.select_related('reservation', 'reservation__lead', 'reservation__unit')

class BidderPACInline(admin.StackedInline):
	model = BidderPAC
	extra = 0
	fields = ['name', 'phone', 'email', 'classification']

class DocumentationAnalysisAdmin(admin.ModelAdmin):
	list_display = ['get_reservations_display', 'status', 'id', 'payment_type', 'created_date']
	autocomplete_fields = ['responsible', 'lead', 'reservation']
	inlines = [
		AnalysisReservationInline,
		BidderPACInline
	]

	def get_queryset(self, request):
		qs = super().get_queryset(request)
		return qs.select_related('responsible', 'lead', 'reservation').prefetch_related(
			Prefetch(
				'reservations',
				queryset=Reservation.objects.select_related('lead', 'unit'),
			),
		)

	def get_reservations_display(self, obj):
		"""Display reservations for the analysis (uses prefetch from get_queryset)."""
		reservations = list(obj.reservations.all())
		n = len(reservations)
		if n == 0:
			return "Sem reservas"
		first = reservations[0]
		if n == 1:
			return f"{first.lead.name} - {first.unit.name}"
		return f"{first.lead.name} - {n} unidades"
	get_reservations_display.short_description = 'Reservas'

class LeadDocumentsAdmin(admin.ModelAdmin):
	list_display = ['bidder', 'source', 'created_date']

class ProposalSimulationAdmin(admin.ModelAdmin):
	list_display = ["reservation", "url", "created_date"]

class UnitAdmin(admin.ModelAdmin):
	list_display = ["empreendimento", "name", "block", "number", "floor", "status"]
	list_select_related = ('empreendimento', 'block')
	search_fields = ['name', 'number', 'floor', 'empreendimento__name', 'block__name']

admin.site.register(Reservation, ReservationAdmin)
admin.site.register(DocumentationAnalysis, DocumentationAnalysisAdmin)
admin.site.register(LeadDocuments, LeadDocumentsAdmin)
admin.site.register(Contract)
admin.site.register(ContractDocuments)
admin.site.register(DocumentType)
admin.site.register(ProposalSimulation, ProposalSimulationAdmin)
admin.site.register(Unit, UnitAdmin)
admin.site.register(BidderPAC)