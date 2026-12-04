import os
import pytz
import uuid

from calendar import monthrange
from datetime import datetime, date, timedelta
from django.utils import timezone

from chats.models import Context
from chats.models import Message
from chats.models import Condition
from chats.models import LeadSchedule
from chats.models import ContextHistory, VisitBookingCredit
from chats.visit_booking import BookingConflict, save_schedule
from chats.models import InterestArea
from chats.services import LeadAssignmentChanged, lock_lead_for_edit, mark_lead_as_viewed
from distributions.concurrency import DistributionBusy

from clients.awshelper import NotificationHelper

from clients.models import User
from clients.models import Central
from clients.models import Company

from distributions.models import CampaignFacebookDistribution

from providers.models import PushNotificationToken

from bff_mobile.validators import LoginUserSerializer
from bff_mobile.validators import LeadUpdateValidation
from bff_mobile.validators import PushNotificationCreateValidation
from bff_mobile.validators import CreateUserTesterSerializer

from bff_mobile.authentication import TokenAuthenticationClass

from bff_mobile.serializers import ContextSerializer
from bff_mobile.serializers import MessageSerializer
from bff_mobile.serializers import ContextDetailsSerializer
from bff_mobile.serializers import ConditionSerializer
from bff_mobile.serializers import ContextHistorySerializer
from bff_mobile.serializers import UserSerializer
from bff_mobile.serializers import LeadScheduleSerializer
from bff_mobile.serializers import CampaignFacebookDistributionSerializer
from bff_mobile.serializers import CompanySerializer
from bff_mobile.serializers import InterestAreaSerializer

from rest_framework import views
from rest_framework import status

from rest_framework.authtoken.models import Token

from django.contrib.auth.models import Group
from django.contrib.auth import authenticate, logout
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.db.models import Q

from rest_framework.response import Response
from rest_framework.decorators import api_view
from rest_framework.decorators import authentication_classes
from rest_framework.authentication import BasicAuthentication, SessionAuthentication
import logging

logger = logging.getLogger(__name__)

@api_view(['POST'])
def create_client_tester(request):
    user_data = CreateUserTesterSerializer(data=request.data)
    if user_data.is_valid():
        if User.objects.filter(username=user_data.data["email"]).exists():
            return Response(status=409)
        
        central = Central.objects.get(name="PROXIA 2.0")
        company = Company.objects.get(name="Empresa Demonstrativa")

        user = User(central=central, company=company, tester=True, first_name=user_data.data["name"], username=user_data.data["email"], password=user_data.data["password"], is_active=True)
        user.save()

        permission = Group.objects.get(name="clientes")
        user.groups.add(permission)

        return Response(status=200)
    return Response(user_data.errors, status=400)


@api_view(['POST'])
def authenticate_user(request):
    client = LoginUserSerializer(data=request.data)
    if client.is_valid():
        client = authenticate(
            username=request.data.get('username'),
            password=request.data.get('password')
        )

        if client is not None and client.is_active:
            user = User.getUser_by_id(client.pk)
            if user.company.active and user.central.active:
                if user.role == 'recepcionistas':
                    return Response(status=404)
                is_token_exist = Token.objects.filter(user=client).first()
                if is_token_exist:
                    is_token_exist.delete()

                if user.is_proxia_user:
                    if user.company.max_date_plan > timezone.now():
                        token, created = Token.objects.get_or_create(
                            user=client)
                        return Response({
                            "user": {
                                "name": user.first_name,
                                "role": user.get_role
                            },
                            "token": token.key
                        })
                elif user.role != "centrais":
                    token, created = Token.objects.get_or_create(user=client)
                    return Response({
                        "user": {
                            "name": user.first_name,
                            "role": user.get_role
                        },
                        "token": token.key
                    })
        return Response(status=404)
    return Response(client.errors, status=400)

