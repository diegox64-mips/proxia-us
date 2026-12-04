from django.http import JsonResponse
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q
from django.utils import timezone
from datetime import datetime, timedelta
import json

from salesmanagement.models import Empreendimento, Block, Unit, Reservation, Proposal, Contract
from chats.models import Context, ContextHistory, LeadSchedule, VisitBookingCredit
from chats.visit_booking import BookingConflict, save_schedule
from .jwt_auth import jwt_required

# Serializers helper functions
def serialize_empreendimento(emp):
    """Serialize Empreendimento model for API response."""
    return {
        'id': emp.id,
        'name': emp.name,
        'social_reason': emp.social_reason or '',
        'details': emp.details or '',
        'city': emp.city or '',
        'state': emp.state or '',
        'comercial_status': emp.comercial_status or '',
        'work_status': emp.work_status or '',
        'is_active': emp.is_active,
        'segment': emp.segment or '',
        'construction_type': emp.construction_type or '',
        'address': emp.address or '',
        'neighborhood': emp.neighborhood or '',
        'central_id': emp.central_id,
        'created_at': emp.created_date.isoformat() if emp.created_date else None,
        'updated_at': emp.modified_date.isoformat() if emp.modified_date else None,
    }

def serialize_block(block):
    """Serialize Block model for API response."""
    return {
        'id': block.id,
        'empreendimento_id': block.empreendimento_id,
        'name': block.name,
    }

def serialize_unit(unit):
    """Serialize Unit model for API response."""
    return {
        'id': unit.id,
        'empreendimento_id': unit.empreendimento_id,
        'block_id': unit.block_id,
        'block_name': unit.block.name if unit.block else None,
        'name': unit.name,
        'number': unit.number,
        'total_area': float(unit.total_area) if unit.total_area else None,
        'price': float(unit.price) if unit.price else None,
        'average_price': float(unit.average_price) if unit.average_price else None,
        'status': unit.status,
        'floor': unit.floor,
        'characteristics': unit.characteristics or '',
    }

def serialize_lead(lead):
    """Serialize Context (lead) model for API response."""
    return {
        'id': lead.id,
        'name': lead.name,
        'phone': lead.phone,
        'email': lead.email or '',
        'source': lead.source or '',
        'status': lead.status,
        'rating': lead.rating or '',
        'enterprise': lead.enterprise or '',
        'central_id': lead.central_id,
        'responsible_id': lead.responsible_id,
        'responsible_name': lead.responsible.first_name if lead.responsible else None,
        'created_at': lead.created_date.isoformat() if lead.created_date else None,
        'updated_at': lead.modified_date.isoformat() if lead.modified_date else None,
    }

def serialize_schedule(schedule):
    """Serialize LeadSchedule model for API response."""
    return {
        'id': schedule.id,
        'lead_id': schedule.lead_id,
        'lead_name': schedule.lead.name if schedule.lead else None,
        'lead_phone': schedule.lead.phone if schedule.lead else None,
        'schedule_type': schedule.schedule_type or 'common',
        'finished': schedule.finished,
        'outcome': schedule.outcome,
        'completion_recorded_at': (
            schedule.completion_recorded_at.isoformat()
            if schedule.completion_recorded_at else None
        ),
        'publish_at': schedule.publish_at.isoformat() if schedule.publish_at else None,
        'central_id': schedule.central_id,
        'company_id': schedule.company_id,
        'created_at': schedule.created_date.isoformat() if schedule.created_date else None,
        'updated_at': schedule.modified_date.isoformat() if schedule.modified_date else None,
    }

# === Empreendimentos / Espelho de Venda ===
@jwt_required(allowed_issuers=['netiv'])
@require_http_methods(["GET"])
def empreendimentos_list(request):
    """List all empreendimentos with basic info."""
    query = Empreendimento.objects.all()
    
    # Filter by comercial_status if provided
    status_filter = request.GET.get('status')
    if status_filter:
        query = query.filter(comercial_status=status_filter)
    
    # Filter by is_active
    active_filter = request.GET.get('is_active')
    if active_filter is not None:
        query = query.filter(is_active=(active_filter == 'true'))
    
    # Filter by central if provided
    central_id = request.GET.get('central_id')
    if central_id:
        query = query.filter(central_id=central_id)
    
    empreendimentos = query.select_related('central').order_by('name')
    
    return JsonResponse({
        'empreendimentos': [serialize_empreendimento(emp) for emp in empreendimentos],
        'count': empreendimentos.count()
    })

