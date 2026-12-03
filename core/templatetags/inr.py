from django import template

register = template.Library()


@register.filter
def inr(value, decimals=2):
    """Format a number in the Indian system: 1234567.5 → 12,34,567.50"""
    try:
        value = float(value or 0)
    except (TypeError, ValueError):
        return value
    sign = "-" if value < 0 else ""
    whole, _, frac = f"{abs(value):.{int(decimals)}f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{whole}.{frac}" if frac else f"{sign}{whole}"


@register.filter
def initials(name):
    parts = str(name or "?").split()
    return "".join(p[0] for p in parts[:2]).upper()