@api_view(['POST'])
@authentication_classes((SessionAuthentication, TokenAuthenticationClass))
def register_device_token(request):
    serializer = PushNotificationCreateValidation(data=request.data)
    if serializer.is_valid():
        token, created = PushNotificationToken.objects.get_or_create(user=request.client, device_type=serializer.data["device"])
        token.device_type = serializer.data["device"]
        token.token = serializer.data["token"]

        sns = NotificationHelper()
        endpoint = sns.create_endpoint(token.device_type, token.token)
        sns.register_on_topic(os.environ.get('PUSH_NOTIFICATION_TOPIC_ARN', ''), endpoint)

        token.endpoint = endpoint
        token.save()

        if created:
            sns.send_message_to_endpoint("Bem-vindo!", "Seja bem-vindo ao aplicativo PROXIA", endpoint)

        return Response(status=200)
    return Response(serializer.errors, status=400)

@api_view(['GET'])
@authentication_classes((SessionAuthentication, TokenAuthenticationClass))
def get_leads(request):
    user = request.client
    user_role = user.role

    responsible = request.query_params.get('responsible')

    if user_role == "centrais":
        if responsible:
            leads = Context.objects.select_related("responsible", "condition").filter(central=user.central, company__pk=responsible)
        else:
            leads = Context.objects.select_related("responsible", "condition").filter(central=user.central, company__isnull=True)

    elif user_role == "clientes":
        if responsible:
            leads = Context.objects.select_related("responsible", "condition").filter(company=user.company, responsible=responsible)
        else:
            leads = Context.objects.select_related("responsible", "condition").filter(company=user.company, responsible__isnull=True)
    else:
        leads = Context.objects.select_related("responsible", "condition").filter(responsible=user)

    if request.query_params.get('name'):
        leads = leads.filter(name__icontains=request.query_params.get('name'))

    if request.query_params.get('phone'):
        phone = request.query_params.get('phone').replace('(', '').replace(')', '').replace('-', '').replace(' ', '')
        leads = leads.filter(phone__icontains=phone)

    if request.query_params.get('email'):
        leads = leads.filter(email__icontains=request.query_params.get('email'))

    if request.query_params.get("last_update"):
        last_update = int(request.query_params.get("last_update"))
        first_update = 0
        if last_update == 0:
            first_update == 0
        elif last_update == 900:
            first_update = 1
        elif last_update == 3600:
            first_update = 900
        elif last_update == 14400:
            first_update = 3600
        elif last_update == 28800:
            first_update = 14400
        elif last_update == 43200:
            first_update = 28800
        elif last_update == 57600:
            first_update = 43200
        elif last_update == 57601:
            first_update = 57600
            last_update = 10000000000000000000000000000

        leads = [l for l in leads if first_update <= l.leads_seconds <= last_update]

    if request.query_params.get('campaign'):
        leads = leads.filter(campaign=request.query_params.get('campaign'))

    if request.query_params.get('status'):
        leads = leads.filter(condition__pk=request.query_params.get('status'))

    if request.query_params.get('provider'):
        leads = leads.filter(provider__icontains=request.query_params.get('provider'))

    if request.query_params.get('interesting'):
        leads = leads.filter(interest_area__pk=request.query_params.get('interesting'))

    if request.query_params.get('provider'):
        leads = leads.filter(provider=request.query_params.get('provider'))

    if request.query_params.get('date'):
        date = request.query_params.get('date')
        date = datetime.strptime(date, "%d/%m/%Y")
        leads = leads.filter(created_date__gte=date.date(), created_date__lt=date.date()+timedelta(days=1))

    page_size = request.query_params.get('limit') if request.query_params.get('limit') else 20
    page = request.query_params.get('page') if request.query_params.get('page') else 1

    paginator = Paginator(leads, page_size)

    try:
        page = paginator.page(page)
    except PageNotAnInteger:
        page = paginator.page(1)
    except EmptyPage:
        page = None

    pg = 0
    page_range = []
    for pg in paginator.page_range:
        page_range.append(pg)
        pg = pg + 1
    pg = pg - 1

    next_page = 0
    try:
        next_page = page.next_page_number()
    except:
        pass

    responsibles = []
    campaigns_list = []
    interest_area = []

    if user_role == "centrais":
        campaigns = CampaignFacebookDistribution.objects.only('name').filter(central=user.central).order_by('name')
        companies = Company.objects.filter(central=user.central, active=True).order_by('name')
        for c in companies:
            responsibles.append({
                "label": c.name,
                "value": c.pk,
                "key": c.pk
            })
    elif user_role == "clientes":
        campaigns = CampaignFacebookDistribution.objects.only('name').filter(central=user.central, company=user.company).order_by('name')
        operators = User.objects.exclude(groups__name='clientes').filter(central=user.central, company=user.company, is_active=True).exclude(pk=user.pk).order_by('first_name')
        for o in operators:
            responsibles.append({
                "label": o.first_name,
                "value": o.pk,
                "key": o.pk
            })
    else:
        campaigns = CampaignFacebookDistribution.objects.only('name').filter(company=user.company, base_users__in=[user]).order_by('-pk')
        operators = User.objects.exclude(groups__name='clientes').filter(central=user.central, company=user.company, is_active=True).exclude(pk=user.pk).order_by('first_name')
        for o in operators:
            responsibles.append({
                "label": o.first_name,
                "value": o.pk,
                "key": o.pk
            })

    for c in campaigns:
        campaigns_list.append({
            "label": c.name,
            "value": c.pk,
            "key": c.pk
        })

    for i in InterestArea.get_interestAreas():
        interest_area.append({
            "label": f"{i.name} - {i.area}",
            "value": i.pk,
            "key": i.pk
        })

    conditions = Condition.get_all_status()
    conditions = ConditionSerializer(conditions, many=True)

    providers = [
        { "key": 1,  "label": "Facebook Ads",       "value": "fb_mkt"             },
        { "key": 2,  "label": "Site",                "value": "site"               },
        { "key": 3,  "label": "Instagram",           "value": "instagram"          },
        { "key": 4,  "label": "WhatsApp Bot",        "value": "whatsapp-bot"       },
        { "key": 6,  "label": "E-mail",              "value": "email"              },
        { "key": 7,  "label": "Portais",             "value": "portais"            },
        { "key": 9,  "label": "Carteira Corretor",   "value": "carteira-corretor"  },
        { "key": 10, "label": "IA Luna",             "value": "ia-luna"            },
        { "key": 11, "label": "Roleta Banca",        "value": "roleta-banca"       },
        { "key": 12, "label": "Offline",             "value": "off"                },
    ]

    service_time = [
        {
            "key": 1,
            "label": "N/A",
            "value": "0"
        }, {
            "key": 2,
            "label": "15 min",
            "value": "900"
        }, {
            "key": 3,
            "label": "1 hora",
            "value": "3600"
        }, {
            "key": 4,
            "label": "4 horas",
            "value": "14400"
        }, {
            "key": 5,
            "label": "8 horas",
            "value": "28800"
        }, {
            "key": 6,
            "label": "12 horas",
            "value": "43200"
        }, {
            "key": 7,
            "label": "16 horas",
            "value": "57600"
        }, {
            "key": 8,
            "label": "Mais de 16 horas",
            "value": "57601"
        }
    ]

    serializer = ContextSerializer(page, many=True)

    return Response({
        "pages": {
            "next": next_page,
            "start": 1,
            "end": pg,
            "total": paginator.num_pages
        },
        "leads": serializer.data,
        "filters": {
            "status": conditions.data,
            "campaign": campaigns_list,
            "responsibles": responsibles,
            "providers": providers,
            "service_time": service_time,
            "interest_area": interest_area
        }
    })

