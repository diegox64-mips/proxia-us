import re
import unicodedata

from django import template

register = template.Library()


def _normalize(value):
    text = unicodedata.normalize('NFKD', str(value))
    text = ''.join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r'[^a-z0-9]+', ' ', text)
    return text.strip()

@register.filter(name='map_status_flow')
def map_status_flow(status):
    status_mapping = {
        "top": "Entrada",
        "mid": "Relacionamento",
        "other": "Oportunidade"
    }

    return status_mapping.get(status, "Oportunidade")

@register.filter(name='status_color_class')
def status_color_class(condition):
    if condition is None:
        return "sem-status"
    name = _normalize(condition)
    color_mapping = {
        # --- Entrada ---
        "1 ligacao": "ligacao-1",
        "1a ligacao sem sucesso": "ligacao-1",
        "1 ligacao sem sucesso": "ligacao-1",
        "2 ligacao": "ligacao-2",
        "2a ligacao sem sucesso": "ligacao-2",
        "2 ligacao sem sucesso": "ligacao-2",
        "3 ligacao": "ligacao-3",
        "3a ligacao sem sucesso": "ligacao-3",
        "3 ligacao sem sucesso": "ligacao-3",
        "4 ligacao": "ligacao-4",
        "4a ligacao sem sucesso": "ligacao-4",
        "4 ligacao sem sucesso": "ligacao-4",
        "5 ligacao": "ligacao-5",
        "5a ligacao sem sucesso": "ligacao-5",
        "5 ligacao sem sucesso": "ligacao-5",
        "nao atendeu": "nao-atendeu",
        "perfil curioso": "perfil-curioso",
        "perfil desqualificado": "perfil-desqualificado",
        "telefone e mail incorretos": "telefone-incorreto",
        "telefone email incorretos": "telefone-incorreto",
        # --- Relacionamento ---
        "retornar em outro horario": "retornar-horario",
        "aguardando resposta": "aguardando-resposta",
        "enviar projeto orcamento": "enviar-proposta",
        "agendado para negociar por telefone": "agendado-telefone",
        "agendado visita": "agendado-visita",
        "visita agendada": "agendado-visita",
        "visitou": "visitou",
        "reagendar": "reagendar",
        "colhendo documentacao": "colhendo-documentacao",
        "em analise de credito pasta completa": "analise-credito",
        "credito aprovado pasta completa": "credito-aprovado",
        "avaliando proposta": "avaliando-proposta",
        # --- Oportunidades ---
        "marcado para assinar": "marcado-assinar",
        "comprou": "comprou",
        "cancelou": "cancelou",
        "sem retorno": "sem-retorno",
        "desistencia": "desistencia",
        "perdeu interesse": "perdeu-interesse",
        "nao tem condicoes financeiras": "sem-condicoes",
        "comprou no concorrente": "concorrente",
        "credito reprovado": "credito-reprovado",
        # --- Legado (mantidos para compatibilidade) ---
        "primeiro contato": "primeiro-contato",
        "sem contato": "sem-contato",
        "negociando": "negociando",
        "proposta enviada": "proposta-enviada",
        "interessado": "interessado",
        "nao tem interesse": "nao-tem-interesse",
    }
    return color_mapping.get(name, "sem-status")