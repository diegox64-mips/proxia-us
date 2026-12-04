import base64
from datetime import datetime, timedelta
from django.utils import timezone
from django.core.exceptions import ValidationError

from chats.models import Context
from chats.models import Condition
from chats.models import Message
from chats.models import LeadSchedule
from chats.models import ContextHistory
from chats.visit_booking import BookingConflict, save_schedule
from chats.services import LeadAssignmentChanged, lock_lead_for_edit
from distributions.concurrency import DistributionBusy

from providers.models import WhatsappProvider

from clients.awshelper import WhatsappProviderHelper

from api.validators import CreateMessageSerializer
from api.validators import LeadUpdateValidation

from bff_mobile.serializers import MessageSerializer
from bff_mobile.serializers import ContextDetailsSerializer
from bff_mobile.serializers import ContextHistorySerializer
from bff_mobile.serializers import LeadScheduleSerializer
from bff_mobile.serializers import ContextSerializer
from bff_mobile.serializers import ConditionSerializer

from rest_framework.response import Response
from rest_framework.decorators import api_view

from api.decorators import token_required
from distributions.helper import sequential_to_wpp_operators
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger


@api_view(['GET'])
@token_required
def contexts_list(request):
    if request.method == 'GET':
        leads = Context.objects.select_related("condition").filter(central__pk__in=["165", "1"], company__pk__in=["7335", "1"])
        if request.query_params.get('name'):
            leads = leads.filter(name__icontains=request.query_params.get('name'))

        if request.query_params.get('status'):
            leads = leads.filter(condition__pk=request.query_params.get('status'))
        
        if request.query_params.get('date'):
            date = request.query_params.get('date')
            date = datetime.strptime(date, "%d/%m/%Y")
            leads = leads.filter(created_date__gte=date.date(), created_date__lt=date.date()+timedelta(days=1))
        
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

        page_size = min(int(request.query_params.get('limit', 20)), 20)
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

        last_update = [
        {
            "label": "N/A",
            "value": "0"
        }, {
            "label": "15 min",
            "value": "900"
        }, {
            "label": "1 hora",
            "value": "3600"
        }, {
            "label": "4 horas",
            "value": "14400"
        }, {
            "label": "8 horas",
            "value": "28800"
        }, {
            "label": "12 horas",
            "value": "43200"
        }, {
            "label": "16 horas",
            "value": "57600"
        }, {
            "label": "Mais de 16 horas",
            "value": "57601"
        }
    ]
        
    conditions = Condition.get_all_status()
    conditions = ConditionSerializer(conditions, many=True)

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
            "last_update": last_update
        }
    })

@api_view(['GET'])
@token_required
def contexts_list_v1_1(request):
    if request.method == 'GET':
        company = request.query_params.get('company')
        if not company:
            return Response(status=400)
        if company not in ["7335", "7606", "1"]:
            return Response(status=403)

        leads = Context.objects.select_related("condition").filter(central__pk__in=["165", "1"], company__pk__in=[company])
        if request.query_params.get('name'):
            leads = leads.filter(name__icontains=request.query_params.get('name'))

        if request.query_params.get('status'):
            leads = leads.filter(condition__pk=request.query_params.get('status'))
        
        if request.query_params.get('date'):
            date = request.query_params.get('date')
            date = datetime.strptime(date, "%d/%m/%Y")
            leads = leads.filter(created_date__gte=date.date(), created_date__lt=date.date()+timedelta(days=1))
        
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

        page_size = min(int(request.query_params.get('limit', 20)), 20)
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

        last_update = [
        {
            "label": "N/A",
            "value": "0"
        }, {
            "label": "15 min",
            "value": "900"
        }, {
            "label": "1 hora",
            "value": "3600"
        }, {
            "label": "4 horas",
            "value": "14400"
        }, {
            "label": "8 horas",
            "value": "28800"
        }, {
            "label": "12 horas",
            "value": "43200"
        }, {
            "label": "16 horas",
            "value": "57600"
        }, {
            "label": "Mais de 16 horas",
            "value": "57601"
        }
    ]
        
    conditions = Condition.get_all_status()
    conditions = ConditionSerializer(conditions, many=True)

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
            "last_update": last_update
        }
    })


