"""Shop rules, policy texts and product details for the WhatsApp sales agent (Day 3).

All made up, like the rest of the demo data. Run as part of `python -m seed`.

  * shop_settings: the owner's limits. Discount caps follow the margins: clothes have room
    (10%), phones very little (3%), a bakery none.
  * shop_policies: short texts the agent quotes for returns, timing, stitching, warranty, ...
    (delivery times and charges are NOT written here: the agent reads them from shop_settings,
    so there is only one place to change them).
  * products.attributes: colour, fabric and sizes worked out from the product name and category.
"""

from __future__ import annotations

import json
import re

from sqlalchemy import text
from sqlalchemy.engine import Engine

SETTINGS = {
    "boutique": dict(
        max_discount_pct=10,
        cod_allowed=True,
        delivery_fee=250,
        free_delivery_over=10000,
        delivery_days_city=2,
        delivery_days_other=4,
    ),
    "mobile": dict(
        max_discount_pct=3,
        cod_allowed=True,
        delivery_fee=300,
        free_delivery_over=20000,
        delivery_days_city=1,
        delivery_days_other=3,
    ),
    "bakery_grocery": dict(
        max_discount_pct=0,
        cod_allowed=True,
        delivery_fee=100,
        free_delivery_over=3000,
        delivery_days_city=1,
        delivery_days_other=3,
    ),
}

POLICIES = {
    "boutique": {
        "returns": "Exchange within 7 days with the receipt, if the item is unused and the tags are on. "
        "No cash refunds. Sale items and stitched-to-order items cannot be exchanged.",
        "stitching": "Unstitched suits (lawn, khaddar, karandi) can be stitched by our tailor for Rs 1,500 "
        "extra; stitching takes 7 days. Ready-to-wear kurtas and trousers come in S, M, L and XL.",
        "timing": "Shop open 11 am to 10 pm, Monday to Saturday; Sunday 2 pm to 10 pm. "
        "WhatsApp orders are answered any time.",
        "colours": "Colours can look slightly different on screen than in real life.",
    },
    "mobile": {
        "warranty": "Phones come with the official 1-year brand warranty; keep the box and the bill. "
        "Chargers, cables and earbuds have a 7-day check warranty from our shop.",
        "returns": "Sealed phones can be returned within 3 days if the box is unopened. "
        "Opened phones are not returned; warranty claims go to the brand service centre.",
        "pta": "All phones we sell are PTA approved.",
        "timing": "Shop open 12 pm to 11 pm every day except Friday 1 pm to 3 pm (prayer break).",
    },
    "bakery_grocery": {
        "freshness": "Bread and cakes are baked every morning. Cakes must be ordered one day before; "
        "birthday names are written free.",
        "returns": "Food items cannot be returned once delivered. If something is damaged or expired, "
        "send a photo the same day and we will replace it.",
        "timing": "Open 7 am to 11 pm every day. Same-day delivery for orders before 6 pm.",
    },
}

COLOURS = {
    "maroon", "black", "white", "grey", "gray", "navy", "blue", "green", "red", "pink", "peach",
    "mustard", "beige", "off-white", "lilac", "purple", "teal", "olive", "rust", "bottle green",
    "sky blue", "yellow", "brown", "cream", "silver", "gold", "golden",
}  # fmt: skip
FABRICS = [
    "lawn",
    "chiffon",
    "linen",
    "khaddar",
    "karandi",
    "silk",
    "velvet",
    "cotton",
    "cambric",
    "pashmina",
]
SIZED = {"kurta": ["S", "M", "L", "XL"], "trouser": ["S", "M", "L", "XL"], "formal": ["S", "M", "L"]}


def product_attributes(name: str, category: str, shop_type: str) -> dict:
    """Colour, fabric and sizes from the name, e.g. 'A-line Kurta – Maroon' -> maroon, sizes S-XL."""
    lower = name.lower()
    attrs: dict = {}
    tail = lower.split("–")[-1].strip() if "–" in lower else ""
    colour = next((c for c in sorted(COLOURS, key=len, reverse=True) if re.search(rf"\b{c}\b", tail)), None)
    if colour:
        attrs["colour"] = colour
    if shop_type == "boutique":
        fabric = next((f for f in FABRICS if f in lower), None)
        if fabric:
            attrs["fabric"] = fabric
        if category in SIZED:
            attrs["sizes"] = SIZED[category]
        elif "3-pc" in lower or "2-pc" in lower:
            attrs["description"] = "unstitched suit"
    return attrs


def setup_agent(app_engine: Engine, business_ids: dict[str, str]) -> None:
    """business_ids: shop_type -> business id of the demo shop. Runs as the app user (RLS)."""
    for shop_type, bid in business_ids.items():
        with app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": str(bid)})
            s = SETTINGS[shop_type]
            conn.execute(
                text(
                    "INSERT INTO shop_settings (business_id, max_discount_pct, cod_allowed, delivery_fee, "
                    "free_delivery_over, delivery_days_city, delivery_days_other) "
                    "VALUES (:b, :max_discount_pct, :cod_allowed, :delivery_fee, :free_delivery_over, "
                    ":delivery_days_city, :delivery_days_other)"
                ),
                {"b": str(bid), **s},
            )
            for topic, body in POLICIES[shop_type].items():
                conn.execute(
                    text("INSERT INTO shop_policies (business_id, topic, body) VALUES (:b, :t, :body)"),
                    {"b": str(bid), "t": topic, "body": body},
                )
            for p in conn.execute(text("SELECT id, name, category FROM products")).all():
                attrs = product_attributes(p.name, p.category, shop_type)
                if attrs:
                    conn.execute(
                        text("UPDATE products SET attributes = CAST(:a AS jsonb) WHERE id = :id"),
                        {"a": json.dumps(attrs), "id": p.id},
                    )