@jwt_required(allowed_issuers=['netiv'])
@require_http_methods(["GET"])
def empreendimento_detail(request, empreendimento_id):
    """Get empreendimento details with blocks and units."""
    try:
        emp = Empreendimento.objects.get(id=empreendimento_id)
    except Empreendimento.DoesNotExist:
        return JsonResponse({'error': 'Empreendimento not found'}, status=404)
    
    # Get blocks
    blocks = Block.objects.filter(empreendimento=emp).order_by('name')
    
    # Get units with block info
    units = Unit.objects.filter(empreendimento=emp).select_related('block').order_by('name')
    
    return JsonResponse({
        'empreendimento': serialize_empreendimento(emp),
        'blocks': [serialize_block(block) for block in blocks],
        'units': [serialize_unit(unit) for unit in units],
        'blocks_count': blocks.count(),
        'units_count': units.count()
    })

@jwt_required(allowed_issuers=['netiv'])
@require_http_methods(["GET"])
def empreendimento_units(request, empreendimento_id):
    """Get units for a specific empreendimento with optional filters."""
    try:
        emp = Empreendimento.objects.get(id=empreendimento_id)
    except Empreendimento.DoesNotExist:
        return JsonResponse({'error': 'Empreendimento not found'}, status=404)
    
    units_query = Unit.objects.filter(empreendimento=emp).select_related('block')
    
    # Filter by status
    status_filter = request.GET.get('status')
    if status_filter:
        units_query = units_query.filter(status=status_filter)
    
    # Filter by block
    block_id = request.GET.get('block_id')
    if block_id:
        units_query = units_query.filter(block_id=block_id)
    
    units = units_query.order_by('name')
    
    return JsonResponse({
        'empreendimento_id': emp.id,
        'empreendimento_name': emp.name,
        'units': [serialize_unit(unit) for unit in units],
        'count': units.count()
    })

# === Leads CRM ===
@jwt_required(allowed_issuers=['netiv'])
@require_http_methods(["GET"])
def leads_list(request):
    """List leads with optional filters."""
    leads_query = Context.objects.all().select_related('central', 'responsible')
    
    # Filter by phone
    phone = request.GET.get('phone')
    if phone:
        leads_query = leads_query.filter(phone__icontains=phone)
    
    # Filter by status
    status = request.GET.get('status')
    if status:
        leads_query = leads_query.filter(status=status)
    
    # Filter by rating
    rating = request.GET.get('rating')
    if rating:
        leads_query = leads_query.filter(rating=rating)
    
    # Filter by central
    central_id = request.GET.get('central_id')
    if central_id:
        leads_query = leads_query.filter(central_id=central_id)
    
    # Filter by date range
    date_from = request.GET.get('date_from')
    if date_from:
        try:
            date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
            leads_query = leads_query.filter(created_date__date__gte=date_from)
        except ValueError:
            return JsonResponse({'error': 'Invalid date_from format. Use YYYY-MM-DD'}, status=400)
    
    date_to = request.GET.get('date_to')
    if date_to:
        try:
            date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
            leads_query = leads_query.filter(created_date__date__lte=date_to)
        except ValueError:
            return JsonResponse({'error': 'Invalid date_to format. Use YYYY-MM-DD'}, status=400)
    
    # Pagination
    page = int(request.GET.get('page', 1))
    page_size = min(int(request.GET.get('page_size', 50)), 100)  # Max 100 per page
    offset = (page - 1) * page_size
    
    total_count = leads_query.count()
    leads = leads_query.order_by('-created_date')[offset:offset + page_size]
    
    return JsonResponse({
        'leads': [serialize_lead(lead) for lead in leads],
        'pagination': {
            'page': page,
            'page_size': page_size,
            'total_count': total_count,
            'total_pages': (total_count + page_size - 1) // page_size
        }
    })

