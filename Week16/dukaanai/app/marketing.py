"""Marketing writer: WhatsApp broadcasts per customer group, Instagram captions, festival campaigns
and product descriptions from product photos.

The same rule as the sales agent: the AI writes the words, the code decides the facts.
  1. Code collects the facts: which products (real names, prices, stock, sizes, what the photo
     shows), which customers (a segment from app/segments.py, only how many), which discount
     (never above the owner's bargaining limit), which festival and its date.
  2. The AI writes the text from those facts only.
  3. check() reads the text: every number must be in the facts (prices, dates, stock), every
     percentage must be the allowed discount, every featured product must be one we gave.
     A failed check gets one retry with the problems listed; after that the draft is marked
     "not safe to use" and the page shows why.
Nothing is sent automatically: the owner copies the text. (WhatsApp only allows broadcasts to
customers who opted in, with templates approved by Meta.)
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import llm
from app.agent import PERCENT, numbers_in
from app.config import get_settings
from app.formatting import group
from app.insights import customer_insights
from app.offers import DISCOUNT
from app.pk_calendar import EVENTS
from app.sales_tools import shop_settings
from app.segments import LABELS

PKT = "Asia/Karachi"
KINDS = {
    "broadcast": "WhatsApp broadcast",
    "caption": "Instagram caption",
    "campaign": "Festival campaign",
    "description": "Description from photo",
}
LANGUAGES = {
    "roman_urdu": "Roman Urdu (Urdu in English letters, the way Pakistani shops write)",
    "english": "English",
}


@dataclass(frozen=True)
class Occasion:
    key: str
    name: str
    start: date
    end: date
    categories: dict[str, tuple[str, ...]]  # shop_type -> categories that sell for it
    history: str | None = None  # an EVENTS key: use what sold before that event last time
    note: str = ""


# Next occasions after the demo data (it ends 30 Nov 2026). Islamic dates are expected dates (±1 day).
OCCASIONS = [
    Occasion(
        "wedding_season",
        "Shaadi season",
        date(2026, 12, 1),
        date(2027, 1, 31),
        {
            "boutique": ("formal", "dupatta"),
            "mobile": ("phone", "audio"),
            "bakery_grocery": ("cake", "eid_sweet"),
        },
    ),
    Occasion(
        "quaid_day",
        "Quaid-e-Azam Day (25 December)",
        date(2026, 12, 25),
        date(2026, 12, 25),
        {"boutique": ("kurta",), "mobile": ("accessory", "audio"), "bakery_grocery": ("cake",)},
    ),
    Occasion(
        "winter",
        "Winter sale",
        date(2027, 1, 10),
        date(2027, 1, 31),
        {
            "boutique": ("winter",),
            "mobile": ("powerbank", "charger"),
            "bakery_grocery": ("bakery_snack", "spreads"),
        },
    ),
    Occasion(
        "ramadan",
        "Ramadan",
        date(2027, 2, 8),
        date(2027, 3, 9),
        {"boutique": ("lawn",), "mobile": ("phone",), "bakery_grocery": ("ramadan", "staples")},
        history="ramadan",
        note="expected dates, moon sighting decides",
    ),
    Occasion(
        "eid_ul_fitr",
        "Eid ul-Fitr",
        date(2027, 3, 10),
        date(2027, 3, 12),
        {"boutique": ("formal", "lawn"), "mobile": ("phone",), "bakery_grocery": ("eid_sweet", "cake")},
        history="eid_ul_fitr",
        note="expected dates, moon sighting decides",
    ),
]
OCCASION = {o.key: o for o in OCCASIONS}


# ------------------------------------------------------------------ facts (decided by code)
def _product_rows(session: Session, where: str = "", params: dict | None = None) -> list[dict]:
    rows = session.execute(
        text(
            "SELECT id, name, category, sale_price, stock_qty, attributes, image_path FROM products "
            f"WHERE is_active {where}"
        ),
        params or {},
    ).mappings()
    return [dict(r) for r in rows]


def _fact(p: dict) -> dict:
    a = p.get("attributes") or {}
    out = {
        "product_id": str(p["id"]),
        "name": p["name"],
        "price": f"Rs {group(p['sale_price'])}",
        "in_stock": p["stock_qty"] > 0,
        "category": p["category"],
    }
    for key in ("colour", "fabric", "sizes", "look"):
        if a.get(key):
            out[key] = a[key]
    if 0 < p["stock_qty"] <= 5:
        out["only_left"] = p["stock_qty"]  # "sirf 3 bache hain" is allowed only from this
    return out


def _top_sold(
    session: Session, start: date, end: date, *, customers=None, categories=(), limit=3
) -> list[dict]:
    """Best sellers (units) between two days, in stock, optionally for some customers / categories."""
    where = [f"(s.sold_at AT TIME ZONE '{PKT}')::date BETWEEN :a AND :b", "p.is_active", "p.stock_qty > 0"]
    params: dict = {"a": start, "b": end, "n": limit}
    if customers is not None:
        where.append("s.customer_id = ANY(CAST(:c AS uuid[]))")
        params["c"] = [str(c) for c in customers]
    if categories:
        where.append("p.category = ANY(:cats)")
        params["cats"] = list(categories)
    ids = session.execute(
        text(
            "SELECT p.id FROM sale_items si "
            "JOIN sales s ON s.business_id = si.business_id AND s.id = si.sale_id "
            "JOIN products p ON p.business_id = si.business_id AND p.id = si.product_id "
            f"WHERE {' AND '.join(where)} GROUP BY p.id ORDER BY SUM(si.qty) DESC, p.id LIMIT :n"
        ),
        params,
    ).scalars()
    ids = [str(i) for i in ids]
    if not ids:
        return []
    rows = {
        str(r["id"]): r for r in _product_rows(session, "AND id = ANY(CAST(:ids AS uuid[]))", {"ids": ids})
    }
    return [_fact(rows[i]) for i in ids if i in rows]


def _last_sale_day(session: Session) -> date:
    last = session.execute(text(f"SELECT max((sold_at AT TIME ZONE '{PKT}')::date) FROM sales")).scalar()
    return last or date.today()


def _shop(session: Session) -> dict:
    return dict(session.execute(text("SELECT name, city, shop_type FROM businesses")).mappings().one())


def broadcast_facts(session: Session, business_id, segment: str) -> dict:
    if segment not in LABELS:
        raise ValueError(f"unknown segment {segment}")
    ins = customer_insights(session, business_id)
    if ins is None:
        raise ValueError("No sales yet: customer groups start after the first sales")
    people = ins.groups[ins.groups["segment"] == segment]
    allowed = min(DISCOUNT[segment], int(shop_settings(session)["max_discount_pct"]))
    products = _top_sold(
        session, ins.as_of - timedelta(days=90), ins.as_of, customers=list(people["customer_id"])
    )
    if not products:  # the group bought nothing lately: what the whole shop sells now
        products = _top_sold(session, ins.as_of - timedelta(days=30), ins.as_of)
    return {
        "audience": {"segment": segment, "label": LABELS[segment], "customers": int(len(people))},
        "products": products,
        "discount_pct": allowed,
        "write": f"One WhatsApp message for the '{LABELS[segment]}' customer group. Start with "
        "'Assalam o Alaikum {name}!' (keep {name} exactly: it is filled in per customer). "
        + {
            "vip": "Thank them for being among our best customers; no discount talk unless one is given.",
            "regular": "Friendly, for people who come often.",
            "occasional": "Remind them what is popular now.",
            "at_risk": "We miss you, come back; mention the discount if one is given.",
            "new": "Welcome them and suggest what to try next.",
        }[segment],
    }


def caption_facts(session: Session, product_id: str) -> dict:
    rows = _product_rows(session, "AND id = CAST(:p AS uuid)", {"p": str(product_id)})
    if not rows:
        raise ValueError("product not found")
    return {
        "products": [_fact(rows[0])],
        "discount_pct": 0,
        "write": "One Instagram caption for this product: 2-4 short lines, a call to action "
        "('DM karein' / 'WhatsApp karein'), and 5-8 hashtags in the hashtags list (no # inside the text).",
    }


def campaign_facts(session: Session, business_id, occasion_key: str) -> dict:
    o = OCCASION.get(occasion_key)
    if o is None:
        raise ValueError(f"unknown occasion {occasion_key}")
    shop = _shop(session)
    today = _last_sale_day(session)
    cats = o.categories.get(shop["shop_type"], ())
    # Most specific first: what sold before the same event last time in the occasion's categories,
    # then any category; then recent best sellers in those categories; then any recent best sellers.
    tries = []
    if o.history:
        past = EVENTS[o.history]
        window = (past.start - timedelta(days=21), past.end)
        label = f"the 3 weeks before {past.name} {past.start.year}"
        tries += [
            (*window, cats, f"best sellers in {label}, {', '.join(cats)}"),
            (*window, (), f"best sellers in {label}"),
        ]
    recent = (today - timedelta(days=30), today)
    tries += [
        (*recent, cats, f"best sellers of the last 30 days, {', '.join(cats)}"),
        (*recent, (), "recent best sellers"),
    ]
    products, basis = [], ""
    for start, end, categories, why in tries:
        if categories or not products:
            products = _top_sold(session, start, end, categories=categories, limit=4)
            basis = why
        if products:
            break
    allowed = min(10, int(shop_settings(session)["max_discount_pct"]))
    return {
        "occasion": {
            "name": o.name,
            "starts": o.start.isoformat(),
            "ends": o.end.isoformat(),
            "note": o.note,
            "products_chosen_by": basis,
        },
        "products": products,
        "discount_pct": allowed,
        "write": "A small campaign with exactly 3 pieces: 'Teaser' (a WhatsApp status a week before), "
        "'Launch' (a WhatsApp broadcast on the first day, starting 'Assalam o Alaikum {name}!'), "
        "'Last chance' (an Instagram post near the end). Feature the products below.",
    }


def description_facts(session: Session, product_id: str) -> tuple[dict, str]:
    rows = _product_rows(session, "AND id = CAST(:p AS uuid)", {"p": str(product_id)})
    if not rows:
        raise ValueError("product not found")
    if not rows[0]["image_path"]:
        raise ValueError("this product has no photo")
    return (
        {
            "products": [_fact(rows[0])],
            "discount_pct": 0,
            "write": "A product description for the online catalogue / WhatsApp catalogue: 2 short "
            "pieces, 'Short' (one line) and 'Full' (3-4 lines). Describe what the PHOTO shows (colour, "
            "print, cut, packaging) plus the facts below. Do not invent fabric, sizes or care details "
            "that are not in the facts or clearly visible.",
        },
        rows[0]["image_path"],
    )


# ------------------------------------------------------------------ the AI part
class Piece(BaseModel):
    label: str = Field(
        description="e.g. 'Message', 'Caption', 'Teaser', 'Launch', 'Last chance', 'Short', 'Full'"
    )
    text: str


class Draft(BaseModel):
    title: str = Field(description="a short name for this draft, for the owner")
    pieces: list[Piece]
    hashtags: list[str] = Field(default_factory=list, description="only for Instagram; words without #")
    product_ids: list[str] = Field(default_factory=list, description="product_id of every product mentioned")


RULES = """You write marketing text for {shop}, a small shop in {city}, Pakistan.
Language: {language}. Warm, simple, short; a few emojis are fine.
Task: {write}