@api_view(['GET', 'PUT'])
@authentication_classes((SessionAuthentication, TokenAuthenticationClass))
def context_details(request, id):
    try:
        if request.client.role == "centrais":
            context = Context.objects.get(pk=id, central=request.client.central)
        elif request.client.role == "clientes":
            context = Context.objects.get(pk=id, central=request.client.central, company=request.client.company)
        else:
            context = Context.objects.get(pk=id, responsible=request.client)
    except Context.DoesNotExist:
        return Response(status=404)

    if request.method == 'GET':
        if context.status == '1':
            try:
                context = mark_lead_as_viewed(
                    context.pk, request.client,
                    expected_assignment=(context.company_id, context.responsible_id, context.assignment_revision),
                )
            except LeadAssignmentChanged:
                return Response(status=409)
            except DistributionBusy:
                return Response(
                    {"detail": "A operação não foi concluída. Aguarde e tente novamente."},
                    status=503,
                )

        messages = Message.objects.filter(context=context, internal=False).order_by('created_date')
        messages = MessageSerializer(messages, many=True)

        conditions = Condition.get_all_status()
        conditions = ConditionSerializer(conditions, many=True)

        history = ContextHistory.objects.filter(lead_id=context.pk)
        history = ContextHistorySerializer(history, many=True)

        responsible = User.getUsers_by_companie(request.client)
        responsible = UserSerializer(responsible, many=True)

        schedule = LeadSchedule.get_schedule_by_lead(context)
        schedule = LeadScheduleSerializer(schedule)

        interesting = InterestArea.get_interestAreas()
        interesting = InterestAreaSerializer(interesting, many=True)

        serializer = ContextDetailsSerializer(context)
        
        return Response({
            "lead": serializer.data,
            "messages": messages.data,
            "conditions": conditions.data,
            "history": history.data,
            "responsible": responsible.data,
            "schedule": schedule.data,
            "booking_revision": VisitBookingCredit.objects.filter(
                lead_id=context.pk,
            ).values_list('revision', flat=True).first() or 0,
            "interesting": interesting.data
        })

    if request.method == 'PUT':
        try:
            with lock_lead_for_edit(
                context.pk, request.client, request.data.get('assignment_revision'),
            ) as (context, state):
                target = request.data.get('responsible')
                if state and target and str(target) != str(context.responsible_id):
                    raise LeadAssignmentChanged
                return _update_mobile_context(request, context)
        except LeadAssignmentChanged:
            return Response(
                {"detail": "O lead mudou. Recarregue antes de editar ou transferir."},
                status=409,
            )
        except BookingConflict as exc:
            return Response({"detail": str(exc)}, status=409)
        except DistributionBusy:
            return Response(
                {"detail": "A operação não foi concluída. Aguarde e tente novamente."},
                status=503,
            )


