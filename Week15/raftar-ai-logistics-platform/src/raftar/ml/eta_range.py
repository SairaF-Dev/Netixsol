"""Customer-facing ETA range text, shared by the Day 2 models, the agent and the live service."""

from __future__ import annotations

import math


def format_customer_eta_range(p50_mins: float, p90_mins: float, is_rain: bool = False) -> str:
    """
    Convert calibrated P50 and P90 ETA predictions into a trustworthy customer promise
    (e.g. '25–35 min'). Ensures at least a 5-min readable bracket rounded cleanly.
    """
    low = max(5, int(round(p50_mins - 1.0)))
    high = max(low + 5, int(math.ceil(p90_mins / 2.0) * 2))
    # Round to clean 5-min style brackets when >= 20 min for consumer UX clarity
    if low >= 18:
        low_r = int(math.floor(low / 5.0) * 5)
        high_r = max(low_r + 5, int(math.ceil(p90_mins / 5.0) * 5))
        base = f"{low_r}–{high_r} min"
    else:
        base = f"{low}–{high} min"
    return f"{base} (Rain)" if is_rain else base