@csrf_exempt
@jwt_required(allowed_issuers=['netiv'])
@require_http_methods(["GET", "PUT"])
def lead_dispatch(request, lead_id):
    """Dispatch GET → lead_detail, PUT → lead_update."""
    if request.method == 'GET':
        return _lead_detail(request, lead_id)
    return _lead_update(request, lead_id)

def _lead_detail(request, lead_id):
    """Get lead details with history (internal)."""
    try:
        lead = Context.objects.get(id=lead_id)
    except Context.DoesNotExist:
        return JsonResponse({'error': 'Lead not found'}, status=404)
    
    history = ContextHistory.objects.filter(lead=lead).order_by('-created_date')[:50]
    
    lead_data = serialize_lead(lead)
    lead_data['history'] = [
        {
            'id': h.id,
            'field': h.field,
            'change': h.change,
            'responsible': h.responsible,
            'created_at': h.created_date.isoformat() if h.created_date else None,
        }
        for h in history
    ]
    return JsonResponse(lead_data)

def _lead_update(request, lead_id):
    """Update lead information."""
    try:
        lead = Context.objects.get(id=lead_id)
    except Context.DoesNotExist:
        return JsonResponse({'error': 'Lead not found'}, status=404)
    
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    
    # Mapear campo temperature do Netiv para rating do Django
    if 'temperature' in data:
        data['rating'] = data.pop('temperature')
    
    # Update allowed fields
    allowed_fields = ['name', 'phone', 'email', 'status', 'rating', 'responsible_id']
    updated_fields = []
    
    for field in allowed_fields:
        if field in data:
            old_value = getattr(lead, field)
            new_value = data[field]
            
            if old_value != new_value:
                setattr(lead, field, new_value)
                updated_fields.append(field)
                
                # Create history record
                ContextHistory.objects.create(
                    lead=lead,
                    field=field,
                    change=f'{old_value} → {new_value}',
                    responsible='Netiv API'
                )
    
    if updated_fields:
        lead.save()
    
    return JsonResponse({
        'lead': serialize_lead(lead),
        'updated_fields': updated_fields
    })

# === Agenda ===
@csrf_exempt
@jwt_required(allowed_issuers=['netiv'])
@require_http_methods(["GET", "POST"])
def schedules_dispatch(request):
    """Dispatch GET → schedules_list, POST → schedule_create."""
    if request.method == 'GET':
        return _schedules_list(request)
    return _schedule_create(request)

def _schedules_list(request):
    """List schedules with optional filters."""
    schedules_query = LeadSchedule.objects.active().select_related('lead')
    
    # Filter by lead
    lead_id = request.GET.get('lead_id')
    if lead_id:
        schedules_query = schedules_query.filter(lead_id=lead_id)
    
    # Filter by central
    central_id = request.GET.get('central_id')
    if central_id:
        schedules_query = schedules_query.filter(central_id=central_id)
    
    # Filter by finished
    finished = request.GET.get('finished')
    if finished is not None:
        schedules_query = schedules_query.filter(finished=(finished == 'true'))
    
    # Filter by schedule_type
    schedule_type = request.GET.get('schedule_type')
    if schedule_type:
        schedules_query = schedules_query.filter(schedule_type=schedule_type)
    
    # Filter by date range (based on publish_at)
    date_from = request.GET.get('date_from')
    if date_from:
        try:
            date_from = datetime.strptime(date_from, '%Y-%m-%d').date()
            schedules_query = schedules_query.filter(publish_at__date__gte=date_from)
        except ValueError:
            return JsonResponse({'error': 'Invalid date_from format. Use YYYY-MM-DD'}, status=400)
    
    date_to = request.GET.get('date_to')
    if date_to:
        try:
            date_to = datetime.strptime(date_to, '%Y-%m-%d').date()
            schedules_query = schedules_query.filter(publish_at__date__lte=date_to)
        except ValueError:
            return JsonResponse({'error': 'Invalid date_to format. Use YYYY-MM-DD'}, status=400)
    
    schedules = schedules_query.order_by('-created_date')
    
    return JsonResponse({
        'schedules': [serialize_schedule(schedule) for schedule in schedules],
        'count': schedules.count()
    })

