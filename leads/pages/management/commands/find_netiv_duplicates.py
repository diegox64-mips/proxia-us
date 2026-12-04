from django.core.management.base import BaseCommand
from chats.models import Context
from django.db.models import Count
from django.db.models import Q


class Command(BaseCommand):
    help = 'Identifica leads duplicados do NETIV por telefone'

    def add_arguments(self, parser):
        parser.add_argument(
            '--phone',
            type=str,
            help='Analisar apenas um telefone específico',
        )
        parser.add_argument(
            '--export',
            action='store_true',
            help='Exportar para CSV',
        )

    def handle(self, *args, **options):
        if options['phone']:
            # Análise de um telefone específico
            from chats.duplicate_lead import normalize_phone
            phone = normalize_phone(options['phone'])
            
            leads = Context.objects.filter(
                Q(provider="netiv_ia") | Q(provider="netiv_ia"),
                phone=phone
            ).order_by('created_date')
            
            if leads.count() <= 1:
                self.stdout.write(f"✅ Telefone {phone}: Nenhum duplicado encontrado")
                return
                
            self.stdout.write(f"\n📞 Telefone: {phone} ({leads.count()} leads)")
            for lead in leads:
                self.stdout.write(
                    f"  - ID {lead.id} | Criado: {lead.created_date} | "
                    f"Corretor: {lead.responsible.get_full_name() if lead.responsible else 'Nenhum'} | "
                    f"Netiv Conv ID: {lead.netiv_conversation_id or 'N/A'}"
                )
            return
        
        # Análise geral de duplicados
        duplicates = Context.objects.filter(
            Q(provider="netiv_ia") | Q(provider="netiv_ia"),
            phone__isnull=False
        ).values('phone').annotate(
            count=Count('id')
        ).filter(count__gt=1).order_by('-count')
        
        total_duplicates = 0
        total_duplicate_leads = 0
        
        self.stdout.write("\n🔍 Análise de Leads Duplicados do NETIV")
        self.stdout.write("=" * 60)
        
        for dup in duplicates:
            leads = Context.objects.filter(
                Q(provider="netiv_ia") | Q(provider="netiv_ia"),
                phone=dup['phone']
            ).order_by('created_date')
            
            total_duplicates += 1
            total_duplicate_leads += dup['count']
            
            self.stdout.write(f"\n📞 Telefone: {dup['phone']} ({dup['count']} leads)")
            
            for i, lead in enumerate(leads):
                marker = "👑" if i == 0 else "  "
                responsible_name = lead.responsible.get_full_name() if lead.responsible else 'Nenhum'
                netiv_conv_id = lead.netiv_conversation_id or 'N/A'
                netiv_contact_id = lead.netiv_contact_id or 'N/A'
                
                self.stdout.write(
                    f"  {marker} ID {lead.id} | Criado: {lead.created_date.strftime('%d/%m/%Y %H:%M')} | "
                    f"Corretor: {responsible_name} | "
                    f"Netiv Conv: {netiv_conv_id} | "
                    f"Netiv Contact: {netiv_contact_id}"
                )
        
        self.stdout.write(f"\n📊 Resumo:")
        self.stdout.write(f"  - Telefones com duplicação: {total_duplicates}")
        self.stdout.write(f"  - Total de leads duplicados: {total_duplicate_leads}")
        self.stdout.write(f"  - Leads únicos (mantidos): {total_duplicates}")
        self.stdout.write(f"  - Leads para mesclar: {total_duplicate_leads - total_duplicates}")
        
        if options['export']:
            self.stdout.write(f"\n💾 Exportando dados para CSV...")
            # Aqui poderia adicionar lógica de exportação CSV
            self.stdout.write(f"   (Funcionalidade de exportação não implementada neste script)")
        
        self.stdout.write(f"\n🔧 Para mesclar duplicados, execute:")
        self.stdout.write(f"   python manage.py merge_netiv_duplicates --phone <TELEFONE>")
        self.stdout.write(f"   python manage.py merge_netiv_duplicates --all (CUIDADO: executar apenas após backup!)")
