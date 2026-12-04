# leads/chats/duplicate_lead.py
"""
Checagem de duplicidade de lead por contato, escopada por Company.

Regra: dentro da mesma Company, não pode haver mais de um lead ATIVO
(que ainda não chegou ao fim do funil) com o mesmo telefone ou e-mail,
criado dentro da janela de DUPLICATE_LEAD_PHONE_WINDOW_DAYS dias.

A checagem só se aplica quando a Company do lead já é conhecida no
momento da criação (ver docs/modules/chats.md para os canais que não
resolvem company antes de criar o Context).

Quando um duplicado é detectado, o chamador não deve criar um novo
Context — deve registrar a tentativa no histórico do lead existente
usando `register_duplicate_entry_log`.
"""
from datetime import timedelta, datetime

from django.conf import settings
from django.db.models import Q
from django.db.models.functions import Lower, Trim
from django.utils import timezone


def normalize_phone(phone):
    """
    Normaliza um telefone da mesma forma que Context.save() já faz,
    para poder comparar valores recebidos "crus" com o que está salvo.
    """
    if not phone:
        return None
    clean = "".join(character for character in str(phone) if character.isdigit())
    # Store NANP numbers consistently as 10 digits, whether entered with or
    # without the US/Canada country code. Preserve other international codes.
    if len(clean) == 11 and clean.startswith("1"):
        clean = clean[1:]
    return clean or None


def normalize_email(email):
    return str(email or "").strip().lower() or None


def find_active_duplicate_lead(company, phone=None, email=None, *, is_meta_ads=False):
    """
    Retorna o Context mais recente com telefone ou e-mail correspondente,
    na mesma company, ainda ativo no funil e dentro da janela configurada.
    """
    from chats.models import Context  # import local evita import circular

    if is_meta_ads or not company:
        return None

    from clients.models import Central

    if not Central.objects.filter(
        pk=company.central_id,
        duplicate_lead_filter_enabled=True,
    ).exists():
        return None

    clean_phone = normalize_phone(phone)
    clean_email = normalize_email(email)
    if not clean_phone and not clean_email:
        return None

    criteria = Q()
    if clean_phone:
        criteria |= Q(phone=clean_phone)
    if clean_email:
        criteria |= Q(dedupe_email=clean_email)

    window_days = getattr(settings, "DUPLICATE_LEAD_PHONE_WINDOW_DAYS", 90)
    cutoff = timezone.now() - timedelta(days=window_days)

    return (
        Context.objects
        .filter(
            central_id=company.central_id,
            company_id=company.pk,
            end_condition__isnull=True,
            created_date__gte=cutoff,
        )
        .annotate(dedupe_email=Lower(Trim("email")))
        .filter(criteria)
        .order_by("-created_date", "-pk")
        .first()
    )


def register_duplicate_entry_log(existing_lead, provider_label):
    """
    Registra no histórico (ContextHistory) do lead existente que um
    novo contato com o mesmo telefone tentou entrar por outro canal.
    """
    from chats.models import ContextHistory  # import local evita import circular

    now_str = timezone.localtime(timezone.now()).strftime("%m/%d/%Y %I:%M %p")
    return ContextHistory.objects.create(
        lead=existing_lead,
        field="Sinal de Interesse",
        change=f"Lead tentou entrar novamente via canal: {provider_label}, em {now_str}",
        responsible="Sistema",
    )
