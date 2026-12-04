"""
Utilitários compartilhados para integração com o Netiv.
"""
import logging
import unicodedata
import re
from difflib import SequenceMatcher

logger = logging.getLogger(__name__)

# Configurações de fuzzy matching
FUZZY_THRESHOLD = 0.85
STOP_WORDS = {"de", "do", "da", "the", "residencial", "edificio", "condominio"}


def get_netiv_central():
    """
    Retorna a Central que deve receber os leads/empreendimentos do Netiv.

    Prioridade:
      1. NetivConfig.netiv_central (configurado pelo admin)
      2. Se só existe 1 Central no banco, usa ela (conveniente em DEV)
      3. None → quem chamou decide o que fazer (logar erro, abortar, etc.)

    Retorna:
        Central | None
    """
    # Import aqui dentro pra evitar import circular na hora do Django subir.
    from pages.models import NetivConfig
    from clients.models import Central

    try:
        config = NetivConfig.get()
    except Exception as e:
        logger.error("[Netiv] Não foi possível carregar NetivConfig: %s", e)
        config = None

    if config and config.netiv_central_id:
        return config.netiv_central

    # Fallback só pra DEV: se existe 1 Central só, assume que é essa.
    if Central.objects.count() == 1:
        central = Central.objects.first()
        logger.warning(
            "[Netiv] NetivConfig.netiv_central não configurado. "
            "Usando única Central do banco: %s (id=%s). "
            "Em produção, configure explicitamente na Configuração Netiv do Django Admin.",
            central.name, central.pk
        )
        return central

    logger.error(
        "[Netiv] NetivConfig.netiv_central NÃO CONFIGURADO e existe mais de 1 Central no banco. "
        "Selecione a Central receptora na Configuração Netiv do Django Admin."
    )
    return None


def normalize_name(s: str) -> str:
    """
    Normaliza um nome para comparação fuzzy:
    - Converte para lowercase
    - Remove acentos
    - Remove pontuação
    - Remove stopwords curtas
    """
    if not s:
        return ""
    # Remove acentos e converte para ASCII
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    # Remove pontuação, mantém apenas letras, números e espaços
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    # Tokeniza e remove stopwords e tokens muito curtos
    tokens = [t for t in s.split() if t and t not in STOP_WORDS and len(t) > 1]
    return " ".join(tokens)


def name_similarity(a: str, b: str) -> float:
    """
    Calcula similaridade entre dois nomes usando SequenceMatcher.
    Aplica bônus se um nome contém todos os tokens do outro.
    """
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0

    # Bônus: se um nome contém todos os tokens do outro, sobe a nota
    ta, tb = set(na.split()), set(nb.split())
    if ta and tb and (ta.issubset(tb) or tb.issubset(ta)):
        return max(0.9, SequenceMatcher(None, na, nb).ratio())

    return SequenceMatcher(None, na, nb).ratio()


def find_best_company_match(name, central, threshold=FUZZY_THRESHOLD):
    """
    Busca a Company mais similar ao nome fornecido dentro de uma central.

    Retorna:
        (Company, score) se score >= threshold
        (None, score) caso contrário
    """
    from clients.models import Company

    best, best_score = None, 0.0
    for c in Company.objects.filter(central=central, active=True):
        score = name_similarity(name, c.name)
        if score > best_score:
            best, best_score = c, score

    return (best, best_score) if best_score >= threshold else (None, best_score)


def ensure_company_for_empreendimento(empreendimento):
    """
    Cria ou reutiliza uma Company com o mesmo nome do empreendimento.

    Se já existir uma Company com o mesmo nome (case-insensitive) na mesma
    central, reutiliza. Caso contrário, cria uma nova.

    Retorna:
        Company (existente ou recém-criada)
    """
    from clients.models import Company

    existing = Company.objects.filter(
        central=empreendimento.central,
        name__iexact=empreendimento.name.strip(),
    ).first()

    if existing:
        logger.info(
            "[ensure_company] Reutilizando Company existente '%s' (id=%s) para Empreendimento '%s'",
            existing.name, existing.pk, empreendimento.name
        )
        return existing

    new_company = Company.objects.create(
        central=empreendimento.central,
        name=empreendimento.name.strip(),
        active=True,
        max_user=200,
    )
    logger.info(
        "[ensure_company] Criada nova Company '%s' (id=%s) para Empreendimento '%s'",
        new_company.name, new_company.pk, empreendimento.name
    )
    return new_company