def _update_mobile_context(request, context):
    if request.method == 'PUT':
        if 'schedule_finished' in request.data and request.data.get('schedule_id'):
            try:
                schedule_obj = LeadSchedule.objects.active().get(
                    pk=request.data.get('schedule_id'),
                    lead=context,
                )
            except LeadSchedule.DoesNotExist:
                return Response(status=404)

            raw_finished = request.data.get('schedule_finished')
            if isinstance(raw_finished, str):
                finished = raw_finished.strip().lower() in {'true', '1', 'sim'}
            else:
                finished = bool(raw_finished)
            schedule, _, revision, replayed = save_schedule(
                lead_id=context.pk,
                schedule_id=schedule_obj.pk,
                source='mobile',
                actor=request.client,
                operation_id=request.data.get('operation_id'),
                expected_revision=request.data.get('expected_revision'),
                values={'outcome': 'completed' if finished else 'no_show'},
                booking_action=False,
            )
            return Response({
                "ok": True,
                "schedule": LeadScheduleSerializer(schedule).data,
                "booking_revision": revision,
                "replayed": replayed,
            })

        lead = LeadUpdateValidation(data=request.data)
        if lead.is_valid(raise_exception=True):
            lead = lead.data

            history_context(context, request.data, request.client)

            if context.first_response == None:
                context.first_response = timezone.now()

            if request.data.get('name'):
                context.name = lead["name"]
            if request.data.get('phone'):
                context.phone = lead["phone"]
            if request.data.get('email'):
                context.email = lead["email"]
            if request.data.get('interesting'):
                context.interest_area = InterestArea.objects.get(pk=lead["interesting"])

            if request.data.get('responsible'):
                responsible = User.objects.get(pk=lead["responsible"])
                if responsible and responsible != context.responsible:
                    context.responsible = responsible
                    context.status = "1"

            schedule_date = None
            if lead.get('remove_schedule') and lead.get('schedule_id'):
                save_schedule(
                    lead_id=context.pk,
                    schedule_id=lead['schedule_id'],
                    source='mobile',
                    actor=request.client,
                    operation_id=request.data.get('operation_id'),
                    expected_revision=request.data.get('expected_revision'),
                    values={},
                    booking_action=False,
                    delete=True,
                )
            elif lead.get('schedule'):
                schedule_date = datetime.strptime(lead['schedule'], "%d/%m/%Y %H:%M")

            if request.data.get('condition'):
                condition = Condition.objects.get(pk=lead["condition"])
                if condition:
                    context.status = '3'
                    context.condition = condition
                    evolve_status = Condition.get_evolve_status()

                    if condition.flow == 'top':
                        context.top_condition = condition
                    elif condition.flow == 'mid':
                        context.mid_condition = condition
                        if not context.top_condition:
                            context.top_condition = evolve_status["top"]
                    elif condition.flow == 'end':
                        context.end_condition = condition
                        if not context.top_condition:
                            context.top_condition = evolve_status["top"]
                        if not context.mid_condition:
                            context.mid_condition = evolve_status["mid"]

            context.save()
            if schedule_date is not None:
                save_schedule(
                    lead_id=context.pk,
                    source='mobile',
                    actor=request.client,
                    operation_id=request.data.get('operation_id'),
                    expected_revision=request.data.get('expected_revision'),
                    values={
                        'schedule_type': 'common',
                        'publish_at': schedule_date,
                    },
                )
            context = ContextDetailsSerializer(context)

            return Response({
                "lead": context.data
            })

        return Response(status=200)

