from django.core.management.base import BaseCommand
from django.test import Client
from django.contrib.auth import get_user_model
from chats.models import Context
from clients.models import User
import json
import time

User = get_user_model()


class Command(BaseCommand):
    help = 'Testa integração NETIV → PROXIA'

    def add_arguments(self, parser):
        parser.add_argument(
            '--create-test-user',
            action='store_true',
            help='Criar usuário de teste com netiv_broker_id',
        )
        parser.add_argument(
            '--test-webhook',
            action='store_true',
            help='Testar webhook com dados simulados',
        )
        parser.add_argument(
            '--cleanup',
            action='store_true',
            help='Limpar dados de teste',
        )

    def handle(self, *args, **options):
        if options['create_test_user']:
            self._create_test_user()
        
        if options['test_webhook']:
            self._test_webhook()
        
        if options['cleanup']:
            self._cleanup_test_data()
        
        if not any(options.values()):
            self.stdout.write("Use --create-test-user, --test-webhook, ou --cleanup")
            self._show_usage()

    def _create_test_user(self):
        """Cria usuário de teste com netiv_broker_id para testes"""
        try:
            user = User.objects.create_user(
                username='test_corretor',
                email='test@exemplo.com',
                password='test123',
                first_name='Corretor',
                last_name='Teste'
            )
            user.netiv_broker_id = 999  # ID fictício para testes
            user.is_active = True
            user.save()
            
            self.stdout.write("✅ Usuário de teste criado:")
            self.stdout.write(f"   Username: test_corretor")
            self.stdout.write(f"   Netiv Broker ID: 999")
            self.stdout.write(f"   Use este broker_id nos testes do webhook")
            
        except Exception as e:
            self.stdout.write(f"❌ Erro ao criar usuário: {e}")

    def _test_webhook(self):
        """Testa o webhook com dados simulados"""
        client = Client()
        
        # Teste 1: Lead novo
        self.stdout.write("\n🧪 Teste 1: Criar lead novo")
        payload1 = {
            "phone": "11999999999",
            "name": "João Teste",
            "enterprise_id": 123,
            "broker_id": 999,  # ID do nosso usuário de teste
            "classification": "Handoff",
            "temperature": "quente",
            "netiv_conversation_id": 12345,
            "contact_id": 67890
        }
        
        response1 = client.post(
            '/api/webhook/netiv-lead/',
            data=json.dumps(payload1),
            content_type='application/json',
            HTTP_X_WEBHOOK_SECRET='test_secret'  # Precisa configurar no ambiente
        )
        
        self.stdout.write(f"   Status: {response1.status_code}")
        if response1.status_code == 200:
            data = response1.json()
            self.stdout.write(f"   Lead ID: {data.get('lead_id')}")
            self.stdout.write(f"   Responsible ID: {data.get('responsible_id')}")
            self.stdout.write(f"   Action: {data.get('action')}")
        else:
            self.stdout.write(f"   Error: {response1.content.decode()}")
        
        # Teste 2: Duplicado (mesmo netiv_conversation_id)
        self.stdout.write("\n🧪 Teste 2: Tentar duplicado (mesmo conversation_id)")
        response2 = client.post(
            '/api/webhook/netiv-lead/',
            data=json.dumps(payload1),  # Mesmo payload
            content_type='application/json',
            HTTP_X_WEBHOOK_SECRET='test_secret'
        )
        
        self.stdout.write(f"   Status: {response2.status_code}")
        if response2.status_code == 200:
            data = response2.json()
            self.stdout.write(f"   Action: {data.get('action')}")
            self.stdout.write(f"   Expected: duplicate_skipped")
        
        # Teste 3: Duplicado por telefone
        self.stdout.write("\n🧪 Teste 3: Tentar duplicado por telefone")
        payload3 = {
            "phone": "11999999999",  # Mesmo telefone
            "name": "João Teste 2",
            "enterprise_id": 456,
            "broker_id": 999,
            "classification": "Handoff",
            "temperature": "morno",
            "netiv_conversation_id": 54321,  # ID diferente
            "contact_id": 67890
        }
        
        response3 = client.post(
            '/api/webhook/netiv-lead/',
            data=json.dumps(payload3),
            content_type='application/json',
            HTTP_X_WEBHOOK_SECRET='test_secret'
        )
        
        self.stdout.write(f"   Status: {response3.status_code}")
        if response3.status_code == 200:
            data = response3.json()
            self.stdout.write(f"   Action: {data.get('action')}")
            self.stdout.write(f"   Expected: duplicate_skipped")
        
        # Teste 4: Verificar proteção contra redistribuição
        self.stdout.write("\n🧪 Teste 4: Verificar proteção contra redistribuição")
        try:
            lead = Context.objects.filter(phone="11999999999").first()
            if lead:
                self.stdout.write(f"   Lead encontrado: ID {lead.id}")
                self.stdout.write(f"   do_not_redistribute: {lead.do_not_redistribute}")
                self.stdout.write(f"   netiv_conversation_id: {lead.netiv_conversation_id}")
                self.stdout.write(f"   responsible: {lead.responsible}")
                
                # Tentar redistribuir manualmente
                from distributions.helper import distribution_orchestrator
                original_responsible = lead.responsible
                
                distribution_orchestrator(lead)
                
                lead.refresh_from_db()
                if lead.responsible == original_responsible:
                    self.stdout.write("   ✅ Proteção funcionou: responsible não mudou")
                else:
                    self.stdout.write("   ❌ Proteção falhou: responsible foi alterado!")
            else:
                self.stdout.write("   ❌ Lead não encontrado para teste")
        except Exception as e:
            self.stdout.write(f"   ❌ Erro no teste: {e}")

    def _cleanup_test_data(self):
        """Limpa dados de teste"""
        try:
            # Deletar leads de teste
            test_leads = Context.objects.filter(phone="11999999999")
            count = test_leads.count()
            test_leads.delete()
            self.stdout.write(f"✅ {count} leads de teste deletados")
            
            # Deletar usuário de teste
            try:
                user = User.objects.get(username='test_corretor')
                user.delete()
                self.stdout.write("✅ Usuário de teste deletado")
            except User.DoesNotExist:
                self.stdout.write("ℹ️  Usuário de teste não encontrado")
                
        except Exception as e:
            self.stdout.write(f"❌ Erro na limpeza: {e}")

    def _show_usage(self):
        """Mostra instruções de uso"""
        self.stdout.write("\n📖 Como usar:")
        self.stdout.write("1. python manage.py test_netiv_integration --create-test-user")
        self.stdout.write("2. Configure SSO_SHARED_SECRET no ambiente")
        self.stdout.write("3. python manage.py test_netiv_integration --test-webhook")
        self.stdout.write("4. python manage.py test_netiv_integration --cleanup")
        self.stdout.write("\n📝 Nota: Configure a variável de ambiente SSO_SHARED_SECRET antes dos testes")
