from clients.models import Company
from distributions.strategic import maintain_company

from django.core.management.base import BaseCommand
from django.db.models import Q

class Command(BaseCommand):
    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS('Successfully initiated Redistribution Leads by SLA'))

        companies = Company.objects.filter(active=True).filter(
            Q(redistribution__isnull=False)
            | Q(manual_roulette_enabled=True)
        )
        total = 0
        for company_id in companies.values_list("pk", flat=True).iterator(chunk_size=100):
            total += maintain_company(company_id)
        self.stdout.write(self.style.SUCCESS(
            "Concluído; decisões de TA processadas: {}".format(total)
        ))