"""Build the synthetic data for the three shops, in memory (no database here).

Same seed -> exactly the same data every time (ids included), so results are reproducible.

How one day of one shop is simulated:
  1. number of sales = Poisson(base x weekday x events x growth x a little noise)
  2. each sale: a known customer (picked by how active they are) or a walk-in
  3. the customer picks 1+ "anchor" products: popularity x season x their own taste
  4. partner products are added with their chance (phone -> cover, bread -> eggs ...)
  5. unit price = list price minus any sale discount that day
"""

import math
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from itertools import accumulate

from app.pk_calendar import date_range
from seed import demand
from seed.catalog import FIRST_NAMES, LAST_NAMES, SHOPS, ProductSpec, ShopSpec

PKT = timezone(timedelta(hours=5), "PKT")  # Pakistan time
START, END = (
    date(2026, 2, 1),
    date(2026, 11, 30),
)  # 10 months: includes Ramadan, both Eids, 11.11, White Friday
DEMO_PASSWORD = "demo-pass-123"  # synthetic demo logins only

# (segment, share of customers, how often they buy relative to others)
SEGMENTS = [
    ("vip", 0.08, 6.0),
    ("regular", 0.35, 2.0),
    ("occasional", 0.35, 0.6),
    ("lapsed", 0.12, 2.0),
    ("new", 0.10, 2.0),
]
OTHER_CITIES = ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Faisalabad", "Multan", "Peshawar"]
BILLS_PER_SHOP = 12
DEGRADATIONS = ["clean", "rotated", "blurry", "noisy", "dark", "blurry+rotated"]
_ABBREVIATIONS = {
    "Embroidered": "Emb.",
    "Printed": "Prt",
    "Tempered Glass": "T/Glass",
    "Cotton": "Ctn",
    "Wireless": "W/less",
    "Chocolate": "Choc.",
    "(1 dozen)": "12pc",
    "Cooking Oil": "C.Oil",
}


@dataclass
class ShopData:
    spec: ShopSpec
    business: dict
    users: list[dict]
    memberships: list[dict]
    products: list[dict] = field(default_factory=list)
    suppliers: list[dict] = field(default_factory=list)
    customers: list[dict] = field(default_factory=list)
    sales: list[dict] = field(default_factory=list)
    sale_items: list[dict] = field(default_factory=list)
    bills: list[dict] = field(default_factory=list)
    bill_items: list[dict] = field(default_factory=list)
    bill_truth: list[dict] = field(default_factory=list)  # what is printed on each bill image
    profiles: list[dict] = field(
        default_factory=list
    )  # true customer segment etc. (tests only, never loaded)


def _new_id(rng: random.Random) -> uuid.UUID:
    return uuid.UUID(int=rng.getrandbits(128), version=4)


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam > 30:  # normal approximation is accurate (and fast) for big averages
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def _life(p: ProductSpec, day: date) -> float:
    if p.launch and day < p.launch:
        return 0.0
    if p.dead_from and day >= p.dead_from:
        return 0.01
    return 1.0


def _make_customers(
    rng, spec: ShopSpec, business_id, start: date, end: date
) -> tuple[list[dict], list[dict]]:
    """Returns (database rows, simulation profiles)."""
    span = (end - start).days
    counts = [round(spec.n_customers * share) for _, share, _ in SEGMENTS]
    counts[2] += spec.n_customers - sum(counts)  # rounding leftovers -> occasional
    categories = sorted({p.category for p in spec.products})
    rows, profiles, used_phones = [], [], set()
    for (segment, _, rate), count in zip(SEGMENTS, counts, strict=True):
        for _ in range(count):
            if segment == "new":
                first = end - timedelta(days=rng.randint(5, 45))
                last = end
            else:
                first = start + timedelta(days=rng.randint(0, int(span * 0.3)))
                last = (
                    start + timedelta(days=rng.randint(int(span * 0.35), int(span * 0.6)))
                    if segment == "lapsed"
                    else end
                )
            phone = None
            while phone is None or phone in used_phones:
                phone = f"+92 399 {rng.randint(1000000, 9999999)}"  # synthetic numbers (see docs)
            used_phones.add(phone)
            raw = {c: rng.gammavariate(0.7, 1.0) for c in categories}  # each customer's taste
            mean = sum(raw.values()) / len(raw)
            favourites = set(
                rng.choices([p.sku for p in spec.products], [p.weight for p in spec.products], k=3)
            )
            cid = _new_id(rng)
            rows.append(
                {
                    "id": cid,
                    "business_id": business_id,
                    "name": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
                    "phone": phone,
                    "city": spec.city if rng.random() < 0.85 else rng.choice(OTHER_CITIES),
                    "created_at": datetime.combine(first, time(10), PKT),
                }
            )
            profiles.append(
                {
                    "id": cid,
                    "segment": segment,
                    "rate": rate,
                    "first": first,
                    "last": last,
                    "taste": {c: v / mean for c, v in raw.items()},
                    "favourites": favourites,
                }
            )
    return rows, profiles


