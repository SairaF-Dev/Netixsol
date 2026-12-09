"""Money the way Pakistani shop owners write and say it.

Pakistan groups digits in lakh and crore, not in thousands and millions:
    1,317,490 (international)  ->  13,17,490 (lakh style)
The last 3 digits form one group; every group to the left of it has 2 digits.

Big headline numbers are also spoken in lakh / crore:
    3,139,745  ->  "31.4 lakh"        (1 lakh = 100,000)
    25,000,000 ->  "2.5 crore"        (1 crore = 100 lakh = 10,000,000)

The same functions are used by the web pages (as Jinja filters) and by Python messages,
so a number looks the same everywhere.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

LAKH = 100_000
CRORE = 10_000_000


def _whole(value) -> int:
    """Round to whole rupees (half up, like a shopkeeper)."""
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def group(value) -> str:
    """13,17,490 style digits. Rounds to whole rupees; keeps the minus sign."""
    n = _whole(value)
    sign, digits = ("-" if n < 0 else ""), str(abs(n))
    if len(digits) <= 3:
        return sign + digits
    head, last3 = digits[:-3], digits[-3:]
    pairs = []
    while len(head) > 2:  # split the rest into pairs, from the right
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return sign + ",".join([head, *pairs, last3])


def rs(value) -> str:
    """'Rs 13,17,490'."""
    return f"Rs {group(value)}"


def short(value) -> str:
    """Headline form: 'Rs 31.4 lakh', 'Rs 2.5 crore'; below 1 lakh the full amount ('Rs 62,170')."""
    n = _whole(value)
    size = abs(n)
    if size >= CRORE:
        amount, unit = n / CRORE, "crore"
    elif size >= LAKH:
        amount, unit = n / LAKH, "lakh"
    else:
        return rs(n)
    text = f"{amount:.1f}".removesuffix(".0")  # 31.0 lakh -> 31 lakh
    return f"Rs {text} {unit}"


def register(env) -> None:
    """Make the functions available in templates: {{ x|rs }}, {{ x|group }}, {{ x|rs_short }}."""
    env.filters["group"] = group
    env.filters["rs"] = rs
    env.filters["rs_short"] = short
