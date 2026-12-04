import distributions
import simplejson as json
import time
import redis
import os

from chats.models import Context
from chats.models import Message

from providers.models import FacebookProvider
from providers.models import PushNotificationToken

from distributions.models import LandingPageDistribution
from distributions.models import CampaignFacebookDistribution
from distributions.models import WhatsappDistributionUser
from distributions.models import LeadTransferLog
from distributions.ta_audit import sync_ta_audit
from distributions.strategic import manual_assign_operator_locked
from distributions.models import ManualRouletteDistribution
from distributions.models import LeadTAState
from distributions.models import ProvisionalDistribution

from clients.models import Central, Company, User
from clients.models import AutomaticDistributionUser
from clients.models import AutomaticDistributionCompany

from chats.models import LeadSchedule

from distributions.concurrency import distribution_transaction, lock_central_shared

from clients.awshelper import NotificationHelper

from django.db import transaction
from django.db.models import Q
from django.utils import timezone


def _handled_by_strategic_distribution(context, send_notification=False):
    if not context or not getattr(context, "pk", None):
        return False
    from distributions.strategic import handle_automatic_distribution

    return handle_automatic_distribution(
        context, send_notification=send_notification,
    )


def dispatch_phone_call(origem, destino):
    r = redis.StrictRedis(host=os.environ['REDIS_URL'], port=6379, db=0)

    origem = (f"55{origem}").replace("(", "").replace(")", "").replace("-", "").replace(" ", "")
    destino = (f"55{destino}").replace("(", "").replace(")", "").replace("-", "").replace(" ", "")

    r.rpush('proxia.phonecall.input', json.dumps({"kind":"call","origem": origem,"destino":destino}))

#Basic Distribuition Company	
def sequential_to_companies(context, allow_manual_roulette=False):
    if context.central.on_duty:
        auto_dist = AutomaticDistributionCompany.objects.get(central=context.central)
        company = Company.objects.filter(central=context.central, on_duty=True, active=True).filter(~Q(pk__in=auto_dist.company.all())).first()
        if not company:
            auto_dist.company.clear()
            company = Company.objects.filter(central=context.central, on_duty=True, active=True).filter(~Q(pk__in=auto_dist.company.all())).first()
        if company:
            context.company = company
            context.save()
            auto_dist.company.add(company)
            print ("Sent lead to company: " + str(company.name))
            
            sequential_to_operators(
                context,
                allow_manual_roulette=allow_manual_roulette,
            )

def _notify_company_managers(context):
    if not context.company:
        return
    managers = User.objects.filter(
        company=context.company, groups__name='clientes', is_active=True
    )
    for manager in managers:
        send_push_notification(manager, context)


def _create_roulette_transfer_log(context, operator):
    LeadTransferLog.objects.create(
        central=context.central,
        company=context.company,
        lead=context,
        from_user=None,
        to_user=operator,
        performed_by=None,
        transfer_type='operator',
    )


def manual_roulette_to_operators(context, send_notification=False):
    """Delegate roulette assignments to the transactional TA service."""
    if _handled_by_strategic_distribution(context, send_notification):
        return
    if (
        context.provider == 'fb_mkt'
        and context.company_id
        and context.company.manual_roulette_enabled
    ):
        return


#Basic Distribuition Operator
def sequential_to_operators(
    context,
    send_notification=False,
    allow_manual_roulette=False,
):
    if _handled_by_strategic_distribution(context, send_notification):
        return
    if (
        allow_manual_roulette
        and context.provider == 'fb_mkt'
        and context.company
        and context.company.manual_roulette_enabled
    ):
        manual_roulette_to_operators(context, send_notification)
        return

    # PROTEÇÃO: Não sobrescrever responsible se do_not_redistribute=True
    if context.do_not_redistribute and context.responsible:
        return
    
    if context.company.on_duty:
        try:
            auto_dist = AutomaticDistributionUser.objects.get(company=context.company)
            user_on_duty = User.objects.filter(company=context.company, on_duty=True, is_active=True).filter(~Q(pk__in=auto_dist.users.all())).first()
            if not user_on_duty:
                auto_dist.users.clear()
                user_on_duty = User.objects.filter(company=context.company, on_duty=True, is_active=True).filter(~Q(pk__in=auto_dist.users.all())).first()
            if user_on_duty and not context.responsible:
                context.responsible = user_on_duty
                context.save()
                auto_dist.users.add(user_on_duty)
                print ("Sent lead to operator: " + str(user_on_duty.pk))
                if send_notification:
                    send_push_notification(context.responsible, context)
                
                if context.responsible.can_receive_phonecall:
                    dispatch_phone_call(context.responsible.phone, context.phone)

        except AutomaticDistributionUser.DoesNotExist:
            pass
    else:
        if send_notification:
            users = User.objects.filter(company=context.company, groups__name='clientes', is_active=True)
            for u in users:
                send_push_notification(u, context)

