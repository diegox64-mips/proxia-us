import re

from clients.models import Central


def is_invalid_netiv_name(name):
    if not isinstance(name, str):
        return True
    value = name.strip()
    if not value:
        return True
    return re.fullmatch(r"[\d\s+()./\-]+", value) is not None


def should_reject_netiv_entry(central_id, name):
    if central_id is None or not is_invalid_netiv_name(name):
        return False
    return Central.objects.filter(
        pk=central_id,
        netiv_reject_invalid_name_enabled=True,
    ).exists()