Facts you may use (JSON). These are the ONLY facts:
{facts}

Rules
- Mention only products from the facts, by their exact names, and list their product_id in product_ids.
- Prices: copy them exactly as given ("Rs 4,200"). Do not add, round, total or compare prices.
- Discount: {discount}
- No other numbers: no invented stock ("sirf 2 bache"), delivery times, dates or sale lengths unless
  they are in the facts. No "free delivery", "guaranteed", "best in Pakistan" or other promises.
- Never name or describe a customer; {{name}} is the only placeholder allowed.
- Answer only in the JSON shape asked for."""


@dataclass
class MarketingResult:
    kind: str
    title: str = ""
    pieces: list[dict] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    attempts: int = 0
    seconds: float = 0.0

    @property
    def safe(self) -> bool:
        return bool(self.pieces) and not self.problems


RS = re.compile(r"Rs\.?\s*(\d{1,3}(?:,\d{2,3})+|\d+)", re.IGNORECASE)


def _price_mixups(words: str, products: list[dict]) -> list[str]:
    """A price right after a product's name must be THAT product's price ("Kurta Rs 4,800" when the
    kurta costs Rs 1,800 and 4,800 is another product's price would pass a numbers-only check)."""
    problems = []
    low = words.lower()
    names = [p["name"].lower() for p in products]
    for p in products:
        name, price = p["name"].lower(), numbers_in(p["price"])
        start = low.find(name)
        while start != -1:
            after = start + len(name)
            reach = after + 60  # the price must START within 60 characters (the whole number is read)
            others = [low.find(n, after) for n in names if n != name and low.find(n, after) != -1]
            if others:
                reach = min(reach, min(others))
            m = RS.search(words, after)
            if m and m.start() < reach and float(m.group(1).replace(",", "")) not in price:
                problems.append(f"{p['name']} costs {p['price']}, not Rs {m.group(1)}")
            start = low.find(name, after)
    return problems


def check(draft: Draft, facts: dict) -> list[str]:
    """Problems in a draft; empty list = every fact in it came from `facts`."""
    problems = []
    allowed_ids = {p["product_id"] for p in facts.get("products", [])}
    for pid in draft.product_ids:
        if pid not in allowed_ids:
            problems.append(f"product_id {pid} is not one of the given products")
    words = " ".join([p.text for p in draft.pieces] + draft.hashtags)
    if not words.strip():
        problems.append("the draft is empty")
    readable = words.replace("{name}", "")
    known = numbers_in(facts) | {0.0, 1.0}
    pct_ok = {float(facts.get("discount_pct") or 0)} - {0.0}
    percents = {float(m) for m in PERCENT.findall(readable)}
    for n in sorted(percents - pct_ok):
        problems.append(f"{n:g}% is not the allowed discount")
    for n in sorted(numbers_in(readable) - known - percents):
        problems.append(f"the number {n:g} is not in the facts")
    prices = (
        set().union(*(numbers_in(p["price"]) for p in facts.get("products", [])))
        if facts.get("products")
        else set()
    )
    for amount in RS.findall(readable):  # "Rs 32" would pass the numbers check if 32 is the group size
        if float(amount.replace(",", "")) not in prices:
            problems.append(f"Rs {amount} is not the price of a featured product")
    problems += _price_mixups(readable, facts.get("products", []))
    return problems


def _write(
    facts: dict, rules: str, image_parts: list, *, session, business_id
) -> tuple[Draft, list[str], int]:
    """Ask for a draft; one retry if check() finds problems. Returns (draft, problems left, attempts)."""
    parts = [*image_parts, rules]
    for attempt in (1, 2):
        draft, _ = llm.ask_json(
            Draft,
            parts,
            feature="marketing",
            model=get_settings().llm_vision_model if image_parts else get_settings().llm_fast_model,
            session=session,
            business_id=business_id,
        )
        problems = check(draft, facts)
        if not problems:
            return draft, [], attempt
        parts = [*parts, f"Your draft broke the rules: {'; '.join(problems)}. Write it again."]
    return draft, problems, 2


def generate(
    session: Session,
    business_id,
    kind: str,
    *,
    segment: str | None = None,
    product_id: str | None = None,
    occasion: str | None = None,
    language: str = "roman_urdu",
    fetch_image=None,
) -> MarketingResult:
    """Make one draft. `fetch_image(url) -> (bytes, mime)` is replaceable in tests."""
    started = time.perf_counter()
    result = MarketingResult(kind=kind)
    image_parts: list = []
    if kind == "broadcast":
        facts = broadcast_facts(session, business_id, segment or "")
    elif kind == "caption":
        facts = caption_facts(session, product_id or "")
    elif kind == "campaign":
        facts = campaign_facts(session, business_id, occasion or "")
    elif kind == "description":
        facts, url = description_facts(session, product_id or "")
        image, mime = (fetch_image or _fetch_image)(url)
        image_parts = [llm.image_part(image, mime), "The product photo is above."]
    else:
        raise ValueError(f"unknown kind {kind}")
    result.facts = facts
    if not facts["products"]:
        result.problems = ["No products in stock to feature."]
        return result
    shop = _shop(session)
    pct = facts["discount_pct"]
    rules = RULES.format(
        shop=shop["name"],
        city=shop["city"],
        language=LANGUAGES.get(language, LANGUAGES["roman_urdu"]),
        write=facts["write"],
        facts={k: v for k, v in facts.items() if k != "write"},
        discount=f"you may offer {pct}% off (say it once); no other percentage."
        if pct
        else "none: do not mention any discount or percentage.",
    )
    draft, problems, attempts = _write(facts, rules, image_parts, session=session, business_id=business_id)
    result.attempts, result.problems = attempts, problems
    result.title = draft.title
    result.pieces = [p.model_dump() for p in draft.pieces]
    result.hashtags = [h.lstrip("#").replace(" ", "") for h in draft.hashtags]
    result.seconds = round(time.perf_counter() - started, 1)
    return result


def _fetch_image(url: str) -> tuple[bytes, str]:
    r = httpx.get(url, timeout=30, follow_redirects=True)
    r.raise_for_status()
    return r.content, r.headers.get("content-type", "image/jpeg").split(";")[0]


def choices(session: Session) -> dict:
    """What the page offers: segments, products (with photos first), upcoming occasions."""
    products = session.execute(
        text(
            "SELECT id, name, image_path IS NOT NULL AS has_photo FROM products WHERE is_active "
            "ORDER BY (image_path IS NULL), name"
        )
    ).mappings()
    today = _last_sale_day(session)
    return {
        "segments": LABELS,
        "products": [dict(p) | {"id": str(p["id"])} for p in products],
        "occasions": [o for o in OCCASIONS if o.end >= today],
        "kinds": KINDS,
        "languages": {"roman_urdu": "Roman Urdu", "english": "English"},
    }