#Basic Whatsapp Distribuition Operator
def sequential_to_wpp_operators(context, send_notification = False):
    if _handled_by_strategic_distribution(context, send_notification):
        return
    print ("Start facebook campaign distribution to operators")
    lp = WhatsappDistributionUser.objects.filter(central=context.central, company=context.company).first()
    if lp and lp.base_users.exists():
        try:
            user = next(c for c in lp.users.all() if c.is_active)
        except StopIteration:
            users_list = list(lp.base_users.all())
            lp.users.add(*users_list)
            user = next(c for c in lp.users.all() if c.is_active)
        lp.users.remove(user)
        context.responsible = user
        context.save()
        print ("Sent lead to operator: " + str(user.pk))

#Facebook Ads Company
def fbcampaign_to_company(
    context,
    campaign,
    allow_manual_roulette=False,
):
    print ("Start facebook campaign distribution to company")
    companies = CampaignFacebookDistribution.objects.filter(central=context.central, company__isnull=True, fbid=campaign).first()
    if companies:
        try: 
            company = next(c for c in companies.companies.all() if c.active)
        except StopIteration:
            companies_list = list(companies.base_companies.all())
            companies.companies.add(*companies_list)
            company = next(c for c in companies.companies.all() if c.active)
        companies.companies.remove(company)
        context.company = company
        context.save()
        print ("Sent lead to company: " + str(company.name))

        if company.campaign_on_duty:
            fbcampaign_to_operators(context, campaign, True)
        elif company.on_duty or (
            allow_manual_roulette and company.manual_roulette_enabled
        ):
            sequential_to_operators(
                context,
                allow_manual_roulette=allow_manual_roulette,
            )
        
#Facebook Ads Operators
def fbcampaign_to_operators(context, campaign, send_notification = False):
    if _handled_by_strategic_distribution(context, send_notification):
        return
    print ("Start facebook campaign distribution to operators")
    lp = CampaignFacebookDistribution.objects.filter(central=context.central, company=context.company, fbid=campaign).first()
    if lp and lp.base_users.exists():
        try:
            user = next(c for c in lp.users.all() if c.is_active)
        except StopIteration:
            users_list = list(lp.base_users.all())
            lp.users.add(*users_list)
            user = next(c for c in lp.users.all() if c.is_active)
        lp.users.remove(user)
        context.responsible = user
        context.save()
        print ("Sent lead to operator: " + str(user.pk))
        if send_notification:
            send_push_notification(user, context)
        
        if context.responsible.can_receive_phonecall:
            dispatch_phone_call(context.responsible.phone, context.phone)
    else:
        if send_notification:
            users = User.objects.filter(company=context.company, groups__name='clientes', is_active=True)
            for u in users:
                send_push_notification(u, context)

#Landingpage to company
def lp_to_companie(context, form):
    companies = LandingPageDistribution.objects.filter(pk=form).first()
    try:
        company = next(c for c in companies.companies.all() if c.active)
    except StopIteration:
        companies_list = list(companies.base_companies.all())
        companies.companies.add(*companies_list)
        company = next(c for c in companies.companies.all() if c.active)
    companies.companies.remove(company)
    context.company = company
    context.save()
    print ("Sent lead to company: " + str(company.name))
    sequential_to_operators(context, True)

    if company.landingpages_on_duty:
        lp_to_operators(context, form, True)
    elif company.on_duty:
        sequential_to_operators(context)

