import re


META = 'meta'
LANDING_PAGE = 'landing_page'
MANUAL = 'manual'
NETIV = 'netiv'
OTHER = 'outros'

ACQUISITION_CHANNEL_CHOICES = [
    (META, 'Meta Ads'),
    (LANDING_PAGE, 'Landing Page'),
    (MANUAL, 'Cadastro Manual'),
    (NETIV, 'NETIV (ANA)'),
    (OTHER, 'Outros canais'),
]
ACQUISITION_CHANNELS = {value for value, _ in ACQUISITION_CHANNEL_CHOICES}

NETIV_PROVIDERS = ('netiv_ia', 'netiv_sync')
MANUAL_ONLY_PROVIDERS = (
    'off', 'carteira-corretor', 'instagram', 'ia-luna', 'roleta-banca',
)
GENERATED_SOURCE_REGEX = (
    r'^([0-9a-fA-F]{32}|'
    r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
    r'[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$'
)
_GENERATED_SOURCE = re.compile(GENERATED_SOURCE_REGEX)


def classify_acquisition_channel(lead):
    origin = lead.strategic_origin
    provider = lead.provider or ''

    if origin == 'manual':
        return MANUAL
    if origin == 'netiv' or provider in NETIV_PROVIDERS:
        return NETIV
    if origin == 'imported':
        return META if provider == 'fb_mkt' else MANUAL
    if origin == 'meta':
        return META
    if provider == 'fb_mkt':
        return MANUAL if _GENERATED_SOURCE.match(lead.source or '') else META
    if provider == 'site':
        return LANDING_PAGE
    if provider in MANUAL_ONLY_PROVIDERS:
        return MANUAL
    return OTHER
