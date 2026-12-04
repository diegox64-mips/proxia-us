from django.core.management.base import BaseCommand, CommandError
from chats.models import Context, Message, LeadSchedule, ContextHistory
from django.db import transaction
from django.db.models import Q
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Mescla leads duplicados do NETIV mantendo o mais antigo'

    def add_arguments(self, parser):
        parser.add_argument(
            '--phone',
            type=str,
            help='Mesclar duplicados de um telefone específico',
        )
        parser.add_argument(
            '--all',
            action='store_true',
            help='Mesclar TODOS os duplicados (CUIDADO: fazer backup antes!)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simular mesclagem sem executar',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='Forçar mesclagem sem confirmação',
        )

    def handle(self, *args, **options):
        if not options['phone'] and not options['all']:
            raise CommandError('Especifique --phone <TELEFONE> ou --all')
        
        if options['all'] and not options['force']:
            self.stdout.write("⚠️  ATENÇÃO: Você está prestes a mesclar TODOS os leads duplicados do NETIV!")
            self.stdout.write("   Isso é irreversível. Faça backup antes!")
            self.stdout.write("   Use --force para confirmar ou --dry-run para simular.")
            return
        
        if options['all']:
            self._merge_all_duplicates(options['dry_run'])
        else:
            self._merge_phone_duplicates(options['phone'], options['dry_run'])

    def _merge_phone_duplicates(self, phone, dry_run=False):
        # Normalizar telefone
        from chats.duplicate_lead import normalize_phone
        phone = normalize_phone(phone)
        
        leads = Context.objects.filter(
            Q(provider="netiv_ia") | Q(provider="netiv_ia"),
            phone=phone
        ).order_by('created_date')
        
        if leads.count() <= 1:
            self.stdout.write(f"✅ Telefone {phone}: Nenhum duplicado encontrado")
            return
        
        self.stdout.write(f"\n📞 Telefone: {phone} ({leads.count()} leads)")
        
        # Lead principal (mais antigo)
        primary_lead = leads.first()
        duplicate_leads = leads.exclude(id=primary_lead.id)
        
        self.stdout.write(f"👑 Lead principal: ID {primary_lead.id} | Criado: {primary_lead.created_date}")
        self.stdout.write(f"🗑️  Leads para mesclar: {duplicate_leads.count()}")
        
        if dry_run:
            self.stdout.write("\n🔍 MODO SIMULAÇÃO (dry-run):")
            for duplicate in duplicate_leads:
                self.stdout.write(f"   - Mesclar ID {duplicate.id} → ID {primary_lead.id}")
            return
        
        # Confirmação
        if not dry_run:
            self.stdout.write(f"\n⚠️  Isso irá mesclar {duplicate_leads.count()} leads no lead principal ID {primary_lead.id}")
            self.stdout.write("   Deseja continuar? [y/N]")
            response = input().strip().lower()
            if response != 'y':
                self.stdout.write("❌ Operação cancelada")
                return
        
        # Executar mesclagem
        with transaction.atomic():
            self.stdout.write("🔄 Iniciando mesclagem...")
            
            for duplicate in duplicate_leads:
                self._merge_single_lead(duplicate, primary_lead)
            
            self.stdout.write(f"✅ Mesclagem concluída: {duplicate_leads.count()} leads mesclados")

    def _merge_all_duplicates(self, dry_run=False):
        # Encontrar todos os telefones com duplicados
        from django.db.models import Count
        
        duplicate_phones = Context.objects.filter(
            Q(provider="netiv_ia") | Q(provider="netiv_ia"),
            phone__isnull=False
        ).values('phone').annotate(
            count=Count('id')
        ).filter(count__gt=1)
        
        total_merged = 0
        total_phones = duplicate_phones.count()
        
        self.stdout.write(f"\n🔍 Encontrados {total_phones} telefones com duplicados")
        
        if dry_run:
            self.stdout.write("🔍 MODO SIMULAÇÃO (dry-run):")
            for phone_data in duplicate_phones:
                phone = phone_data['phone']
                leads = Context.objects.filter(
                    Q(provider="netiv_ia") | Q(provider="netiv_ia"),
                    phone=phone
                ).order_by('created_date')
                primary = leads.first()
                duplicates = leads.exclude(id=primary.id)
                self.stdout.write(f"   - {phone}: {duplicates.count()} leads para mesclar")
                total_merged += duplicates.count()
            self.stdout.write(f"\n📊 Total de leads que seriam mesclados: {total_merged}")
            return
        
        # Confirmação adicional
        self.stdout.write(f"\n⚠️  ATENÇÃO: Isso irá mesclar TODOS os {total_phones} telefones com duplicados!")
        self.stdout.write("   É IRREVERSÍVEL. Use --force para confirmar.")
        return  # Não executar sem --force explícito

    def _merge_single_lead(self, duplicate_lead, primary_lead):
        """Mescla dados de um lead duplicado no lead principal"""
        
        # 1. Mover mensagens
        messages = Message.objects.filter(context=duplicate_lead)
        messages.update(context=primary_lead)
        
        # 2. Mover agendamentos
        schedules = LeadSchedule.objects.filter(lead=duplicate_lead)
        schedules.update(lead=primary_lead)
        
        # 3. Mover histórico (se existir tabela ContextHistory)
        try:
            histories = ContextHistory.objects.filter(lead=duplicate_lead)
            histories.update(lead=primary_lead)
        except Exception:
            logger.exception("[merge_netiv_duplicates] Falha ao mover histórico do lead %s para %s", duplicate_lead.id, primary_lead.id)
        
        # 4. Preservar campos importantes se o lead principal não tiver
        if not primary_lead.responsible and duplicate_lead.responsible:
            primary_lead.responsible = duplicate_lead.responsible
            primary_lead.save()
        
        if not primary_lead.email and duplicate_lead.email:
            primary_lead.email = duplicate_lead.email
            primary_lead.save()
        
        # 5. Registrar histórico da mesclagem
        try:
            ContextHistory.objects.create(
                lead=primary_lead,
                field='Mesclagem',
                change=f'Lead duplicado ID {duplicate_lead.id} mesclado neste lead'
            )
        except Exception:
            logger.exception("[merge_netiv_duplicates] Falha ao registrar histórico da mesclagem no lead %s", primary_lead.id)
        
        # 6. Deletar lead duplicado
        duplicate_lead.delete()
        
        self.stdout.write(f"   ✅ Lead ID {duplicate_lead.id} mesclado e deletado")
