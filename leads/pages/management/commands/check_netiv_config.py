from django.core.management.base import BaseCommand
from pages.models import NetivConfig
import os


class Command(BaseCommand):
    help = 'Verifica a configuração do Netiv e relata status'

    def handle(self, *args, **options):
        self.stdout.write('=== Verificação da Configuração Netiv ===')
        
        # 1. Verificar se o model funciona
        try:
            config = NetivConfig.get()
            self.stdout.write('✅ Model NetivConfig: OK')
        except Exception as e:
            self.stdout.write(f'❌ Model NetivConfig: ERRO - {str(e)}')
            return
        
        # 2. Verificar configuração no banco
        self.stdout.write(f'📋 Config ID: {config.id}')
        
        # 3. Verificar URLs (Admin vs Env Var)
        api_url_admin = config.netiv_api_url
        api_url_env = os.environ.get('NETIV_API_URL', '')
        api_url_final = api_url_admin or api_url_env
        
        self.stdout.write(f'🔗 API URL (Admin): "{api_url_admin}"')
        self.stdout.write(f'🔗 API URL (Env): "{api_url_env}"')
        self.stdout.write(f'🔗 API URL (Final): "{api_url_final}"')
        
        frontend_url_admin = config.netiv_frontend_url
        frontend_url_env = os.environ.get('NETIV_FRONTEND_URL', '')
        frontend_url_final = frontend_url_admin or frontend_url_env
        
        self.stdout.write(f'🌐 Frontend URL (Admin): "{frontend_url_admin}"')
        self.stdout.write(f'🌐 Frontend URL (Env): "{frontend_url_env}"')
        self.stdout.write(f'🌐 Frontend URL (Final): "{frontend_url_final}"')
        
        fallback_url_admin = config.netiv_fallback_url
        fallback_url_env = os.environ.get('NETIV_FALLBACK_URL', '')
        fallback_url_final = fallback_url_admin or fallback_url_env or frontend_url_final
        
        self.stdout.write(f'⚡ Fallback URL (Admin): "{fallback_url_admin}"')
        self.stdout.write(f'⚡ Fallback URL (Env): "{fallback_url_env}"')
        self.stdout.write(f'⚡ Fallback URL (Final): "{fallback_url_final}"')
        
        # 4. Verificar timeout
        timeout_admin = config.sso_timeout_seconds
        timeout_final = timeout_admin or 7
        
        self.stdout.write(f'⏱️  Timeout (Admin): {timeout_admin}s')
        self.stdout.write(f'⏱️  Timeout (Final): {timeout_final}s')
        
        # 5. Verificar se há URLs válidas
        if not api_url_final:
            self.stdout.write('⚠️  API URL não configurada - SSO não funcionará')
        
        if not frontend_url_final and not fallback_url_final:
            self.stdout.write('⚠️  Nenhuma URL de frontend configurada - Iframe não funcionará')
        
        # 6. Status final
        if api_url_final and (frontend_url_final or fallback_url_final):
            self.stdout.write('✅ Configuração básica completa - Sistema deve funcionar')
        else:
            self.stdout.write('⚠️  Configuração incompleta - Verifique as URLs')
        
        self.stdout.write('=== Fim da verificação ===')
