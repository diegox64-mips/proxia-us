from . import views
from django.urls import path
from pages.netiv_webhook import netiv_appointment_webhook, netiv_lead_webhook
from django.urls import include

urlpatterns = [
    path('real-estate/', include('realestate.urls')),
    # LOGGED IN ROUTES
    path('', views.dashboard, name='dashboard'),
    path('leads/', views.home, name='home'),
    path('leads/bot/', views.leads_bot, name='leads_bot'),
    path('leads/kanban/column/', views.kanban_column, name='kanban_column'),
    path('leads/transfer/', views.lead_transfer, name='lead_transfe'),
    path('chat/<int:id>/', views.chat, name='chat'),
    path('blog/', views.blog, name='blog'),
    path('blog/<int:id>/', views.blog_details, name='blog_details'),
    path('report/', views.report, name='report'),
    path('report/schedules/', views.schedule_report, name='schedule_report'),
    path('report/schedules/<int:company_id>/', views.schedule_report_detail,
         name='schedule_report_detail'),

    #SALES
    path('sales/', views.sales_list, name='sales_list'),
    path('sales/distratos/', views.sales_distrato_list, name='sales_distrato_list'),
    path('salesmanagement/vendas/salvar/', views.save_sale_data, name='save_sale_data'),
    path('salesmanagement/vendas/aprovar/', views.approve_sale, name='approve_sale'),
    path('salesmanagement/vendas/excluir/', views.delete_sale, name='delete_sale'),
    path('salesmanagement/api/commission-table/', views.get_commission_table_for_sale, name='get_commission_table_for_sale'),
    path('salesmanagement/vendas/assign-manager/', views.assign_sale_manager, name='assign_sale_manager'),
    path('sales/update-status/', views.update_sale_status, name='update_sale_status'),

    #TRAINING
    path('training/', views.training, name='training'),
    path('training/<str:type>/<int:id>/', views.training_details, name='training_details'),

    #SETTINGS
    path('settings/', views.settings, name='settings'),
    path('settings/permissions/', views.settings_permissions, name='settings_permissions'),
    path('settings/distributions/ta/status/', views.ta_settings_status, name='ta_settings_status'),
    path('settings/distributions/ta/', views.ta_settings_update, name='ta_settings_update'),


    # CENTRAL SETTINGS
    path('settings/central/status/', views.settings_central__status, name='settings_central__status'),
    path('settings/central/teams/', views.settings_central__teams, name='settings_central__teams'),

    # SALES MANAGEMENT
    path('settings/central/empreendimentos/', views.settings_central__empreendimentos, name='settings_central__empreendimentos'),
    path('settings/central/empreendimentos/<int:id>/', views.settings_central__empreendimentos_details, name='settings_central__empreendimentos_details'),
    path('settings/central/empreendimentos/<int:id>/units/', views.settings_central__empreendimentos_units, name='settings_central__empreendimentos_units'),
    path('settings/central/empreendimentos/<int:id>/blocks/', views.settings_central__empreendimentos_blocks, name='settings_central__empreendimentos_blocks'),
    path('settings/central/empreendimentos/<int:id>/documents/', views.settings_central__empreendimentos_documents, name='settings_central__empreendimentos_documents'),
    path('settings/central/empreendimentos/<int:id>/mirror/', views.settings_central__empreendimentos_mirror_sales, name='settings_central__empreendimentos_mirror_sales'),
    path('settings/central/empreendimentos/<int:id>/commission-tables/', views.settings_central__empreendimentos_commission_tables, name='settings_central__empreendimentos_commission_tables'),
    path('settings/central/empreendimentos/<int:id>/viability/', views.settings_central__empreendimentos_viability, name='settings_central__empreendimentos_viability'),
    path('settings/central/reservations/', views.settings_central__reservations, name='settings_central__reservations'),
    path('settings/central/proposals/', views.settings_central__proposal, name='settings_central__proposal'),
    path('settings/central/proposals/<uuid:id>/', views.settings_central__proposal_details, name='settings_central__proposal_details'),
    path('settings/central/proposals/simulations/', views.settings_central__proposal_simulation, name='settings_central__proposal_simulation'),
    path('salesmanagement/credit/analysis/', views.credit_analysis, name='credit_analysis'),
    path('salesmanagement/credit/analysis/<uuid:id>/', views.credit_analysis_details, name='credit_analysis_details'),
    path('salesmanagement/contract/', views.contract, name='contract'),
    path('salesmanagement/contract/<uuid:id>/', views.contract_details, name='contract_details'),
    path('salesmanagement/timeline/', views.salesmanagement_timeline, name='salesmanagement_timeline'),

    #DISTRIBUTIONS LEADS
    path('settings/distributions/operators/', views.distribution_operators, name='distribution_operators'),
    path('settings/distributions/facebook/', views.distribution_facebook, name='distribution_facebook'),
    path('settings/distributions/facebook/<int:id>/', views.distribution_facebook_edit, name='distribution_facebook_edit'),
    path('settings/distributions/landingpage/', views.distribution_landingpage, name='distribution_landingpage'),
    path('settings/distributions/landingpage/<int:id>/', views.distribution_landingpage_edit, name='distribution_landingpage_edit'),
    path('settings/distributions/whatsapp/', views.distribution_whatsapp, name='distribution_whatsapp'),

    # NOTIFICATIONS
    path('notifications/', views.notifications, name='notifications'),
    path('notifications/<uuid:id>', views.notification_details, name='get_notification_details'),

    # PROVIDERS
    path('settings/entrance', views.entrance, name='entrance'),
    path('settings/entrance/create', views.facebook_subscribe_page, name='facebook_subscribe_page'),
    path('settings/forms/', views.distribution_landingpage, name='distribution_landingpage'),
    path('settings/import/', views.import_leads, name='import_leads'),
    path('settings/export/', views.export_csv, name='export_csv'),
    path('settings/integrations/whatsapp/', views.whatsapp_integration, name='whatsapp_integration'),
    
    path('marketing/ads/', views.marketing_ads, name='marketing_ads'),
    path('marketing/ads/<int:id>/', views.marketing_ads_campaigns_list, name='marketing_ads_campaigns_list'),
    path('marketing/ads/<int:bm>/campaign/<int:campaign>/', views.marketing_ads_campaign, name='marketing_ads_campaigns'),

    #SCHEDULES
    path('schedules/', views.schedule, name='schedule'),
    path('schedules/<int:id>/', views.schedule_details, name='schedule_details'),


    #WEBHOOOKS
    path('webhooks/facebookads/', views.facebookads_webhook, name='facebookads_webhook'),
    path('webhooks/hotmart/', views.hotmart_webhook, name='hotmart_webhook'),
    path('webhooks/hotmart/signature/', views.hotmart_webhook_signature, name='hotmart_webhook_signature'),
    path('api/internal/form_integrations/', views.forms_webook, name='forms_webook'),
    path('webhooks/appstore/', views.applestore_subcription, name='applestore_subcription'),
    path('webhooks/whatsapp/', views.whatsapp_atom_webhook, name='whatsapp_atom_webhook'),

    # NETIV WEBHOOKS
    path('api/webhook/netiv-appointment/', netiv_appointment_webhook, name='netiv_appointment_webhook'),
    path('api/webhook/netiv-lead/', netiv_lead_webhook, name='netiv_lead_webhook'),


    #INTERNAL API ROUTES ( JSON RESPONSE )
    path('api/internal/alerts/', views.alerts_api, name='alerts_api'),
    path('api/internal/companies/', views.companies_api, name='companies_api'),
    path('api/internal/notifications/', views.get_notifications, name='get_notifications'),
    path('api/internal/user-workspace/', views.set_user_workspace, name='set_user_workspace'),
    path('api/internal/create-sales/', views.create_sales, name='create_sales'),
    path('api/internal/chat/send-message/', views.chat_send_message, name='chat_send_message'),
    path('api/internal/chat/send-file-message/', views.chat_send_file_message, name='chat_send_file_message'),


    # AUTH ROUTE
    path('login/', views.login, name='login'),
    path('login/recover/', views.auth_recover, name='auth_recove'),
    path('login/reset/', views.auth_reset, name='auth_reset'),
    path('login/success/', views.auth_success, name='auth_success'),
]   