#Landingpage to operator
def lp_to_operators(context, form, send_notification = False):
    if _handled_by_strategic_distribution(context, send_notification):
        return
    lp = LandingPageDistribution.objects.filter(pk=form).first()
    if lp and lp.base_users.exists():
        try:
            user = next(c for c in lp.users.all() if c.is_active)
        except StopIteration:
            users_list = list(lp.base_users.all())
            lp.users.add(*users_list)
            user = next(c for c in lp.users.all() if c.is_active)
        lp.users.remove(user)
        context.responsible = user
        context.save()
        print ("Sent lead to operator: " + str(user.pk))
        if send_notification:
            send_push_notification(user, context)
        
        if context.responsible.can_receive_phonecall:
            dispatch_phone_call(context.responsible.phone, context.phone)
    else:
        if send_notification:
            users = User.objects.filter(company=context.company, groups__name='clientes', is_active=True)
            for u in users:
                send_push_notification(u, context)
    
def distribution_orchestrator(
    context,
    campaign=None,
    webform=None,
    send_notification=True,
    allow_manual_roulette=False,
):
    if _handled_by_strategic_distribution(context, send_notification):
        return
    # PROTEÇÃO: Não redistribuir leads do NETIV ou com flag de proteção
    if context.provider == "netiv_ia" or context.do_not_redistribute:
        return  # Sai sem fazer nada
    
    if context.provider == "fb_mkt":
        if context.central and not context.company:
            if context.central.campaign_on_duty:
                fbcampaign_to_company(
                    context,
                    campaign,
                    allow_manual_roulette=allow_manual_roulette,
                )
            else:
                sequential_to_companies(
                    context,
                    allow_manual_roulette=allow_manual_roulette,
                )
        else:
            if context.company.campaign_on_duty:
                fbcampaign_to_operators(context, campaign, send_notification)
            else:
                sequential_to_operators(
                    context,
                    send_notification,
                    allow_manual_roulette=allow_manual_roulette,
                )
    
    if context.provider == "email":
        if context.central and not context.company:
            sequential_to_companies(context)
        else:
            sequential_to_operators(context, send_notification)
    
    if context.provider == "whatsapp-bot": 
        if context.company:
            sequential_to_wpp_operators(context, send_notification)

    if context.provider == "site":
        if context.central and not context.company:
            if context.central.landingpages_on_duty:
                lp_to_companie(context, webform)
            else:
                sequential_to_companies(context)
        else:
            if context.company.landingpages_on_duty:
                lp_to_operators(context, webform, send_notification)
            else:
                sequential_to_operators(context, send_notification)
    
    if context.provider == "off":
        if context.central and not context.company:
            sequential_to_companies(context)
        else:
            sequential_to_operators(context, send_notification)

def send_push_notification(user, lead):
    token = PushNotificationToken.objects.filter(user=user).first()
    if token:
        notification = NotificationHelper()
        name = ""
        if lead.name != None:
            name = lead.name

        return notification.send_message_to_endpoint("Você tem um novo cliente!", f"Clica e atenda {name} ", token.endpoint)