def _qty(rng, shop_type: str, category: str) -> int:
    if shop_type == "bakery_grocery":
        return 1 + (rng.random() < 0.3) + (rng.random() < 0.1)
    if category in ("phone", "formal", "winter"):
        return 1
    return 2 if rng.random() < 0.08 else 1


def _simulate_sales(rng, spec, data: ShopData, profiles, start: date, end: date) -> None:
    by_sku = {p.sku: p for p in spec.products}
    product_ids = {row["sku"]: row["id"] for row in data.products}
    channels, channel_w = zip(*spec.channels, strict=True)
    bid = data.business["id"]
    for day in date_range(start, end):
        lam = (
            spec.base_daily_sales
            * spec.weekday_factor[day.weekday()]
            * demand.day_multiplier(spec.shop_type, day)
            * demand.trend(day, start, end)
            * rng.gammavariate(25, 1 / 25)
        )
        n_sales = _poisson(rng, lam)
        if n_sales == 0:
            continue
        cat_mult = {
            c: demand.category_multiplier(spec.shop_type, c, day) for c in {p.category for p in spec.products}
        }
        base_w = [p.weight * cat_mult[p.category] * _life(p, day) for p in spec.products]
        base_cum = list(accumulate(base_w))
        active = [c for c in profiles if c["first"] <= day <= c["last"]]
        active_cum = list(accumulate(c["rate"] for c in active))
        per_customer_cum: dict = {}

        for _ in range(n_sales):
            customer = None
            if active and rng.random() >= spec.walk_in_share:
                customer = rng.choices(active, cum_weights=active_cum)[0]
            if customer is None:
                cum = base_cum
            else:
                if customer["id"] not in per_customer_cum:
                    w = [
                        bw * customer["taste"][p.category] * (5 if p.sku in customer["favourites"] else 1)
                        for bw, p in zip(base_w, spec.products, strict=True)
                    ]
                    per_customer_cum[customer["id"]] = list(accumulate(w))
                cum = per_customer_cum[customer["id"]]

            if spec.shop_type == "bakery_grocery":
                n_anchor = 1
                while n_anchor < 4 and rng.random() < 0.45:
                    n_anchor += 1
            else:
                n_anchor = 1 + (spec.shop_type == "boutique" and rng.random() < 0.2)
            basket: dict[str, int] = {}
            for anchor in rng.choices(spec.products, cum_weights=cum, k=n_anchor):
                basket[anchor.sku] = basket.get(anchor.sku, 0) + _qty(rng, spec.shop_type, anchor.category)
                for partner_sku, chance in anchor.partners:
                    partner = by_sku[partner_sku]
                    if partner_sku not in basket and _life(partner, day) == 1.0 and rng.random() < chance:
                        basket[partner_sku] = _qty(rng, spec.shop_type, partner.category)

            sale_id = _new_id(rng)
            opening, closing = spec.open_hours
            sold_at = datetime.combine(day, time(rng.randint(opening, closing - 1), rng.randint(0, 59)), PKT)
            total = 0
            for sku, qty in basket.items():
                p = by_sku[sku]
                unit_price = round(p.price * (1 - demand.discount(spec.shop_type, p.category, day)))
                total += unit_price * qty
                data.sale_items.append(
                    {
                        "id": _new_id(rng),
                        "business_id": bid,
                        "sale_id": sale_id,
                        "product_id": product_ids[sku],
                        "qty": qty,
                        "unit_price": unit_price,
                    }
                )
            channel = "walk_in" if customer is None else rng.choices(channels, channel_w)[0]
            data.sales.append(
                {
                    "id": sale_id,
                    "business_id": bid,
                    "customer_id": customer and customer["id"],
                    "sold_at": sold_at,
                    "channel": channel,
                    "total": total,
                }
            )