@api_view(['GET'])
@authentication_classes((SessionAuthentication, TokenAuthenticationClass))
def dashboard(request):
    user = request.client
    user_role = user.role

    percentage = 0

    today = date.today()
    range_from = datetime.strptime(today.strftime("%d/%m/%Y") + " 00:01", "%d/%m/%Y %H:%M")
    range_to   = datetime.strptime(today.strftime("%d/%m/%Y") + " 23:59", "%d/%m/%Y %H:%M")

    first_date_month = today.replace(day=1)
    last_date_month  = today.replace(day=monthrange(today.year, today.month)[1])
    initial_date_week = range_from - timedelta(days=range_from.weekday())
    last_date_week    = initial_date_week + timedelta(days=6)

    if user_role == "clientes":
        queryset = Context.objects.filter(company=user.company).values("pk")
        schedules_today = LeadSchedule.objects.active().filter(company=user.company, schedule_type="common", publish_at__range=(range_from, range_to)).count()
        schedules_week  = LeadSchedule.objects.active().filter(company=user.company, schedule_type="common", publish_at__range=(initial_date_week, last_date_week))
        schedules_month = LeadSchedule.objects.active().filter(company=user.company, schedule_type="common", publish_at__range=(first_date_month, last_date_month))
    elif user_role == "centrais":
        queryset = Context.objects.filter(central=user.central).values("pk")
        schedules_today = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common", publish_at__range=(range_from, range_to)).count()
        schedules_week  = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common", publish_at__range=(initial_date_week, last_date_week))
        schedules_month = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common", publish_at__range=(first_date_month, last_date_month))
    else:
        queryset = Context.objects.filter(responsible=user).values("pk")
        schedules_today = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common", publish_at__range=(range_from, range_to)).count()
        schedules_week  = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common", publish_at__range=(initial_date_week, last_date_week))
        schedules_month = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common", publish_at__range=(first_date_month, last_date_month))

    total_top   = queryset.filter(top_condition__flow='top').count()
    total_mid   = queryset.filter(mid_condition__flow='mid').count()
    total_end   = queryset.filter(end_condition__flow='end').count()
    total_sales = queryset.filter(condition__name='Comprou').count()
    empty_status  = queryset.filter(condition__isnull=True).count()
    total_status  = queryset.filter(condition__isnull=False).count()

    unanswered = queryset.filter(status=1).count()
    pending    = queryset.filter(status=2).count()
    answered   = queryset.filter(status=3).count()

    try:
        percentage = (float(total_mid) / float(total_top)) * 100
    except ZeroDivisionError:
        percentage = 0

    flow = request.query_params.get('flow', "top")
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
        "waiting_documents":  queryset.filter(condition__name='Colhendo documentação').count(),
        "in_progress":        queryset.filter(condition__name='Em análise de credito/pasta completa').count(),
        "approved_week":      queryset.filter(condition__name='Crédito aprovado/pasta completa').filter(Q(created_date__range=(initial_date_week, last_date_week)) | Q(modified_date__range=(initial_date_week, last_date_week))).count(),
        "approved_month":     queryset.filter(condition__name='Crédito aprovado/pasta completa').filter(Q(created_date__range=(first_date_month, last_date_month)) | Q(modified_date__range=(first_date_month, last_date_month))).count(),
        "sales_month":        queryset.filter(condition__name='Comprou').filter(Q(date_of_sale__range=(first_date_month, last_date_month))).count(),
    }

    return Response({
        "boxes": {
            "top": total_top,
            "mid": total_mid,
            "end": total_end,
            "sales": total_sales
        },
        "total": {
            "with_status": total_status,
            "empty_status": empty_status,
            "total": total_status + empty_status
        },
        "percentage": round(percentage, 2),
        "total_answered": {
            "unanswered": unanswered,
            "pending": pending,
            "answered": answered
        },
        "schedules": {
            "today": schedules_today,
            "week":  schedules_week.count(),
            "month": schedules_month.count(),
            "effective": {
                "week":  schedules_week.filter(finished=True).count(),
                "month": schedules_month.filter(finished=True).count(),
            }
        },
        "salesmanagement": salesmanagement
    })


