"""US-oriented formatting filters used by real-estate templates."""
from django import template

register = template.Library()


@register.filter(name="usd_currency")
def usd_currency(value):
    """Format a numeric amount as USD (for example, ``$1,234.56``)."""
    if value is None or value == "":
        return "$0.00"
    try:
        return f"${float(value):,.2f}"
    except (ValueError, TypeError):
        return str(value)


@register.filter(name="usd_cents")
def usd_cents(value):
    """Format an integer amount stored in cents as USD."""
    if value is None or value == "":
        return "$0.00"
    try:
        return usd_currency(float(value) / 100)
    except (ValueError, TypeError):
        return str(value)


@register.filter(name="us_percentage")
def us_percentage(value):
    """Format a percentage using the US decimal separator."""
    if value is None or value == "":
        return "-"
    try:
        return f"{float(value):.2f}%"
    except (ValueError, TypeError):
        return str(value)


@register.filter(name="us_date")
def us_date(value):
    """Format an ISO date as MM/DD/YYYY."""
    if not value:
        return "Not provided"
    if hasattr(value, "strftime"):
        return value.strftime("%m/%d/%Y")
    text = str(value)
    parts = text.split("-")
    if len(parts) == 3 and all(parts):
        return f"{parts[1]}/{parts[2][:2]}/{parts[0]}"
    return text


@register.filter(name="us_phone")
def us_phone(value):
    """Format a 10 or 11 digit NANP number without stripping other country codes."""
    if not value:
        return "-"
    digits = "".join(character for character in str(value) if character.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return f"+{digits}" if str(value).strip().startswith("+") and digits else digits or "-"


@register.filter
def mul(value, arg):
    try:
        return float(value) * float(arg)
    except (ValueError, TypeError):
        return ""