def _set_stock(rng, spec, data: ShopData, end: date) -> None:
    """Stock on the last day: most products normal, some running low, some overstocked, dead ones stuck."""
    sale_day = {s["id"]: s["sold_at"].date() for s in data.sales}
    units_28d: dict = {}
    for item in data.sale_items:
        if (end - sale_day[item["sale_id"]]).days < 28:
            units_28d[item["product_id"]] = units_28d.get(item["product_id"], 0) + item["qty"]
    specs = {p.sku: p for p in spec.products}
    for row in data.products:
        per_day = units_28d.get(row["id"], 0) / 28
        if specs[row["sku"]].dead_from:
            row["stock_qty"], row["reorder_level"] = rng.randint(8, 30), 0
            continue
        reorder = max(1, math.ceil(per_day * 7))  # about one week of sales (supplier lead time)
        row["reorder_level"] = reorder
        roll = rng.random()
        if roll < 0.15:  # running low: at or below the reorder level
            row["stock_qty"] = rng.randint(0, reorder)
        else:  # normal (10-40 days of sales) or overstocked (60-120 days); always above reorder level
            days_cover = rng.uniform(10, 40) if roll < 0.88 else rng.uniform(60, 120)
            row["stock_qty"] = max(round(per_day * days_cover), reorder + 1 + rng.randint(0, 3))


def _abbreviate(rng, name: str) -> str:
    """Suppliers write item names their own way; Day 2 must still match them to products."""
    if rng.random() < 0.4:
        for long, short in _ABBREVIATIONS.items():
            name = name.replace(long, short)
    name = name.replace(" – ", " ") if rng.random() < 0.5 else name.replace("–", "-")
    return name[:34]  # the bill has room for 34 characters; the ground truth must equal what is printed


def _make_bills(rng, spec, data: ShopData, start: date, end: date) -> None:
    bid = data.business["id"]
    span = (end - start).days
    by_sku = {p.sku: p for p in spec.products}
    mismatch_index = rng.randrange(BILLS_PER_SHOP - 2)  # one bill per shop has a wrong printed total
    for i in range(BILLS_PER_SHOP):
        supplier_spec = spec.suppliers[i % len(spec.suppliers)]
        supplier = data.suppliers[i % len(spec.suppliers)]
        bill_date = start + timedelta(days=min(span, int(i * span / BILLS_PER_SHOP) + rng.randint(0, 6)))
        options = [
            r
            for r in data.products
            if by_sku[r["sku"]].category in supplier_spec.categories
            and _life(by_sku[r["sku"]], bill_date) == 1.0
        ]
        lines = rng.sample(options, k=min(len(options), rng.randint(3, 7)))
        bill_id = _new_id(rng)
        truth_items, true_total = [], 0
        for row in lines:
            p = by_sku[row["sku"]]
            qty = (
                rng.randint(2, 6)
                if p.category == "phone"
                else rng.randint(4, 15)
                if spec.shop_type == "boutique"
                else rng.randint(10, 40)
            )
            unit_cost = round(p.cost * rng.uniform(0.95, 1.05))
            true_total += qty * unit_cost
            description = _abbreviate(rng, p.name)
            data.bill_items.append(
                {
                    "id": _new_id(rng),
                    "business_id": bid,
                    "bill_id": bill_id,
                    "product_id": row["id"],
                    "description": description,
                    "qty": qty,
                    "unit_cost": unit_cost,
                }
            )
            truth_items.append(
                {
                    "description": description,
                    "product_sku": p.sku,
                    "qty": qty,
                    "unit_cost": unit_cost,
                    "amount": qty * unit_cost,
                }
            )
        mismatch = i == mismatch_index
        printed_total = true_total + (rng.choice([500, -300, 1000, 90]) if mismatch else 0)
        bill_no = f"{supplier_spec.bill_prefix}-{rng.randint(1000, 9999)}"
        image_path = f"data/bills/{spec.slug}/{bill_no}.jpg"
        data.bills.append(
            {
                "id": bill_id,
                "business_id": bid,
                "supplier_id": supplier["id"],
                "bill_date": bill_date,
                "total": printed_total,
                "image_path": image_path,
                "status": "pending" if i >= BILLS_PER_SHOP - 2 else "confirmed",
            }
        )
        data.bill_truth.append(
            {
                "file": image_path,
                "shop": spec.slug,
                "bill_no": bill_no,
                "supplier": supplier_spec.name,
                "date": bill_date.isoformat(),
                "date_format": rng.choice(["%d/%m/%Y", "%d-%m-%y", "%d %b %Y"]),
                "items": truth_items,
                "printed_total": printed_total,
                "true_total": true_total,
                "total_mismatch": mismatch,
                "degradation": rng.choice(DEGRADATIONS),
            }
        )


