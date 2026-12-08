"""Pakistani calendar events that change what shops sell.

Islamic dates depend on moon sighting, so these 2026 dates are the expected ones (±1 day).
The synthetic data generator uses them to create Eid and sale spikes, and Day 2 forecasting
will use the same list as model features, so both always agree.
"""

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Event:
    key: str
    name: str
    start: date
    end: date  # inclusive

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end


EVENTS: dict[str, Event] = {
    e.key: e
    for e in [
        Event("ramadan", "Ramadan", date(2026, 2, 19), date(2026, 3, 20)),
        Event("eid_ul_fitr", "Eid ul-Fitr", date(2026, 3, 21), date(2026, 3, 23)),
        Event("eid_ul_adha", "Eid ul-Adha", date(2026, 5, 27), date(2026, 5, 29)),
        Event("independence_day", "Independence Day (14 August)", date(2026, 8, 10), date(2026, 8, 14)),
        Event("sale_11_11", "11.11 online sale", date(2026, 11, 11), date(2026, 11, 11)),
        Event("white_friday", "White Friday sale", date(2026, 11, 27), date(2026, 11, 29)),
    ]
}


def days_until(event_key: str, day: date) -> int:
    """Days from `day` until the event starts (1 = the day before; 0 or less = started/past)."""
    return (EVENTS[event_key].start - day).days


def is_during(event_key: str, day: date) -> bool:
    return EVENTS[event_key].covers(day)


def date_range(start: date, end: date):
    """Every day from start to end, inclusive."""
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)
