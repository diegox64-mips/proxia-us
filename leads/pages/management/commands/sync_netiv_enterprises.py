import logging
from django.core.management.base import BaseCommand
from clients.models import NetivEnterprise
from pages.netiv_api_client import get_netiv_api_client
from pages.netiv_utils import get_netiv_central

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Sincroniza empreendimentos do NETIV para a tabela NetivEnterprise'

    def handle(self, *args, **options):
        """
        1. Chama GET /api/service/enterprises no NETIV
        2. Para cada empreendimento: cria ou atualiza a linha
        3. O campo 'company' NÃO é sobrescrito (admin configura manualmente)
        """
        client = get_netiv_api_client()
        central = get_netiv_central()
        if not central:
            self.stderr.write("ERRO: NetivConfig.netiv_central não configurado. Selecione a Central receptora na Configuração Netiv do Django Admin.")
            return

        result = client.get_enterprises(active_only=False)
        if 'error' in result:
            self.stderr.write(f"ERRO: API NETIV retornou erro: {result['error']}")
            return

        enterprises = result.get('enterprises', [])
        created_count = 0
        updated_count = 0

        for emp in enterprises:
            # update_or_create busca por netiv_id:
            #   encontrou → atualiza campos em defaults
            #   não encontrou → cria com netiv_id + defaults
            # 'company' NÃO está em defaults → nunca sobrescrito
            obj, was_created = NetivEnterprise.objects.update_or_create(
                netiv_id=emp['id'],
                defaults={
                    'central': central,
                    'name': emp.get('name', f"Empreendimento {emp['id']}"),
                    'slug': emp.get('slug'),
                    'status': emp.get('status', 'ativo'),
                    'tipo': emp.get('tipo'),
                    'city': emp.get('city'),
                    'state_uf': emp.get('state_uf'),
                }
            )
            if was_created:
                created_count += 1
            else:
                updated_count += 1

            # Auto-mapeamento fuzzy se company ainda não foi definido manualmente
            if obj.company_id is None:
                from pages.netiv_utils import find_best_company_match
                match, score = find_best_company_match(obj.name, central)
                if match:
                    obj.company = match
                    obj.auto_mapped = True
                    obj.save(update_fields=['company', 'auto_mapped'])
                    logger.info(
                        "[sync] Auto-mapeado '%s' → Company '%s' (score=%.2f)",
                        obj.name, match.name, score
                    )

        msg = f"Sync concluído: {created_count} criados, {updated_count} atualizados (total: {len(enterprises)})"
        self.stdout.write(self.style.SUCCESS(msg))
        logger.info("[sync_netiv_enterprises] %s", msg)