def history_context(context, request, responsible):
    if request.get('responsible'):
        user = User.objects.get(pk=request.get('responsible'))
        if not context.responsible:
            ContextHistory(lead=context, field='Responsavel', change='Adicionou: ' + user.first_name + ' como responsavel', responsible=responsible.first_name).save()
        elif context.responsible and str(context.responsible.pk) != str(request.get('responsible')):
            ContextHistory(lead=context, field='Responsavel', change='Tranferiu para: ' + user.first_name, responsible=responsible.first_name).save()

    if request.get('comments'):
        ContextHistory(lead=context, field='Obs.', change='Adicionou: ' + request.get('comments'), responsible=responsible.first_name).save()

    if request.get('condition'):
        condition = Condition.objects.get(pk=request.get('condition')) if request.get('condition') else None
        if not context.condition:
            ContextHistory(lead=context, field='Status', change='Adicionou: ' + condition.name, responsible=responsible.first_name).save()
        elif context.condition and str(context.condition.pk) != str(request.get('condition')):
            ContextHistory(lead=context, field='Status', change=condition.name, responsible=responsible.first_name).save()

    if request.get('date'):
        date = datetime.strptime(request.get('date'), "%d/%m/%Y %H:%M")
        new_schedule_date = date.strftime("%d/%m/%Y %H:%M")

        schedule = LeadSchedule.objects.active().filter(lead=context).first()
        if schedule:
            ContextHistory(lead=context, field='Agendamento: ', change=title, responsible=responsible).save()
    # if schedule:
    #     print (schedule)
    #     old_schedule_date = datetime.strptime(schedule.publish_at, "%d/%m/%Y %H:%M")
    #     if old_schedule_date != new_schedule_date:
    #         title = "Reagendou: " + str(new_schedule_date)
    #         ContextHistory(lead=context, field='Agendamento: ', change=title, responsible=responsible).save()
    #     else:
    #         ContextHistory(lead=context, field='Agendamento', change='Adicionou um agendamento: ' + str(new_schedule_date), responsible=responsible).save()