def _schedule_create(request):
    """Create a new schedule (internal)."""
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    
    # Validate required fields
    if 'lead_id' not in data:
        return JsonResponse({'error': 'Missing required field: lead_id'}, status=400)
    
    try:
        lead = Context.objects.get(id=data['lead_id'])
    except Context.DoesNotExist:
        return JsonResponse({'error': 'Lead not found'}, status=400)
    
    # Parse publish_at datetime if provided
    publish_at = None
    if 'publish_at' in data:
        try:
            publish_at = datetime.fromisoformat(data['publish_at'])
        except (ValueError, TypeError):
            return JsonResponse({'error': 'Invalid publish_at format. Use ISO 8601'}, status=400)
    
    try:
        schedule, event, revision, replayed = save_schedule(
            lead_id=lead.pk,
            source='netiv_api',
            operation_id=data.get('operation_id'),
            expected_revision=data.get('expected_revision'),
            create_new=True,
            values={
                'schedule_type': data.get('schedule_type', 'common'),
                'publish_at': publish_at,
            },
        )
    except BookingConflict as exc:
        return JsonResponse({'error': str(exc)}, status=409)
    except ValidationError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    
    return JsonResponse({
        'schedule': serialize_schedule(schedule),
        'created': not replayed,
        'revision': revision,
        'replayed': replayed,
    }, status=201)

@csrf_exempt
@jwt_required(allowed_issuers=['netiv'])
@require_http_methods(["PATCH"])
def schedule_update(request, schedule_id):
    """Update schedule status or other fields."""
    try:
        schedule = LeadSchedule.objects.get(id=schedule_id)
    except LeadSchedule.DoesNotExist:
        return JsonResponse({'error': 'Schedule not found'}, status=404)

    if schedule.is_history:
        return JsonResponse({'error': 'Agendamento histórico é somente leitura.'}, status=409)
    
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)

    # Mapear campos do Netiv para campos do Django
    field_mapping = {
        'status': 'outcome',
        'publish_at': 'publish_at',
        'schedule_type': 'schedule_type',
    }

    # Update allowed fields supported by LeadSchedule
    allowed_fields = ['schedule_type', 'outcome', 'publish_at']
    updated_fields = []
    
    for netiv_field, django_field in field_mapping.items():
        if netiv_field in data:
            old_value = getattr(schedule, django_field)
            new_value = data[netiv_field]
            
            # CANCELADO é um resultado de cancelamento, não uma visita realizada.
            if netiv_field == 'status' and new_value == 'CANCELADO':
                new_value = 'cancelled'
            elif netiv_field == 'status':
                continue
            
            # Parse publish_at as datetime
            if netiv_field == 'publish_at' and isinstance(new_value, str):
                try:
                    new_value = datetime.fromisoformat(new_value)
                except (ValueError, TypeError):
                    return JsonResponse({'error': 'Invalid publish_at format. Use ISO 8601'}, status=400)
            
            if old_value != new_value:
                setattr(schedule, django_field, new_value)
                updated_fields.append(django_field)
    
    if updated_fields:
        values = {
            field: getattr(schedule, field)
            for field in ('publish_at', 'schedule_type', 'outcome')
            if field in updated_fields
        }
        try:
            schedule, event, revision, replayed = save_schedule(
                lead_id=schedule.lead_id,
                schedule_id=schedule.pk,
                source='netiv_api',
                operation_id=data.get('operation_id'),
                expected_revision=data.get('expected_revision'),
                values=values,
                booking_action='publish_at' in values,
            )
        except BookingConflict as exc:
            return JsonResponse({'error': str(exc)}, status=409)
        except ValidationError as exc:
            return JsonResponse({'error': str(exc)}, status=400)
    else:
        revision = VisitBookingCredit.objects.filter(lead_id=schedule.lead_id).values_list('revision', flat=True).first() or 0
        replayed = False

    return JsonResponse({
        'schedule': serialize_schedule(schedule),
        'updated_fields': updated_fields,
        'revision': revision,
        'replayed': replayed,
    })
