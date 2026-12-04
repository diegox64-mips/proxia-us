from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from chats.models import (
    Context,
    ContextHistory,
    LeadSchedule,
    VisitBookingCredit,
    VisitBookingEvent,
)
from chats.visit_booking import VISIT_TYPES, audit_start_at


class Command(BaseCommand):
    help = 'Marca evidências de agendamentos anteriores ao corte como legado.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--writers-paused', action='store_true')

    def handle(self, *args, **options):
        if options['apply'] and not options['writers_paused']:
            raise CommandError('Confirme que os escritores estão pausados.')

        cutoff = audit_start_at()
        schedules = LeadSchedule.objects.filter(
            created_date__lt=cutoff,
            schedule_type__in=VISIT_TYPES,
            publish_at__isnull=False,
        ).values('lead_id')
        status_changes = Q()
        for name in ('Agendado Visita', 'Visitou'):
            status_changes |= Q(change__iexact=name)
            status_changes |= Q(change__iexact=f'Adicionou: {name}')
        histories = ContextHistory.objects.filter(
            Q(field__istartswith='Agendamento')
            | (Q(field__iexact='Status') & status_changes),
            created_date__lt=cutoff,
        ).values('lead_id')
        candidates = Context.objects.filter(
            Q(pk__in=schedules)
            | Q(pk__in=histories)
            | Q(condition__name__iexact='Agendado Visita')
            | Q(condition__name__iexact='Visitou')
        ).exclude(
            pk__in=VisitBookingCredit.objects.filter(has_legacy=True).values('lead_id')
        ).order_by('pk')

        total = candidates.count()
        self.stdout.write(f'Candidatos a marcador de legado: {total}')
        if not options['apply']:
            self.stdout.write('Simulação: nenhuma escrita realizada.')
            return

        for lead_id in candidates.values_list('pk', flat=True).iterator(chunk_size=500):
            with transaction.atomic():
                lead = Context.objects.select_for_update().select_related('company').get(pk=lead_id)
                state, _ = VisitBookingCredit.objects.get_or_create(
                    lead_id=lead.pk,
                    defaults={'central_id': lead.central_id},
                )
                if state.has_legacy:
                    continue
                state.has_legacy = True
                state.save(update_fields=['has_legacy'])
                VisitBookingEvent.objects.create(
                    lead_id=lead.pk,
                    central_id=lead.central_id,
                    company_id=lead.company_id,
                    company_name=lead.company.name if lead.company else '',
                    source='legacy_baseline',
                    kind='legacy',
                    reason='prior_evidence',
                    resulting_revision=state.revision,
                )

        self.stdout.write('Legado marcado sem atribuir autoria nem alterar agendas.')