@api_view(['GET'])
@authentication_classes((SessionAuthentication, TokenAuthenticationClass))
def reports(request):
    user = request.client
    user_role = user.role

    range_from = request.query_params.get('from', '')
    range_to = request.query_params.get('to', '')
    company = request.query_params.get('companies', None)

    if user_role == "centrais":
        query = Context.objects.filter(central=user.central).values('pk')
        campaigns = CampaignFacebookDistribution.objects.filter(central=user.central)
        schedules_qs = LeadSchedule.objects.active().filter(central=user.central, schedule_type="common")
        if company:
            query = query.filter(company__pk=company)
            campaigns = campaigns.filter(company__pk=company)
            schedules_qs = schedules_qs.filter(company__pk=company)
    elif user_role == "clientes":
        query = Context.objects.filter(company=user.company).values('pk')
        campaigns = CampaignFacebookDistribution.objects.filter(central=user.central, company=user.company)
        schedules_qs = LeadSchedule.objects.active().filter(central=user.central, company=user.company, schedule_type="common")
    else:
        query = Context.objects.filter(responsible=user).values('pk')
        campaigns = CampaignFacebookDistribution.objects.filter(central=user.central, company=user.company)
        schedules_qs = LeadSchedule.objects.active().filter(lead__responsible=user, schedule_type="common")

    if range_from and range_to:
        range_from_dt = datetime.strptime(range_from + " 00:01", "%d/%m/%Y %H:%M")
        range_to_dt   = datetime.strptime(range_to   + " 23:59", "%d/%m/%Y %H:%M")
        query         = query.filter(created_date__range=(range_from_dt, range_to_dt))
        schedules_qs  = schedules_qs.filter(publish_at__range=(range_from_dt, range_to_dt))

    providers_list = [
        'email', 'site', 'fb_mkt', 'portais', 'off',
        'carteira-corretor', 'instagram', 'ia-luna', 'roleta-banca',
        'whatsapp-bot',
    ]
    answered_list = ['1', '2', '3']
    status_flow   = ['top', 'mid', 'end']

    total_providers = []
    for p in providers_list:
        q = query.filter(provider=p).count()
        if q > 0:
            total_providers.append({"name": p, "count": q})

    count = 0
    total_answered = []
    for a in answered_list:
        count += 1
        q = query.filter(status=a).count()
        total_answered.append({"status": count, "count": q})

    status = []
    for f in status_flow:
        for s in Condition.objects.filter(flow=f):
            q = query.filter(condition=s).count()
            status.append({"flow": f, "name": s.name, "count": q})

    total_operador = []
    if user_role == "clientes":
        for u in User.objects.filter(company=user.company, is_active=True):
            total_opened = query.filter(responsible=u).count()
            total_operador.append({"name": u.first_name, "count": total_opened})
    elif user_role == "centrais":
        for u in Central.getCompaniesFromCentral(user.central):
            total_opened = query.filter(central=user.central, company=u).count()
            total_operador.append({"name": u.name, "count": total_opened})

    # Funnel conversion rates
    total_top   = query.filter(top_condition__flow='top').count()
    total_mid   = query.filter(mid_condition__flow='mid').count()
    total_end   = query.filter(end_condition__flow='end').count()
    total_sales = query.filter(condition__name='Comprou').count()

    def safe_pct(num, den):
        try:
            return round((float(num) / float(den)) * 100, 2)
        except ZeroDivisionError:
            return 0

    conversions = {
        "top": safe_pct(total_mid,   total_top),
        "mid": safe_pct(total_end,   total_top),
        "end": safe_pct(total_sales, total_top),
    }

    # Campaigns
    campaigns_report = []
    for c in campaigns:
        leads_total = query.filter(campaign=c.name).count()
        if leads_total > 0:
            campaigns_report.append({"name": c.name, "count": leads_total})

    return Response({
        'range': {'from': range_from, 'to': range_to},
        'total': query.count(),
        'providers': total_providers,
        'status': status,
        'total_operador': total_operador,
        'total_answered': total_answered,
        'conversions': conversions,
        'schedules': {
            'total':     schedules_qs.count(),
            'effective': schedules_qs.filter(finished=True).count(),
        },
        'campaigns': campaigns_report,
    })

