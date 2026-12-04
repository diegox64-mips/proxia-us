from . import views
from django.urls import path
from pages.views import sales_list

urlpatterns = [
    path('empreendimento/<int:id>/units/', views.get_empreendimento_units, name='get_empreendimento_units'),
    path('empreendimento/<int:id>/blocks/', views.get_empreendimento_blocks, name='get_empreendimento_blocks'),
    path('unit/<int:id>/', views.get_unit, name='get_unit'),
    path('unit/change/', views.change_unit, name='change_unit'),

    path('reservation/', views.create_reservation, name='create_reservation'),
    path('reservation/<uuid:id>/delete/', views.reservation_delete, name='reservation_delete'),

    path('block/<int:id>/', views.get_block, name='get_block'),
    path('analysis/', views.create_analysis, name='create_analysis'),
    path('analysis/<uuid:id>', views.analysis_check, name='analysis_check'),
    path('analysis/bidder/', views.analysis_bidder, name='analysis_bidder'),
    path('analysis/bidder/<int:id>', views.bidder_details, name='bidder_details'),
    path('analysis/document/<uuid:id>/', views.analysis_document, name='analysis_document'),
    path('proposal/', views.create_proposal, name='create_proposal'),
    path('proposal/send-approve/<uuid:id>', views.send_proposal_to_approve, name='send_proposal_to_approve'),
    path('contract/<uuid:id>/', views.create_contract, name='create_contract'),
    path('contract/<uuid:id>/disparar-assinaturas/', views.disparar_assinaturas, name='disparar_assinaturas'),
    # NOVA ROTA: Vendas Faturadas
    path('sales/', sales_list, name='sales_list'),
    # Rota para atualizar o status da venda via AJAX
    path('vendas/update_status/', views.update_sale_status, name='update_sale_status'),
]