@api_view(['GET', 'PUT'])
@token_required
def context_details(request, id):
    try:
        context = Context.objects.get(pk=id)
    except Context.DoesNotExist:
        return Response(status=404)

    if request.method == 'GET':
        messages = Message.objects.filter(context=context).order_by('created_date')
        messages = MessageSerializer(messages, many=True)

        history = ContextHistory.objects.filter(lead_id=context.pk)
        history = ContextHistorySerializer(history, many=True)

        schedule = LeadSchedule.get_schedule_by_lead(context)
        schedule = LeadScheduleSerializer(schedule)

        serializer = ContextDetailsSerializer(context)
        
        return Response({
            "lead": serializer.data,
            "messages": messages.data,
            "history": history.data,
            "schedule": schedule.data,
        })

    if request.method == 'PUT':
        try:
            with lock_lead_for_edit(
                context.pk, None, request.data.get('assignment_revision'),
            ) as (context, state):
                return _update_legacy_context(request, context)
        except LeadAssignmentChanged:
            return Response(
                {"detail": "O lead mudou. Recarregue antes de editar."},
                status=409,
            )
        except BookingConflict as exc:
            return Response({"detail": str(exc)}, status=409)
        except ValidationError as exc:
            return Response({"detail": str(exc)}, status=400)
        except DistributionBusy:
            return Response(
                {"detail": "A operação não foi concluída. Aguarde e tente novamente."},
                status=503,
            )


def _update_legacy_context(request, context):
    if request.method == 'PUT':
        lead = LeadUpdateValidation(data=request.data)
        if not lead.is_valid(raise_exception=True):
            return Response(status=400)
        
        lead = lead.data

        history_context(context, request.data)

        if context.first_response == None:
            context.first_response = timezone.now()

        if request.data.get('name'):
            context.name = lead["name"]
        if request.data.get('phone'):
            context.phone = lead["phone"]
        if request.data.get('email'):
            context.email = lead["email"]
        if request.data.get('total_income'):    
            context.total_income = lead["total_income"]

        schedule_date = None
        if request.data.get('schedule'):
            schedule_date = datetime.strptime(request.data.get('schedule'), "%d/%m/%Y %H:%M")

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
                source='legacy_api',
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
        
def history_context(context, request):
    if request.get('comments'):
        ContextHistory(lead=context, field='Obs.', change='Adicionou: ' + request.get('comments'), responsible=".").save()

    if request.get('condition'):
        condition = Condition.objects.get(pk=request.get('condition')) if request.get('condition') else None
        if not context.condition:
            ContextHistory(lead=context, field='Status', change='Adicionou: ' + condition.name, responsible=".").save()
        elif context.condition and str(context.condition.pk) != str(request.get('condition')):
            ContextHistory(lead=context, field='Status', change=condition.name, responsible=".").save()

@api_view(['POST'])
@token_required
def context_create_message(request, id):
    try:
        context = Context.objects.get(pk=id)
    except Context.DoesNotExist:
        return Response(status=404)

    if request.method == 'POST':
        serializer = CreateMessageSerializer(data=request.data)
        if serializer.is_valid(raise_exception=True):
            data = serializer.data

        whatsapp = WhatsappProvider.objects.filter(central=context.central, company=context.company).first()
        if whatsapp:
            atom = WhatsappProviderHelper()
            lead_phone = context.phone.replace('(', "").replace(')', "").replace(' ', "").replace('-', "")
            lead_phone = "55" + lead_phone + "@c.us"
            
            if data["message_type"] == "text":
                atom.send_message(whatsapp.number, lead_phone, data["message"])
                message = Message(context=context, content=data["message"], internal=True)
                message.save()

            else:
                atom.send_media_message(whatsapp.number, lead_phone, data["media"]["content"])

                message = Message(context=context, content=data["media"]["content"], internal=True, media=data["media"]["content"], message_type="media")
                message.save()
            
            if not context.first_response:
                context.first_response = timezone.now()

        return Response(status=201)

@api_view(['POST'])
@token_required
def distribute_context(request, id):
    try:
        context = Context.objects.get(pk=id)
    except Context.DoesNotExist:
        return Response(status=404)

    if request.method == 'POST':
        sequential_to_wpp_operators(context, True)
        return Response(status=200)