@api_view(['GET'])
@authentication_classes((SessionAuthentication, TokenAuthenticationClass))
def schedules(request):
    user = request.client
    user_role = user.role

    date = request.query_params.get('date', '')
    if not date:
        return Response(status=400)
    
    range_from = datetime.strptime(date + " 00:01", "%d/%m/%Y %H:%M")
    range_to = datetime.strptime(date + " 23:59", "%d/%m/%Y %H:%M")

    if user_role == "clientes":
        schedule = LeadSchedule.objects.active().select_related("lead").filter(central=user.central, company=user.company, publish_at__range=(range_from, range_to)).order_by('lead__responsible')
    elif user_role == "centrais":
        schedule = LeadSchedule.objects.active().select_related("lead").filter(central=user.central, publish_at__range=(range_from, range_to)).order_by('lead__responsible')
    else:
        schedule = LeadSchedule.objects.active().select_related("lead").filter(lead__responsible=user, publish_at__range=(range_from, range_to))

    def schedule_color(s):
        if s.schedule_type == "netiv_ia":       return "#9333EA"
        if s.schedule_type == "return_call":    return "#FF6D01"
        if s.schedule_type == "common" and s.finished: return "#2CBD67"
        if s.schedule_type == "marked_signature": return "#FAD02C"
        return "#1081A0"

    def schedule_type_label(s):
        if s.schedule_type == "netiv_ia":         return "IA"
        if s.schedule_type == "return_call":      return "Retornar Ligação"
        if s.schedule_type == "marked_signature": return "Assinar Contrato"
        if s.schedule_type == "common" and s.finished: return "Visita Concluída"
        return "Visita Agendada"

    sch = [{
        "lead_id":       s.lead.pk,
        "title":         s.lead.name,
        "start":         str(s.publish_at.strftime("%d/%m/%Y %H:%M")),
        "color":         schedule_color(s),
        "type":          schedule_type_label(s),
        "schedule_type": s.schedule_type,
        "finished":      s.finished if hasattr(s, 'finished') else False,
    } for s in schedule]

    return Response({
        'schedules': sch
    })


@api_view(['POST'])
@authentication_classes((SessionAuthentication, TokenAuthenticationClass))
def create_lead(request):
    user      = request.client
    user_role = user.role

    name           = request.data.get('name', '').strip()
    phone          = request.data.get('phone', '').strip()
    email          = request.data.get('email', '').strip()
    campaign       = request.data.get('campaign', '').strip()
    provider       = request.data.get('provider', 'off')
    responsible_id = request.data.get('responsible')

    if not name or not phone:
        return Response({'error': 'Nome e telefone são obrigatórios.'}, status=400)

    lead_company = None
    if user_role in ('clientes', 'operadores'):
        lead_company = user.company
    elif user_role == 'centrais':
        company_id = request.data.get('company')
        if company_id:
            lead_company = Company.objects.filter(pk=company_id, central=user.central).first()

    if lead_company:
        from chats.duplicate_lead import find_active_duplicate_lead, register_duplicate_entry_log
        existing_dup = find_active_duplicate_lead(lead_company, phone, email)
        if existing_dup:
            register_duplicate_entry_log(existing_dup, "App Mobile")
            return Response(ContextSerializer(existing_dup).data, status=200)

    source = str(uuid.uuid4()).replace('-', '')

    context = Context(
        central=user.central,
        status='1',
        provider=provider,
        strategic_origin='manual',
        source=source,
        name=name,
        phone=phone,
        email=email,
        campaign=campaign,
    )

    if user_role in ('clientes', 'operadores'):
        context.company = lead_company
        if user_role == 'operadores':
            context.responsible = user
        elif responsible_id:
            try:
                context.responsible = User.objects.get(pk=responsible_id, company=user.company)
            except User.DoesNotExist:
                pass
    elif user_role == 'centrais':
        if lead_company:
            context.company = lead_company
        if responsible_id:
            try:
                context.responsible = User.objects.get(pk=responsible_id)
            except User.DoesNotExist:
                pass

    context.save()
    Message(
        context=context,
        content=f"Nome: {name}\nE-mail: {email}\nTelefone: {phone}\nOrigem: {campaign}"
    ).save()

    try:
        from providers.helper import webhook_dispatch
        webhook_dispatch(context)
    except Exception:
        logger.exception("[webhook_dispatch] Falha ao disparar webhook do lead %s", context.pk)

    return Response(ContextSerializer(context).data, status=201)
