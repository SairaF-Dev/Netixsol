"""Personalised offers: one suggested message per customer, from their group and their purchases.

Each group gets the kind of offer that the evaluation (docs/segments_reco_eval.md) supports:
  at_risk     "we miss you" + 10% off the product they bought most (their own history is the
              best predictor of what they want).
  new         welcome + the product most often bought together with what they bought.
  vip         thank you + what is trending now that they have not bought; no discount needed.
  regular     10% off a product that goes with their favourite (bought together).
  occasional  5% off what is trending now that they have not bought yet.

The messages are suggestions for the owner. Sending them on WhatsApp comes later in the week,
and only to customers who agreed to receive messages.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.recommend import Recommender

DISCOUNT = {"at_risk": 10, "new": 0, "vip": 0, "regular": 10, "occasional": 5}


@dataclass
class Offer:
    customer_id: object
    segment: str
    product: int | None  # product index in the recommender
    discount_pct: int
    reason: str
    message: str


def _favourite(rec: Recommender, row: int) -> int | None:
    owned = rec.owned[row]
    return int(owned.argmax()) if owned.max() > 0 else None


def _partner(rec: Recommender, row: int) -> int | None:
    """Best bought-together partner of anything they bought, that they do not own yet."""
    owned = rec.owned[row]
    scores = rec._together_scores(owned).astype(float)
    scores[owned > 0] = -np.inf
    best = int(scores.argmax())
    return best if np.isfinite(scores[best]) and scores[best] > 0 else None


def _trending_new(rec: Recommender, row: int) -> int | None:
    pop = rec.popular.astype(float).copy()
    pop[rec.owned[row] > 0] = -np.inf
    best = int(pop.argmax())
    return best if np.isfinite(pop[best]) and pop[best] > 0 else None


def make_offer(
    rec: Recommender, customer_id, name: str, segment: str, product_names: list[str], shop: str
) -> Offer:
    first = name.split()[0] if name else "there"
    row = rec.customer_ids.index(customer_id) if customer_id in rec.customer_ids else None
    product, reason = None, ""
    if row is not None:
        if segment == "at_risk":
            product, reason = _favourite(rec, row), "their most-bought product"
        elif segment in ("new", "regular"):
            product, reason = _partner(rec, row), "often bought together with what they buy"
        if product is None:  # vip, occasional, or no partner found
            product, reason = _trending_new(rec, row), "trending in the shop now, not bought by them yet"
    discount = DISCOUNT[segment] if product is not None else 0
    item = product_names[product] if product is not None else "our new arrivals"
    off = f" with {discount}% off" if discount else ""
    hello = f"Assalam o Alaikum {first}"
    message = {
        "at_risk": f"{hello}! We miss you at {shop}. Your favourite {item} is waiting{off}.",
        "new": f"{hello}, welcome to {shop}! Customers who bought what you did also like {item}.",
        "vip": f"{hello}, thank you for being one of our best customers! Something you may like: {item}.",
        "regular": f"{hello}! Goes well with your usual: {item}{off}, this week only.",
        "occasional": f"{hello}! Popular at {shop} right now: {item}{off}.",
    }[segment]
    return Offer(customer_id, segment, product, discount, reason, message)
