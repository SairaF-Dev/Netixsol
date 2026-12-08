"""Rules that shape demand in the synthetic data. Day 2's models must rediscover these
patterns from the sales alone, so they are written down here (and in docs/synthetic_data.md).

Three kinds of rule:
  day_multiplier       how busy the whole shop is on a day (Eid rush, sales, weekends, growth)
  category_multiplier  which KIND of product is in season (lawn in summer, shawls in winter,
                       dates in Ramadan, sewaiyan before Eid ...)
  discount             price cut during sale events (unit price in the sale < list price)
"""

from datetime import date

from app.pk_calendar import days_until, is_during

BOUTIQUE_SUMMER_SALE = (date(2026, 7, 1), date(2026, 7, 14))


def _ramp(days_left: int, window: int, peak: float) -> float:
    """1.0 at the start of the window, rising in a straight line to `peak` on the last day."""
    if 1 <= days_left <= window:
        return 1 + (peak - 1) * (window + 1 - days_left) / window
    return 1.0


def day_multiplier(shop_type: str, day: date) -> float:
    m = 1.0
    to_fitr, to_adha = days_until("eid_ul_fitr", day), days_until("eid_ul_adha", day)
    if shop_type == "boutique":
        m *= _ramp(to_fitr, 14, 4.0)  # the pre-Eid clothes rush, biggest on chand raat
        m *= _ramp(to_adha, 7, 1.8)
        if is_during("eid_ul_fitr", day) or is_during("eid_ul_adha", day):
            m *= 0.25  # shop mostly closed on Eid days
        if BOUTIQUE_SUMMER_SALE[0] <= day <= BOUTIQUE_SUMMER_SALE[1]:
            m *= 1.8
        if is_during("sale_11_11", day):
            m *= 1.4
        if is_during("white_friday", day):
            m *= 1.8
        if day.month == 11:
            m *= 1.2  # wedding season
    elif shop_type == "mobile":
        m *= _ramp(to_fitr, 14, 1.8)  # Eidi money and gifts
        m *= _ramp(to_adha, 7, 1.25)
        if is_during("eid_ul_fitr", day) or is_during("eid_ul_adha", day):
            m *= 0.45
        if is_during("independence_day", day):
            m *= 1.3
        if is_during("sale_11_11", day):
            m *= 2.2
        if is_during("white_friday", day):
            m *= 2.5
    else:  # bakery_grocery
        if is_during("ramadan", day):
            m *= 1.15  # iftar shopping
        m *= _ramp(to_fitr, 3, 1.4)
        if day == date(2026, 3, 21):
            m *= 1.6  # Eid morning: cakes, sewaiyan, milk
        if is_during("eid_ul_adha", day):
            m *= 0.7
    return m


def category_multiplier(shop_type: str, category: str, day: date) -> float:
    month = day.month
    if shop_type == "boutique":
        if category == "lawn":
            return {2: 0.8, 3: 1.6, 4: 1.7, 5: 1.6, 6: 1.4, 7: 1.0, 8: 0.6, 9: 0.4, 10: 0.2}.get(
                month, 0.15
            ) * (2.5 if BOUTIQUE_SUMMER_SALE[0] <= day <= BOUTIQUE_SUMMER_SALE[1] else 1.0)
        if category == "winter":
            return {2: 0.6, 10: 1.0, 11: 2.0, 12: 2.0}.get(month, 0.02)
        if category == "formal":
            pre_eid = 1 <= days_until("eid_ul_fitr", day) <= 14 or 1 <= days_until("eid_ul_adha", day) <= 7
            return (2.5 if pre_eid else 1.0) * (1.6 if month == 11 else 1.0)
        if category == "kids":
            return 2.2 if 1 <= days_until("eid_ul_fitr", day) <= 14 else 1.0
        return 1.0
    if shop_type == "mobile":
        if category == "phone" and 1 <= days_until("eid_ul_fitr", day) <= 14:
            return 1.8
        return 1.0
    # bakery_grocery
    if category == "ramadan":
        return 5.0 if is_during("ramadan", day) else 0.3
    if category == "eid_sweet":
        to_fitr = days_until("eid_ul_fitr", day)
        if 1 <= to_fitr <= 7 or day == date(2026, 3, 21):
            return 6.0
        return 0.5
    if category == "cold_drinks":
        return {5: 1.5, 6: 2.0, 7: 2.0, 8: 1.8, 9: 1.3}.get(month, 0.6)
    if category in ("staples", "bakery_snack") and month == 11:
        return 1.2  # winter tea-time
    return 1.0


def discount(shop_type: str, category: str, day: date) -> float:
    """Share of the list price taken off (0.2 = 20% off)."""
    if shop_type == "boutique":
        if BOUTIQUE_SUMMER_SALE[0] <= day <= BOUTIQUE_SUMMER_SALE[1] and category == "lawn":
            return 0.30
        if is_during("white_friday", day):
            return 0.20
        if is_during("sale_11_11", day):
            return 0.15
    if shop_type == "mobile":
        accessory = category != "phone"
        if is_during("white_friday", day):
            return 0.15 if accessory else 0.05
        if is_during("sale_11_11", day):
            return 0.10 if accessory else 0.05
        if is_during("independence_day", day) and accessory:
            return 0.10
    return 0.0


def trend(day: date, start: date, end: date) -> float:
    """Slow business growth: +15% from the first to the last day."""
    return 1 + 0.15 * (day - start).days / max(1, (end - start).days)
