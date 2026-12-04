from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import DealStageEvent, FollowUpTask, RealEstateDeal

STAGE_FLOW = {
    'new': {'qualified', 'lost'},
    'qualified': {'touring', 'offer', 'lost'},
    'touring': {'offer', 'lost'},
    'offer': {'qualified', 'offer_accepted', 'lost'},
    'offer_accepted': {'earnest_money', 'offer', 'lost'},
    'earnest_money': {'due_diligence', 'appraisal', 'financing', 'lost'},
    'due_diligence': {'appraisal', 'financing', 'closing', 'lost'},
    'appraisal': {'financing', 'closing', 'lost'},
    'financing': {'closing', 'lost'},
    'closing': {'closed', 'lost'},
    'closed': set(), 'lost': set(),
}


def _assert_team_access(*, user, central_id, company_id):
    if user.is_superuser:
        return
    if user.central_id != central_id:
        raise ValidationError('A oportunidade ou tarefa não pertence à sua central.')
    if user.groups.filter(name='centrais').exists():
        return
    if user.company_id != company_id:
        raise ValidationError('A oportunidade ou tarefa não pertence à sua equipe.')


@transaction.atomic
def transition_deal(*, deal, new_stage, user, note=''):
    deal = RealEstateDeal.objects.select_for_update().get(pk=deal.pk)
    _assert_team_access(user=user, central_id=deal.central_id, company_id=deal.company_id)
    if new_stage not in STAGE_FLOW.get(deal.stage, set()):
        raise ValidationError(f'Transição inválida: {deal.stage} → {new_stage}.')
    previous = deal.stage
    deal.stage = new_stage
    deal.full_clean()
    deal.save(update_fields=['stage', 'updated_at'])
    DealStageEvent.objects.create(deal=deal, from_stage=previous, to_stage=new_stage,
                                  changed_by=user, note=note)
    return deal


@transaction.atomic
def complete_followup(*, task, user):
    task = FollowUpTask.objects.select_for_update().get(pk=task.pk)
    _assert_team_access(user=user, central_id=task.central_id, company_id=task.company_id)
    if task.status != FollowUpTask.Status.OPEN:
        raise ValidationError('Somente uma tarefa aberta pode ser concluída.')
    task.status = FollowUpTask.Status.DONE
    task.completed_at = timezone.now()
    task.completed_by = user
    task.save(update_fields=['status', 'completed_at', 'completed_by'])
    return task


def has_current_contact_consent(*, lead, channel):
    latest = lead.communication_consents.filter(channel=channel).order_by('-recorded_at').first()
    return bool(latest and latest.granted)
