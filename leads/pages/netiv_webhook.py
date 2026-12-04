# leads/pages/netiv_webhook.py
"""
Webhooks que o Netiv chama para sincronizar dados com o Django CRM.
Protegidos pelo mesmo SSO_SHARED_SECRET (via header X-Webhook-Secret).
"""
import os
import json
import logging
from datetime import datetime

from django.http import JsonResponse
from django.core.exceptions import ValidationError
from django.db import transaction
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from chats.models import Context, LeadSchedule
from chats.visit_booking import BookingConflict, save_schedule
from chats.visit_booking import save_schedule
from pages.netiv_identity import InvalidNetivRecord, optional_contact_id, parse_netiv_id

logger = logging.getLogger(__name__)


def _validate_webhook_secret(request):
    """
    Verifica se o header X-Webhook-Secret bate com o SSO_SHARED_SECRET.
    OU se o Authorization: Bearer <JWT> é válido (fallback para migração).
    Retorna True se ok, False se inválido.
    """
    from pages.models import NetivConfig
    expected = NetivConfig.get_sso_secret()
    
    # Opção 1: header legado X-Webhook-Secret
    received = request.META.get("HTTP_X_WEBHOOK_SECRET", "")
    if expected and received == expected:
        return True
    
    # Opção 2: Authorization: Bearer <JWT> (migrando para JWT)
    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
        try:
            from api.jwt_auth import _verify_jwt
            payload = _verify_jwt(token, expected)
            if payload and payload.get("iss") == "netiv":
                return True
        except Exception:
            # JWT inválido ou erro na verificação
            pass
    
    return False


def _find_lead_by_phone(phone):
    """
    Busca um lead (Context) pelo telefone.
    Limpa caracteres especiais para comparação, assim como o model Context.save() faz.
    
    Retorna o lead mais recente com aquele telefone, ou None.
    """
    if not phone:
        return None
    from chats.duplicate_lead import normalize_phone
    clean = normalize_phone(phone)
    # Buscar o lead mais recente com esse telefone
    return Context.objects.filter(phone=clean).order_by("-created_date").first()


# ──────────────────────────────────────────────────────────
# WEBHOOK 1: Sincronização de agendamentos (Netiv → Django)
# ──────────────────────────────────────────────────────────

