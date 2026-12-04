from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from clients.models import Company, User
from .forms import DealForm, DealTermsForm, FollowUpTaskForm, PropertyForm
from .matching import find_matching_properties
from .models import DealStageEvent, FollowUpTask, Property, RealEstateDeal
from .services import complete_followup, transition_deal


def _profile(request):
    try:
        return User.objects.select_related('central', 'company').get(pk=request.user.pk)
    except User.DoesNotExist:
        raise PermissionDenied


def _scope(user):
    if user.is_superuser:
        return Property.objects.all(), RealEstateDeal.objects.all(), FollowUpTask.objects.all()
    if user.groups.filter(name='centrais').exists():
        companies = Company.objects.filter(central=user.central)
        return (Property.objects.filter(company__in=companies),
                RealEstateDeal.objects.filter(company__in=companies),
                FollowUpTask.objects.filter(company__in=companies))
    if not user.company_id:
        raise PermissionDenied
    return (Property.objects.filter(central=user.central, company=user.company),
            RealEstateDeal.objects.filter(central=user.central, company=user.company),
            FollowUpTask.objects.filter(central=user.central, company=user.company))


@login_required(login_url='/login/')
def home(request):
    user = _profile(request)
    properties, deals, tasks = _scope(user)
    deal_form = DealForm(user=user)
    form = PropertyForm(user=user)
    if request.method == 'POST':
        if request.POST.get('action') == 'deal':
            deal_form = DealForm(request.POST, user=user)
            if deal_form.is_valid():
                with transaction.atomic():
                    deal = deal_form.save(commit=False)
                    deal.central, deal.company = deal.lead.central, deal.lead.company
                    if user.company_id and deal.company_id != user.company_id:
                        raise PermissionDenied
                    deal.full_clean()
                    deal.save()
                    DealStageEvent.objects.create(deal=deal, from_stage='', to_stage=deal.stage,
                                                  changed_by=user, note='Oportunidade criada.')
                messages.success(request, 'Oportunidade criada.')
                return redirect('realestate_home')
        else:
            form = PropertyForm(request.POST, user=user)
            if form.is_valid():
                prop = form.save(commit=False)
                prop.company = form.cleaned_data['company']
                prop.central = prop.company.central
                prop.full_clean()
                prop.save()
                messages.success(request, 'Imóvel cadastrado.')
                return redirect('realestate_home')
    return render(request, 'realestate/home.html', {
        'form': form, 'properties': properties.select_related('company', 'development')[:100],
        'deals': deals.select_related('lead', 'assigned_to')[:100],
        'tasks': tasks.filter(status=FollowUpTask.Status.OPEN).select_related('deal')[:100],
        'deal_form': deal_form, 'stages': RealEstateDeal.Stage.choices,
        'financing_types': RealEstateDeal.FinancingType.choices,
        'user_role': user.role, 'user': user,
    })


@login_required(login_url='/login/')
def add_followup(request, deal_id):
    user = _profile(request)
    _, deals, _ = _scope(user)
    deal = get_object_or_404(deals, pk=deal_id)
    if request.method != 'POST':
        return redirect('realestate_home')
    form = FollowUpTaskForm(request.POST, user=user, company=deal.company)
    if form.is_valid():
        task = form.save(commit=False)
        task.central, task.company, task.deal = deal.central, deal.company, deal
        task.full_clean()
        task.save()
        messages.success(request, 'Follow-up agendado.')
    else:
        messages.error(request, 'Confira os dados da tarefa.')
    return redirect('realestate_home')


@login_required(login_url='/login/')
def advance_deal(request, deal_id):
    user = _profile(request)
    _, deals, _ = _scope(user)
    deal = get_object_or_404(deals, pk=deal_id)
    if request.method == 'POST':
        try:
            transition_deal(deal=deal, new_stage=request.POST.get('stage', ''), user=user,
                            note=request.POST.get('note', '')[:500])
            messages.success(request, 'Etapa atualizada e registrada no histórico.')
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
    return redirect('realestate_home')


@login_required(login_url='/login/')
def update_deal_terms(request, deal_id):
    user = _profile(request)
    _, deals, _ = _scope(user)
    deal = get_object_or_404(deals, pk=deal_id)
    if request.method == 'POST':
        form = DealTermsForm(request.POST, instance=deal)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.full_clean()
            updated.save()
            messages.success(request, 'Detalhes de oferta, depósito, escrow e financiamento salvos.')
        else:
            messages.error(request, 'Confira os valores e as datas da transação.')
    return redirect('realestate_home')


@login_required(login_url='/login/')
def finish_task(request, task_id):
    user = _profile(request)
    _, _, tasks = _scope(user)
    task = get_object_or_404(tasks, pk=task_id)
    if request.method == 'POST':
        try:
            complete_followup(task=task, user=user)
            messages.success(request, 'Follow-up concluído.')
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
    return redirect('realestate_home')