#Facebook Ads Operators
def provisional_distribution(contexts, distribution, user_role, performed_by=None):
    print ("Start provisional distribution")
    if user_role == "clientes":
        print ("distribute to operators")
        for c in contexts:
            preview = Context.objects.filter(pk=c).values(
                "company_id", "central_id",
            ).first()
            if not preview or preview["company_id"] != distribution.company_id:
                continue
            with distribution_transaction(
                'provisional_distribution_operator',
                company_id=preview["company_id"],
                central_id=preview["central_id"],
            ):
                lock_central_shared(preview["central_id"])
                company = Company.objects.select_for_update(of=('self',)).filter(
                    pk=preview["company_id"], central_id=preview["central_id"],
                ).first()
                if not company:
                    continue
                roulette = ManualRouletteDistribution.objects.select_for_update(
                    of=('self',),
                ).filter(company_id=company.pk).first()
                distribution = ProvisionalDistribution.objects.select_for_update().get(
                    pk=distribution.pk, company_id=company.pk,
                )
                context = Context.objects.select_for_update().filter(
                    pk=c, company=company, central_id=company.central_id,
                ).first()
                if not context:
                    continue
                state = LeadTAState.objects.select_for_update().filter(
                    lead=context,
                ).first()
                user = distribution.users.filter(
                    company=company, central=company.central,
                    groups__name="operadores", is_active=True,
                ).order_by("pk").first()
                if not user:
                    users_list = list(distribution.base_users.filter(
                        company=company, central=company.central,
                        groups__name="operadores", is_active=True,
                    ).order_by("pk"))
                    if not users_list:
                        continue
                    distribution.users.add(*users_list)
                    user = users_list[0]
                distribution.users.remove(user)
                manual_assign_operator_locked(
                    context, company, roulette, state, user, performed_by,
                )
            print ("Sent lead to operator: " + str(user.pk))
    else:
        for c in contexts:
            preview = Context.objects.filter(pk=c).values(
                "company_id", "central_id",
            ).first()
            if not preview:
                continue
            target_ids = sorted(set(
                distribution.companies.values_list("pk", flat=True)
            ) | set(distribution.base_companies.values_list("pk", flat=True)))
            company_ids = sorted(
                {pk for pk in [preview["company_id"], *target_ids] if pk}
            )
            with distribution_transaction(
                'provisional_distribution_company',
                company_id=preview["company_id"],
                central_id=preview["central_id"],
            ):
                lock_central_shared(preview["central_id"])
                locked_companies = list(Company.objects.filter(
                    pk__in=company_ids, central_id=preview["central_id"],
                ).order_by("pk").select_for_update(of=('self',)))
                by_id = {company.pk: company for company in locked_companies}
                list(ManualRouletteDistribution.objects.filter(
                    company_id__in=company_ids,
                ).order_by("company_id").select_for_update(
                    of=('self',),
                ).values_list("pk", flat=True))
                distribution = ProvisionalDistribution.objects.select_for_update().get(
                    pk=distribution.pk,
                )
                context = Context.objects.select_for_update().filter(
                    pk=c, central_id=preview["central_id"],
                    company_id=preview["company_id"],
                ).first()
                if not context:
                    continue
                state = LeadTAState.objects.select_for_update().filter(
                    lead=context,
                ).first()
                target = distribution.companies.filter(
                    pk__in=by_id, active=True, central_id=context.central_id,
                ).order_by("pk").first()
                if not target:
                    candidates = list(distribution.base_companies.filter(
                        pk__in=by_id, active=True,
                        central_id=context.central_id,
                    ).order_by("pk"))
                    if not candidates:
                        continue
                    distribution.companies.add(*candidates)
                    target = candidates[0]
                distribution.companies.remove(target)
                previous_responsible = context.responsible_id
                previous_company = context.company_id
                changed = (
                    previous_company != target.pk or previous_responsible is not None
                )
                context.company = target
                context.responsible = None
                context.status = "1"
                context.manual_distribution_protected = True
                context.strategic_transferred = True
                if changed:
                    context.assignment_revision += 1
                    context.assigned_at = timezone.now()
                context.save(update_fields=[
                    "company", "responsible", "status",
                    "manual_distribution_protected", "strategic_transferred",
                    "assignment_revision", "assigned_at",
                ])
                if state and state.status == "waiting":
                    state.status = "cancelled"
                    state.closed_at = timezone.now()
                    state.revision += 1
                    state.save(update_fields=["status", "closed_at", "revision"])
                    sync_ta_audit(
                        context, state,
                        reason="Transferencia manual; acompanhamento TA encerrado.",
                    )
                LeadTransferLog.objects.create(
                    central=context.central,
                    company_id=previous_company,
                    lead=context,
                    from_user_id=previous_responsible,
                    to_company=target,
                    performed_by=performed_by,
                    transfer_type='company',
                    event_kind='movement' if changed else 'decision',
                    source='manual',
                    reason_code='manual_transfer',
                    reason='Transferência manual para outra equipe; TA encerrado.',
                )

                schedule = LeadSchedule.get_schedule_by_lead(context)
                if schedule:
                    schedule.company = target
                    schedule.save()

            print ("Sent lead to company: " + str(target.name))
    
    distribution.delete()