@csrf_exempt  # Webhooks externos não enviam CSRF token
@require_http_methods(["POST"])
def netiv_appointment_webhook(request):
    """
    Recebe um agendamento do Netiv e cria/atualiza um LeadSchedule no Django.
    
    Body esperado:
    {
        "customer_phone": "11999999999",
        "customer_name": "João Silva",
        "start_at": "2025-04-10T14:00:00Z",
        "status": "CONFIRMADO",  // ou "CANCELADO"
        "source": "ANA",
        "notes": "Visita ao empreendimento X"
    }
    """
    # ── Validar secret ──
    if not _validate_webhook_secret(request):
        return JsonResponse({"error": "Unauthorized"}, status=401)

    # ── Ler o body ──
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"error": "JSON inválido"}, status=400)

    phone = data.get("customer_phone", "")
    start_at = data.get("start_at")
    status = data.get("status", "CONFIRMADO")

    # ── Buscar o lead pelo telefone ──
    lead = _find_lead_by_phone(phone)
    if not lead:
        # O lead não existe no Django CRM — isso é ok, apenas logamos
        logger.warning("[Netiv Webhook] Lead não encontrado para phone=%s", phone)
        return JsonResponse({"ok": True, "detail": "Lead não encontrado"})

    # ── Converter a data ──
    publish_at = None
    if start_at:
        try:
            publish_at = datetime.fromisoformat(start_at.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            logger.warning("[Netiv Webhook] Data inválida: %s", start_at)

    # ── Criar ou atualizar o agendamento ──
    # Sem operation_id/revisão, o webhook legado atualiza a agenda, mas não
    # transfere o crédito até o consumidor NETIV enviar esses metadados.
    try:
        schedule, event, revision, replayed = save_schedule(
            lead_id=lead.pk,
            source='netiv_webhook',
            operation_id=data.get('operation_id'),
            expected_revision=data.get('expected_revision'),
            values={
                'schedule_type': 'netiv_ia',
                'publish_at': publish_at,
                'outcome': 'cancelled' if status == 'CANCELADO' else 'pending',
            },
            booking_action=status != 'CANCELADO',
        )
    except BookingConflict as exc:
        logger.warning("[Netiv Webhook] Conflito ao agendar lead=%s: %s", lead.pk, exc)
        return JsonResponse({"error": str(exc)}, status=409)
    except ValidationError as exc:
        logger.warning("[Netiv Webhook] Agendamento inválido lead=%s: %s", lead.pk, exc)
        return JsonResponse({"error": str(exc)}, status=400)
    created = event.kind == 'booked' and not replayed

    action = "criado" if created else "atualizado"
    logger.info("[Netiv Webhook] Agendamento %s para lead=%s (%s)", action, lead.pk, lead.name)

    return JsonResponse({"ok": True, "schedule_id": schedule.pk, "action": action})


# ──────────────────────────────────────────────────────────
# WEBHOOK 2: Sincronização de leads/contatos (Netiv → Django)
# ──────────────────────────────────────────────────────────

@csrf_exempt
@require_http_methods(["POST"])
def netiv_lead_webhook(request):
    """
    Recebe um contato do Netiv quando handoff é ativado e cria/atualiza um lead (Context) no Django CRM.
    
    Body esperado:
    {
        "phone": "11999999999",
        "name": "João Silva",
        "enterprise_id": 123,
        "broker_id": 456,              # ID do corretor no Netiv
        "classification": "Handoff",   # Sempre handoff quando vem do Netiv
        "temperature": "quente",
        "netiv_conversation_id": 789
    }
    """
    # ── Validar secret ──
    if not _validate_webhook_secret(request):
        return JsonResponse({"error": "Unauthorized"}, status=401)

    return _receive_netiv_lead(request)


@transaction.atomic
def _receive_netiv_lead(request):
    # ── Ler o body ──
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({"error": "JSON inválido"}, status=400)

    if not isinstance(data, dict):
        return JsonResponse({"error": "JSON deve ser um objeto"}, status=400)
    phone = data.get("phone", "")
    name = data.get("name", "")
    broker_id = data.get("broker_id")       # ID no Netiv
    enterprise_id = data.get("enterprise_id")
    netiv_conversation_id = data.get("netiv_conversation_id")
    try:
        netiv_conversation_id = parse_netiv_id(netiv_conversation_id)
        enterprise_id = parse_netiv_id(enterprise_id)
    except InvalidNetivRecord:
        return JsonResponse({"error": "Identificador NETIV invalido"}, status=400)
    contact_id, contact_warning = optional_contact_id(data.get("contact_id"))
    if contact_warning:
        logger.warning(
            "[Netiv Lead] conversation_id=%s code=%s",
            netiv_conversation_id, contact_warning,
        )

    if not phone or not isinstance(phone, str):
        return JsonResponse({"error": "Telefone é obrigatório"}, status=400)

    # ── Limpar telefone ──
    from chats.duplicate_lead import normalize_phone
    clean_phone = normalize_phone(phone)

    from chats.lead_entry_filters import should_reject_netiv_entry
    from clients.models import NetivEnterprise
    from pages.netiv_utils import find_best_company_match, get_netiv_central

    central = get_netiv_central()
    if not central:
        return JsonResponse({
            "error": "NetivConfig.netiv_central não configurado. Selecione a Central receptora na Configuração Netiv do Django Admin."
        }, status=500)

    if should_reject_netiv_entry(central.pk, name):
        logger.info(
            "[Netiv Lead] Entrada ignorada: invalid_name central_id=%s conversation_id=%s",
            central.pk,
            netiv_conversation_id,
        )
        return JsonResponse({
            "ok": True,
            "action": "skipped_invalid_name",
            "reason": "netiv_name_required",
            "detail": "Entrada NETIV ignorada: nome vazio ou apenas numérico.",
        }, status=200)

    if enterprise_id:
        mapping_central = NetivEnterprise.objects.filter(
            netiv_id=enterprise_id,
        ).values_list('central_id', flat=True).first()
        if mapping_central is not None and mapping_central != central.pk:
            return JsonResponse({"ok": True, "action": "skipped_other_central"}, status=200)

    # ── Buscar lead existente ──
    existing = None
    if netiv_conversation_id:
        existing = Context.objects.filter(
            netiv_conversation_id=netiv_conversation_id,
        ).first()
        if existing and existing.central_id != central.pk:
            logger.info(
                "[Netiv Lead] Conversa ignorada: central_mismatch central_id=%s "
                "conversation_id=%s",
                central.pk,
                netiv_conversation_id,
            )
            return JsonResponse({
                "ok": True,
                "action": "skipped_other_central",
            }, status=200)

    if existing:
        # ── Comparar enterprise_id recebido vs salvo ──
        # existing.enterprise é TEXT no banco (str do enterprise_id do NETIV).
        # netiv vem como int → normalizar pra str pra comparar.
        incoming_ent_str = str(enterprise_id) if enterprise_id is not None else None
        current_ent_str = (existing.enterprise or "").strip() or None

        # Caso 1: empreendimento igual → só atualiza nome se faltava.
        if incoming_ent_str == current_ent_str:
            changed = False
            if name and not existing.name:
                existing.name = name
                changed = True
            if changed:
                existing.save()
            return JsonResponse({
                "ok": True,
                "action": "duplicate_skipped",
                "lead_id": existing.pk,
                "detail": "Lead já existe com o mesmo empreendimento"
            })

        # Caso 2: empreendimento mudou → recalcula company e atualiza.
        new_company = None
        if enterprise_id:
            mapping = NetivEnterprise.objects.filter(
                netiv_id=enterprise_id, central=central,
            ).select_related('company').first()
            if mapping and mapping.company:
                new_company = mapping.company
            elif mapping and mapping.company_id is None:
                # Tenta fuzzy match e persiste o resultado
                match, score = find_best_company_match(mapping.name, central)
                if match:
                    mapping.company = match
                    mapping.auto_mapped = True
                    mapping.save(update_fields=['company', 'auto_mapped'])
                    new_company = match
                    logger.info(
                        "[Netiv Webhook UPDATE] Auto-mapeado '%s' → Company '%s' (score=%.2f)",
                        mapping.name, match.name, score
                    )
        if not new_company and central.default_netiv_company:
            new_company = central.default_netiv_company

        if new_company and new_company.central_id != central.pk:
            return JsonResponse({"error": "Equipe pertence a outra Central"}, status=422)
        if not new_company:
            # Sem mapeamento → 422. O NETIV vai retentar a cada 10s
            # até o gestor criar o mapeamento (ou o lead ser descartado).
            logger.warning(
                "[Netiv Webhook] UPDATE rejeitado — sem mapeamento. "
                "lead_id=%s, novo enterprise_id=%s",
                existing.pk, enterprise_id
            )
            return JsonResponse({
                "ok": False,
                "error": "Sem mapeamento de equipe para o novo empreendimento",
                "enterprise_id": enterprise_id,
            }, status=422)

        # ── Aplicar UPDATE ──
        old_company_id = existing.company_id
        old_enterprise = existing.enterprise
        existing.company = new_company
        existing.enterprise = incoming_ent_str
        if name and not existing.name:
            existing.name = name
        existing.save()

        logger.info(
            "[Netiv Webhook] Lead atualizado por mudança de empreendimento. "
            "lead_id=%s, enterprise: %s → %s, company: %s → %s",
            existing.pk, old_enterprise, incoming_ent_str,
            old_company_id, new_company.pk
        )

        return JsonResponse({
            "ok": True,
            "action": "updated",
            "lead_id": existing.pk,
            "detail": "Empreendimento alterado; company recalculada"
        })
    
    # ── Buscar central ──
    # ── Resolver Company (mesma lógica do batch — 2 níveis) ──
    company = None

    # 1ª) Enterprise mapeado em NetivEnterprise
    if enterprise_id:
        mapping = NetivEnterprise.objects.filter(
            netiv_id=enterprise_id, central=central,
        ).select_related('company').first()
        if mapping and mapping.company:
            company = mapping.company
        elif mapping and mapping.company_id is None:
            # Tenta fuzzy match e persiste o resultado
            match, score = find_best_company_match(mapping.name, central)
            if match:
                mapping.company = match
                mapping.auto_mapped = True
                mapping.save(update_fields=['company', 'auto_mapped'])
                company = match
                logger.info(
                    "[Netiv Webhook] Auto-mapeado '%s' → Company '%s' (score=%.2f)",
                    mapping.name, match.name, score
                )

    # 2ª) Equipe padrão da Central
    if not company and central.default_netiv_company:
        company = central.default_netiv_company

    if company and company.central_id != central.pk:
        return JsonResponse({"error": "Equipe pertence a outra Central"}, status=422)
    # ✗ Sem mapeamento → rejeita o lead
    if not company:
        logger.warning(
            "[Netiv Webhook] Lead rejeitado — sem mapeamento. enterprise_id=%s, conversation_id=%s",
            enterprise_id, netiv_conversation_id
        )
        return JsonResponse({
            "ok": False,
            "error": "Sem mapeamento de equipe para este empreendimento",
            "enterprise_id": enterprise_id,
        }, status=422)

    # ── Criar lead no BOLSÃO (responsible=None) ──
    # ── Checagem de duplicidade por company (outros canais) ──
    from chats.duplicate_lead import find_active_duplicate_lead, register_duplicate_entry_log
    other_channel_dup = find_active_duplicate_lead(
        company, clean_phone, data.get("email"),
    )
    if other_channel_dup:
        register_duplicate_entry_log(other_channel_dup, "Netiv IA")
        return JsonResponse({
            "ok": True,
            "action": "duplicate_skipped",
            "lead_id": other_channel_dup.pk,
            "detail": "Lead já existe (outro canal) com o mesmo telefone, na mesma equipe"
        })

    lead = Context.objects.create(
        central=central,
        company=company,
        provider="netiv_ia",
        strategic_origin="netiv",
        status="1",
        responsible=None,         # ★ BOLSÃO DO GESTOR — gestor distribui manualmente
        source="Netiv IA",
        name=name,
        phone=clean_phone,
        email=data.get("email"),
        enterprise=str(enterprise_id) if enterprise_id else None,
        campaign=f"Meta-ads-{netiv_conversation_id}" if netiv_conversation_id else "Meta",
        netiv_conversation_id=netiv_conversation_id,
        netiv_contact_id=contact_id,
        do_not_redistribute=True,
    )

    return JsonResponse({
        "ok": True,
        "lead_id": lead.pk,
        "action": "created",
        "detail": "Lead criado no bolsão do gestor"
    })