def build_shop(spec: ShopSpec, seed: int, start: date = START, end: date = END) -> ShopData:
    rng = random.Random(f"{seed}-{spec.slug}")  # each shop has its own stream: adding a shop changes no other
    bid = _new_id(rng)
    owner_id, staff_id = _new_id(rng), _new_id(rng)
    data = ShopData(
        spec=spec,
        business={"id": bid, "name": spec.name, "shop_type": spec.shop_type, "city": spec.city},
        users=[
            {"id": owner_id, "email": spec.owner_email, "full_name": spec.owner_name},
            {"id": staff_id, "email": spec.staff_email, "full_name": spec.staff_name},
        ],
        memberships=[
            {"business_id": bid, "user_id": owner_id, "role": "owner"},
            {"business_id": bid, "user_id": staff_id, "role": "staff"},
        ],
    )
    for p in spec.products:
        data.products.append(
            {
                "id": _new_id(rng),
                "business_id": bid,
                "sku": p.sku,
                "name": p.name,
                "category": p.category,
                "unit": p.unit,
                "cost_price": p.cost,
                "sale_price": p.price,
                "stock_qty": 0,
                "reorder_level": 0,
                "is_active": True,
            }
        )
    for s in spec.suppliers:
        data.suppliers.append(
            {
                "id": _new_id(rng),
                "business_id": bid,
                "name": s.name,
                "phone": f"+92 399 {rng.randint(1000000, 9999999)}",
            }
        )
    data.customers, profiles = _make_customers(rng, spec, bid, start, end)
    _simulate_sales(rng, spec, data, profiles, start, end)
    _set_stock(rng, spec, data, end)
    _make_bills(rng, spec, data, start, end)
    data.profiles = profiles
    return data


def build_dataset(seed: int = 42, start: date = START, end: date = END) -> list[ShopData]:
    return [build_shop(spec, seed, start, end) for spec in SHOPS]


def summary(shops: list[ShopData]) -> dict:
    rows = []
    for s in shops:
        days = sorted({sale["sold_at"].date() for sale in s.sales})
        rows.append(
            {
                "shop": s.spec.name,
                "type": s.spec.shop_type,
                "city": s.spec.city,
                "products": len(s.products),
                "customers": len(s.customers),
                "suppliers": len(s.suppliers),
                "sales": len(s.sales),
                "sale_items": len(s.sale_items),
                "bills": len(s.bills),
                "revenue_pkr": int(sum(x["total"] for x in s.sales)),
                "first_sale": days[0].isoformat() if days else None,
                "last_sale": days[-1].isoformat() if days else None,
            }
        )
    totals = {k: sum(r[k] for r in rows) for k in ("products", "customers", "sales", "sale_items", "bills")}
    return {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "shops": rows, "totals": totals}
