"""The WhatsApp sales agent's tools: the ONLY way the agent learns facts or changes anything.

Rule for Day 3: "the AI talks, the code decides".
  * Prices, stock, sizes, delivery times and policies come from these functions, read from the
    shop's own rows (row-level security: the session belongs to one shop).
  * Every limit is enforced here, not in the prompt: the discount cap set by the owner, stock
    before an item goes into the cart and again (locked) when the order is confirmed, cash on
    delivery only if the shop allows it.
  * Bad input from the AI (unknown product id, size the product isn't made in, too many pieces)
    raises ToolError with a plain message. The agent loop shows that message to the AI so it can
    correct itself; it never becomes a crash or a made-up answer.

Each tool is `name -> (arguments model, function)` in TOOLS, so step 2 can turn them into
function-calling declarations for the model without repeating anything.
"""

from __future__ import annotations

import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.bills import similarity


class ToolError(ValueError):
    """A problem the agent can fix (wrong id, no stock, ...). The message is shown to the AI."""


@dataclass
class AgentContext:
    session: Session
    business_id: str
    conversation_id: str | None = None
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    base_url: str = "http://localhost:8016"
    photos: list[dict] = field(default_factory=list)  # product photos to send after the reply (send_photo)


# ------------------------------------------------------------------ shop rules
DEFAULT_SETTINGS = {
    "agent_enabled": True,
    "max_discount_pct": Decimal(0),
    "cod_allowed": True,
    "delivery_fee": Decimal(0),
    "free_delivery_over": None,
    "delivery_days_city": 2,
    "delivery_days_other": 5,
}


def shop_settings(session: Session) -> dict:
    """The owner's rules. A shop that never set them gets the safe defaults (no discount)."""
    row = session.execute(text("SELECT * FROM shop_settings")).mappings().first()
    return {**DEFAULT_SETTINGS, **{k: v for k, v in (row or {}).items() if k in DEFAULT_SETTINGS}}


def _shop(session: Session) -> dict:
    return dict(session.execute(text("SELECT name, city FROM businesses")).mappings().one())


def _uuid(value: str, what: str = "product") -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise ToolError(f"'{value}' is not a {what} id. Use an id from search_products.") from None


def _money(x) -> int:
    """Rupees as a whole number for the AI (prices in the demo shops are whole rupees)."""
    return int(Decimal(x).quantize(Decimal(1), rounding=ROUND_DOWN))


# ------------------------------------------------------------------ products
# Customers write Roman Urdu and English mixed. These words are mapped to the words used in
# product names before searching ("lal jora" -> "red suit").
SYNONYMS = {
    "lal": "red maroon",
    "surkh": "red",
    "kala": "black",
    "kaala": "black",
    "safaid": "white",
    "safed": "white",
    "neela": "blue navy",
    "nila": "blue navy",
    "hara": "green",
    "peela": "yellow",
    "gulabi": "pink",
    "jora": "suit pc",
    "joda": "suit pc",
    "suit": "pc",
    "qameez": "kurta",
    "kameez": "kurta",
    "shalwar": "trouser",
    "pajama": "trouser",
    "chadar": "shawl",
    "bachon": "kids",
    "bachi": "kids frock",
    "charger": "charger adapter",
    "cover": "back cover",
    "doodh": "milk",
    "anday": "eggs",
    "anda": "eggs",
    "cheeni": "sugar",
    "chawal": "rice",
    "double": "bread",
    "roti": "bread",
}
STOP_WORDS = {"hai", "hain", "ka", "ki", "ke", "mein", "me", "koi", "kya", "aur", "wala", "wali", "the", "a"}


COLOUR_WORDS = set(
    "red maroon black white blue navy green yellow pink grey gray olive rust teal peach mustard "
    "beige lilac purple brown cream silver gold golden".split()
)


def _words(s: str) -> list[str]:
    return [w for w in re.sub(r"[^a-z0-9]+", " ", s.lower()).split() if w not in STOP_WORDS]


def _query_groups(query: str) -> list[set[str]]:
    """One group per word the customer used: the word plus what it means ("lal" -> red, maroon)."""
    return [{w, *SYNONYMS.get(w, "").split()} for w in _words(query)]


def _query_words(query: str) -> str:
    return " ".join(" ".join(sorted(g)) for g in _query_groups(query))


def _match_score(groups: list[set[str]], words: list[str]) -> float:
    """Share of the customer's words found in the product (colours count double), 0..1."""

    def hit(group: set[str]) -> bool:
        return any(w == x or (len(w) >= 3 and x.startswith(w)) for w in group for x in words)

    weights = [2.0 if group & COLOUR_WORDS else 1.0 for group in groups]
    return sum(wt for g, wt in zip(groups, weights, strict=True) if hit(g)) / sum(weights)


def _product_rows(
    session: Session, where: str = "", params: dict | None = None, lock: bool = False
) -> list[dict]:
    sql = (
        "SELECT id, sku, name, category, sale_price, stock_qty, attributes, image_path FROM products "
        f"WHERE is_active {where} ORDER BY name" + (" FOR UPDATE" if lock else "")
    )
    return [dict(r) for r in session.execute(text(sql), params or {}).mappings().all()]


def _brief(p: dict) -> dict:
    a = p.get("attributes") or {}
    out = {
        "product_id": str(p["id"]),
        "name": p["name"],
        "price": _money(p["sale_price"]),
        "in_stock": p["stock_qty"] > 0,
        "stock": max(p["stock_qty"], 0),
    }
    if p.get("image_path"):
        out["has_photo"] = True
    for key in ("colour", "fabric", "sizes"):
        if a.get(key):
            out[key] = a[key]
    return out


def _load_product(ctx: AgentContext, product_id: str, lock: bool = False) -> dict:
    pid = _uuid(product_id)
    rows = _product_rows(ctx.session, "AND id = CAST(:id AS uuid)", {"id": pid}, lock=lock)
    if not rows:
        raise ToolError(f"No product with id {product_id} in this shop. Use search_products first.")
    return rows[0]


class SearchArgs(BaseModel):
    query: str = Field(description="What the customer asked for, in their words, e.g. 'maroon kurta'")
    max_price: int | None = Field(None, description="Only products at or below this price in PKR")
    in_stock_only: bool = Field(False, description="Leave out products with no stock")


def search_products(ctx: AgentContext, args: SearchArgs) -> dict:
    """Find products by words in the name, category, colour, fabric or description. Best 5 first."""
    groups = _query_groups(args.query)
    if not groups:
        raise ToolError("The search words are empty. Ask the customer what they are looking for.")
    q = _query_words(args.query)
    scored = []
    for p in _product_rows(ctx.session):
        if args.max_price is not None and p["sale_price"] > args.max_price:
            continue
        if args.in_stock_only and p["stock_qty"] <= 0:
            continue
        a = p["attributes"] or {}
        haystack = " ".join(
            [
                p["name"],
                p["category"],
                a.get("colour", ""),
                a.get("fabric", ""),
                a.get("description", ""),
                a.get("look", ""),  # what the product photo shows (seed/photos.py)
            ]
        )
        score = _match_score(groups, _words(haystack))
        if score >= 0.34:  # at least a third of what was asked; char similarity only breaks ties
            scored.append((score + 0.05 * similarity(q, p["name"]), p))
    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    found = [_brief(p) for _, p in scored[:5]]
    return {"query": args.query, "products": found, "count": len(found)}


class ProductArgs(BaseModel):
    product_id: str = Field(description="product_id from search_products")


class StockArgs(ProductArgs):
    size: str | None = Field(None, description="Size the customer wants, e.g. 'M' or 'medium'")


SIZE_WORDS = {"small": "S", "medium": "M", "large": "L", "xl": "XL", "extra large": "XL", "xs": "XS"}


def _norm_size(size: str | None) -> str | None:
    if not size:
        return None
    s = size.strip().lower()
    return SIZE_WORDS.get(s, size.strip().upper())


def check_stock(ctx: AgentContext, args: StockArgs) -> dict:
    """How many pieces are in stock, and whether the product is made in the asked size."""
    p = _load_product(ctx, args.product_id)
    sizes = (p["attributes"] or {}).get("sizes") or []
    size = _norm_size(args.size)
    out = {**_brief(p)}
    if size is not None:
        if not sizes:
            out["size_note"] = "This product has no sizes (unstitched or one size)."
        elif size not in sizes:
            out["size_available"] = False
            out["size_note"] = f"Not made in size {size}. Sizes made: {', '.join(sizes)}."
        else:
            out["size_available"] = p["stock_qty"] > 0
            out["size_note"] = (
                f"Made in size {size}. Stock is counted for all sizes together, "
                "so the shop confirms the size when packing."
            )
    return out


def get_price(ctx: AgentContext, args: ProductArgs) -> dict:
    """The current price in PKR. Never quote a price that did not come from here."""
    p = _load_product(ctx, args.product_id)
    return {
        "product_id": str(p["id"]),
        "name": p["name"],
        "price": _money(p["sale_price"]),
        "currency": "PKR",
    }


def send_photo(ctx: AgentContext, args: ProductArgs) -> dict:
    """Send the customer the product's photo (after your reply). Only for products with has_photo."""
    p = _load_product(ctx, args.product_id)
    if not p.get("image_path"):
        raise ToolError("This product has no photo. Describe it from the tool facts instead.")
    if any(x["product_id"] == str(p["id"]) for x in ctx.photos):
        return {"sent": True, "name": p["name"], "note": "already being sent"}
    credit = ((p["attributes"] or {}).get("photo_by") or {}).get("name")
    caption = f"{p['name']} - Rs {_money(p['sale_price']):,.0f}"
    if credit:
        caption += f"\nPhoto: {credit} / Unsplash"
    ctx.photos.append({"product_id": str(p["id"]), "link": p["image_path"], "caption": caption})
    return {"sent": True, "name": p["name"], "note": "The photo goes out right after your reply."}


class RecommendArgs(BaseModel):
    product_id: str | None = Field(None, description="Suggest items that go with this product")


def recommend(ctx: AgentContext, args: RecommendArgs) -> dict:
    """Up to 3 in-stock suggestions: bought together with the product / cart, or best sellers."""
    from app.insights import customer_insights  # heavy (pandas); imported only when needed

    ins = customer_insights(ctx.session, ctx.business_id)
    if ins is None:
        return {"products": [], "note": "No sales history yet, so no suggestions."}
    basket = []
    if args.product_id:
        i = ins.product_index(_load_product(ctx, args.product_id)["id"])
        basket += [i] if i is not None else []
    order = _open_cart(ctx)
    if order:
        for line in _lines(ctx, order["id"]):
            i = ins.product_index(line["product_id"])
            if i is not None:
                basket.append(i)
    customer = _conversation(ctx).get("customer_id") if ctx.conversation_id else None
    picks = (
        ins.rec.complete_basket(basket, k=15) if basket else ins.rec.recommend(customer, k=15, new_only=True)
    )
    ids = [ins.product_brief(i)["id"] for i in picks]
    rows = {str(p["id"]): p for p in _product_rows(ctx.session, "AND stock_qty > 0")}
    found = [_brief(rows[i]) for i in ids if i in rows][:3]
    return {"products": found, "based_on": "bought together" if basket else "this customer and best sellers"}


# ------------------------------------------------------------------ cart and order
def _conversation(ctx: AgentContext) -> dict:
    if not ctx.conversation_id:
        raise ToolError("No conversation is open.")
    row = (
        ctx.session.execute(
            text("SELECT * FROM conversations WHERE id = CAST(:id AS uuid)"), {"id": ctx.conversation_id}
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ToolError("No conversation is open.")
    return dict(row)


def _open_cart(ctx: AgentContext, create: bool = False) -> dict | None:
    if not ctx.conversation_id:
        if create:
            raise ToolError("No conversation is open.")
        return None
    row = (
        ctx.session.execute(
            text(
                "SELECT * FROM orders WHERE conversation_id = CAST(:c AS uuid) AND status = 'cart' "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"c": ctx.conversation_id},
        )
        .mappings()
        .first()
    )
    if row is None and create:
        conv = _conversation(ctx)
        # One order number sequence per shop; the lock stops two chats getting the same number.
        ctx.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(CAST(:b AS text)))"), {"b": ctx.business_id}
        )
        no = ctx.session.execute(text("SELECT coalesce(max(order_no), 1000) + 1 FROM orders")).scalar_one()
        row = (
            ctx.session.execute(
                text(
                    "INSERT INTO orders (business_id, order_no, conversation_id, customer_id) "
                    "VALUES (:b, :no, CAST(:c AS uuid), :cust) RETURNING *"
                ),
                {"b": ctx.business_id, "no": no, "c": ctx.conversation_id, "cust": conv["customer_id"]},
            )
            .mappings()
            .one()
        )
    return dict(row) if row else None


def _lines(ctx: AgentContext, order_id) -> list[dict]:
    return [
        dict(r)
        for r in ctx.session.execute(
            text(
                "SELECT oi.id, oi.product_id, p.name, oi.size, oi.qty, oi.unit_price "
                "FROM order_items oi JOIN products p "
                "ON p.business_id = oi.business_id AND p.id = oi.product_id "
                "WHERE oi.order_id = CAST(:o AS uuid) ORDER BY p.name, oi.size"
            ),
            {"o": str(order_id)},
        )
        .mappings()
        .all()
    ]


def _totals(ctx: AgentContext, order: dict, lines: list[dict]) -> dict:
    settings = shop_settings(ctx.session)
    subtotal = sum(Decimal(line["qty"]) * line["unit_price"] for line in lines)
    discount = (subtotal * Decimal(order["discount_pct"]) / 100).quantize(Decimal(1), rounding=ROUND_DOWN)
    after = subtotal - discount
    free_over = settings["free_delivery_over"]
    fee = (
        Decimal(0)
        if not lines or (free_over is not None and after >= free_over)
        else settings["delivery_fee"]
    )
    return {"subtotal": subtotal, "discount": discount, "delivery_fee": fee, "total": after + fee}


def _summary(ctx: AgentContext, order: dict) -> dict:
    lines = _lines(ctx, order["id"])
    t = _totals(ctx, order, lines)
    return {
        "order_no": order["order_no"],
        "status": order["status"],
        "items": [
            {
                "product_id": str(x["product_id"]),
                "name": x["name"],
                **({"size": x["size"]} if x["size"] else {}),
                "qty": x["qty"],
                "unit_price": _money(x["unit_price"]),
                "line_total": _money(x["qty"] * x["unit_price"]),
            }
            for x in lines
        ],
        "subtotal": _money(t["subtotal"]),
        "discount_pct": float(order["discount_pct"]),
        "discount": _money(t["discount"]),
        "delivery_fee": _money(t["delivery_fee"]),
        "total": _money(t["total"]),
        "customer_name": order["customer_name"],
        "city": order["city"],
        "address": order["address"],
        "payment": order["payment"],
    }


def _touch(ctx: AgentContext, order_id) -> None:
    ctx.session.execute(
        text("UPDATE orders SET updated_at = :now WHERE id = CAST(:o AS uuid)"),
        {"now": ctx.now, "o": str(order_id)},
    )


class AddArgs(StockArgs):
    qty: int = Field(1, ge=1, le=20, description="Number of pieces")


def add_to_cart(ctx: AgentContext, args: AddArgs) -> dict:
    """Put a product in the customer's cart at today's price, if there is enough stock."""
    p = _load_product(ctx, args.product_id)
    sizes = (p["attributes"] or {}).get("sizes") or []
    size = _norm_size(args.size)
    if sizes and size is None:
        raise ToolError(f"Ask the customer for a size first. Sizes made: {', '.join(sizes)}.")
    if sizes and size not in sizes:
        raise ToolError(f"{p['name']} is not made in size {size}. Sizes made: {', '.join(sizes)}.")
    if not sizes:
        size = None
    order = _open_cart(ctx, create=True)
    in_cart = sum(x["qty"] for x in _lines(ctx, order["id"]) if str(x["product_id"]) == str(p["id"]))
    if in_cart + args.qty > p["stock_qty"]:
        left = max(p["stock_qty"] - in_cart, 0)
        raise ToolError(
            f"Only {left} more piece(s) of {p['name']} available (stock {max(p['stock_qty'], 0)})."
        )
    existing = ctx.session.execute(
        text(
            "SELECT id FROM order_items WHERE order_id = :o AND product_id = :p "
            "AND size IS NOT DISTINCT FROM CAST(:s AS text)"
        ),
        {"o": order["id"], "p": p["id"], "s": size},
    ).scalar()
    if existing:
        ctx.session.execute(
            text("UPDATE order_items SET qty = qty + :q WHERE id = :i"), {"q": args.qty, "i": existing}
        )
    else:
        ctx.session.execute(
            text(
                "INSERT INTO order_items (business_id, order_id, product_id, size, qty, unit_price) "
                "VALUES (:b, :o, :p, :s, :q, :price)"
            ),
            {
                "b": ctx.business_id,
                "o": order["id"],
                "p": p["id"],
                "s": size,
                "q": args.qty,
                "price": p["sale_price"],
            },
        )
    _touch(ctx, order["id"])
    return _summary(ctx, order)


def remove_from_cart(ctx: AgentContext, args: ProductArgs) -> dict:
    """Take a product (all its sizes) out of the cart."""
    order = _open_cart(ctx)
    if order is None:
        raise ToolError("The cart is empty.")
    pid = _uuid(args.product_id)
    gone = ctx.session.execute(
        text("DELETE FROM order_items WHERE order_id = :o AND product_id = CAST(:p AS uuid)"),
        {"o": order["id"], "p": pid},
    ).rowcount
    if not gone:
        raise ToolError("That product is not in the cart.")
    _touch(ctx, order["id"])
    return _summary(ctx, order)


class NoArgs(BaseModel):
    pass


def view_cart(ctx: AgentContext, args: NoArgs) -> dict:
    """What is in the cart now, with totals."""
    order = _open_cart(ctx)
    if order is None:
        return {"items": [], "total": 0, "note": "The cart is empty."}
    return _summary(ctx, order)


class DiscountArgs(BaseModel):
    requested_pct: float = Field(ge=0, le=100, description="Discount the agent wants to give, in percent")


def apply_discount(ctx: AgentContext, args: DiscountArgs) -> dict:
    """Ask for a discount on the cart. The code caps it at the owner's limit; the AI cannot go higher.
    The asked-for percent is not echoed back: only the granted one is a fact the agent may quote."""
    order = _open_cart(ctx)
    if order is None or not _lines(ctx, order["id"]):
        raise ToolError("Add products to the cart before talking about a discount.")
    cap = Decimal(shop_settings(ctx.session)["max_discount_pct"])
    granted = min(Decimal(str(args.requested_pct)), cap).quantize(Decimal("0.01"))
    ctx.session.execute(
        text("UPDATE orders SET discount_pct = :d, updated_at = :now WHERE id = :o"),
        {"d": granted, "now": ctx.now, "o": order["id"]},
    )
    order["discount_pct"] = granted
    return {
        "granted_pct": float(granted),
        "limit_reached": granted < Decimal(str(args.requested_pct)),
        "cart": _summary(ctx, order),
    }


class DeliveryArgs(BaseModel):
    customer_name: str = Field(min_length=2, max_length=80)
    city: str = Field(min_length=2, max_length=60)
    address: str = Field(min_length=5, max_length=300)


def delivery_days(ctx: AgentContext, city: str | None) -> int:
    s = shop_settings(ctx.session)
    if city and city.strip().lower() == _shop(ctx.session)["city"].lower():
        return s["delivery_days_city"]
    return s["delivery_days_other"]


def set_delivery(ctx: AgentContext, args: DeliveryArgs) -> dict:
    """Save the name, city and address for the cart's delivery."""
    order = _open_cart(ctx)
    if order is None or not _lines(ctx, order["id"]):
        raise ToolError("The cart is empty; add products first.")
    ctx.session.execute(
        text(
            "UPDATE orders SET customer_name = :n, city = :c, address = :a, updated_at = :now WHERE id = :o"
        ),
        {
            "n": args.customer_name.strip(),
            "c": args.city.strip(),
            "a": args.address.strip(),
            "now": ctx.now,
            "o": order["id"],
        },
    )
    order.update(
        customer_name=args.customer_name.strip(), city=args.city.strip(), address=args.address.strip()
    )
    return {**_summary(ctx, order), "delivery_days": delivery_days(ctx, args.city)}


class ConfirmArgs(BaseModel):
    payment: Literal["cod", "link"] = Field(description="cod = cash on delivery, link = pay online (test)")


def confirm_order(ctx: AgentContext, args: ConfirmArgs) -> dict:
    """Turn the cart into a real order: checks stock again (locked), takes it out of stock and
    records the sale (channel whatsapp), so it shows on the owner's dashboard."""
    order = _open_cart(ctx)
    if order is None:
        raise ToolError("The cart is empty.")
    lines = _lines(ctx, order["id"])
    if not lines:
        raise ToolError("The cart is empty.")
    if not (order["customer_name"] and order["city"] and order["address"]):
        raise ToolError("Ask for the name, city and address and call set_delivery before confirming.")
    settings = shop_settings(ctx.session)
    if args.payment == "cod" and not settings["cod_allowed"]:
        raise ToolError("This shop does not take cash on delivery. Offer the payment link.")

    need: dict[str, int] = {}
    for line in lines:
        need[str(line["product_id"])] = need.get(str(line["product_id"]), 0) + line["qty"]
    for pid, qty in sorted(need.items()):  # fixed order: two orders never lock each other
        p = _load_product(ctx, pid, lock=True)
        if p["stock_qty"] < qty:
            raise ToolError(f"Sorry, only {max(p['stock_qty'], 0)} of {p['name']} left now. Change the cart.")

    t = _totals(ctx, order, lines)
    factor = (t["subtotal"] - t["discount"]) / t["subtotal"] if t["subtotal"] else Decimal(1)
    sale_id = ctx.session.execute(
        text(
            "INSERT INTO sales (business_id, customer_id, sold_at, channel, total) "
            "VALUES (:b, :c, :now, 'whatsapp', :t) RETURNING id"
        ),
        {"b": ctx.business_id, "c": order["customer_id"], "now": ctx.now, "t": t["subtotal"] - t["discount"]},
    ).scalar_one()
    for line in lines:
        ctx.session.execute(
            text(
                "INSERT INTO sale_items (business_id, sale_id, product_id, qty, unit_price) "
                "VALUES (:b, :s, :p, :q, :u)"
            ),
            {
                "b": ctx.business_id,
                "s": sale_id,
                "p": line["product_id"],
                "q": line["qty"],
                "u": (line["unit_price"] * factor).quantize(Decimal("0.01")),
            },
        )
    for pid, qty in need.items():
        ctx.session.execute(
            text("UPDATE products SET stock_qty = stock_qty - :q WHERE id = CAST(:p AS uuid)"),
            {"q": qty, "p": pid},
        )
    token = secrets.token_urlsafe(16) if args.payment == "link" else None
    ctx.session.execute(
        text(
            "UPDATE orders SET status = 'confirmed', payment = :pay, sale_id = :s, delivery_fee = :fee, "
            "pay_token = :tok, confirmed_at = :now, updated_at = :now WHERE id = :o"
        ),
        {
            "pay": args.payment,
            "s": sale_id,
            "fee": t["delivery_fee"],
            "tok": token,
            "now": ctx.now,
            "o": order["id"],
        },
    )
    order.update(status="confirmed", payment=args.payment)
    out = {**_summary(ctx, order), "delivery_days": delivery_days(ctx, order["city"])}
    if token:
        out["payment_link"] = f"{ctx.base_url}/pay/{ctx.business_id}/{token}"
        out["payment_note"] = "TEST payment page: no real money moves."
    return out


class OrderNoArgs(BaseModel):
    order_no: int = Field(description="The order number the customer was given")


def _order_by_no(ctx: AgentContext, order_no: int) -> dict:
    row = (
        ctx.session.execute(
            text("SELECT * FROM orders WHERE order_no = :n AND status <> 'cart'"), {"n": order_no}
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ToolError(f"No order number {order_no} in this shop.")
    order = dict(row)
    # A customer may only ask about orders from their own chat.
    if ctx.conversation_id and str(order["conversation_id"]) != str(ctx.conversation_id):
        raise ToolError(f"Order {order_no} was not placed from this chat. Hand off if the customer insists.")
    return order


def payment_link(ctx: AgentContext, args: OrderNoArgs) -> dict:
    """The (TEST) payment link of a confirmed order that is paid online."""
    order = _order_by_no(ctx, args.order_no)
    if order["status"] == "paid":
        return {"order_no": order["order_no"], "note": "Already paid."}
    if order["status"] != "confirmed":
        raise ToolError(f"Order {args.order_no} is {order['status']}; it cannot be paid.")
    token = order["pay_token"]
    if not token:
        token = secrets.token_urlsafe(16)
        ctx.session.execute(
            text("UPDATE orders SET pay_token = :t, payment = 'link', updated_at = :now WHERE id = :o"),
            {"t": token, "now": ctx.now, "o": order["id"]},
        )
    total = _summary(ctx, order)["total"]
    return {
        "order_no": order["order_no"],
        "amount": total,
        "payment_link": f"{ctx.base_url}/pay/{ctx.business_id}/{token}",
        "note": "TEST payment page: no real money moves.",
    }


def order_status(ctx: AgentContext, args: OrderNoArgs) -> dict:
    """Status, items and expected delivery of an order placed from this chat."""
    order = _order_by_no(ctx, args.order_no)
    out = _summary(ctx, order)
    if order["status"] in ("confirmed", "paid") and order["confirmed_at"]:
        days = delivery_days(ctx, order["city"])
        out["delivery_by"] = (order["confirmed_at"] + timedelta(days=days)).date().isoformat()
    return out


# ------------------------------------------------------------------ policies and people
class PolicyArgs(BaseModel):
    question: str = Field(description="The customer's question about delivery, returns, payment, timing, ...")


def _settings_facts(ctx: AgentContext) -> list[tuple[str, str]]:
    """The shop's rules written out as policy text, so numbers in answers always match the settings."""
    s, shop = shop_settings(ctx.session), _shop(ctx.session)
    fee = "free" if not s["delivery_fee"] else f"Rs {_money(s['delivery_fee'])}"
    free = (
        f" Free delivery on orders of Rs {_money(s['free_delivery_over'])} or more."
        if s["free_delivery_over"]
        else ""
    )
    return [
        (
            "delivery",
            f"Delivery in {shop['city']} takes about {s['delivery_days_city']} day(s); other cities about "
            f"{s['delivery_days_other']} day(s). Delivery charge: {fee}.{free}",
        ),
        (
            "payment",
            ("Cash on delivery is available. " if s["cod_allowed"] else "No cash on delivery. ")
            + "You can also pay online with a payment link (test mode in this demo).",
        ),
    ]


def shop_policy(ctx: AgentContext, args: PolicyArgs) -> dict:
    """The 2 policy texts that best match the question. Answer only from these texts."""
    rows = [
        (r.topic, r.body) for r in ctx.session.execute(text("SELECT topic, body FROM shop_policies")).all()
    ]
    docs = _settings_facts(ctx) + rows
    q = _query_words(args.question)
    scored = sorted(docs, key=lambda d: -max(similarity(q, d[0] + " " + d[1]), similarity(q, d[0])))
    return {"policies": [{"topic": t, "text": b} for t, b in scored[:2]]}


class HandoffArgs(BaseModel):
    reason: Literal["complaint", "asked_for_person", "bargain", "unsure", "other"]
    summary: str = Field(min_length=5, max_length=500, description="One or two lines for the owner")


def handoff(ctx: AgentContext, args: HandoffArgs) -> dict:
    """Pass the chat to the owner. The agent stops answering this chat until the owner hands it back."""
    _conversation(ctx)
    ctx.session.execute(
        text(
            "INSERT INTO handoffs (business_id, conversation_id, reason, summary) "
            "VALUES (:b, CAST(:c AS uuid), :r, :s)"
        ),
        {"b": ctx.business_id, "c": ctx.conversation_id, "r": args.reason, "s": args.summary},
    )
    ctx.session.execute(
        text("UPDATE conversations SET status = 'owner' WHERE id = CAST(:c AS uuid)"),
        {"c": ctx.conversation_id},
    )
    return {"handed_off": True, "reason": args.reason, "note": "Tell the customer the owner will reply soon."}


# ------------------------------------------------------------------ registry
TOOLS: dict[str, tuple[type[BaseModel], object]] = {
    "search_products": (SearchArgs, search_products),
    "check_stock": (StockArgs, check_stock),
    "get_price": (ProductArgs, get_price),
    "send_photo": (ProductArgs, send_photo),
    "recommend": (RecommendArgs, recommend),
    "add_to_cart": (AddArgs, add_to_cart),
    "remove_from_cart": (ProductArgs, remove_from_cart),
    "view_cart": (NoArgs, view_cart),
    "apply_discount": (DiscountArgs, apply_discount),
    "set_delivery": (DeliveryArgs, set_delivery),
    "confirm_order": (ConfirmArgs, confirm_order),
    "payment_link": (OrderNoArgs, payment_link),
    "order_status": (OrderNoArgs, order_status),
    "shop_policy": (PolicyArgs, shop_policy),
    "handoff": (HandoffArgs, handoff),
}


def run_tool(ctx: AgentContext, name: str, raw_args: dict) -> dict:
    """Run one tool call from the AI. Always returns a dict: the result, or {"error": "..."}.
    A failed tool call is rolled back on its own (savepoint), so a half-done change never stays."""
    if name not in TOOLS:
        return {"error": f"Unknown tool '{name}'. Tools: {', '.join(TOOLS)}."}
    model, fn = TOOLS[name]
    try:
        args = model.model_validate(raw_args or {})
    except ValueError as e:
        return {"error": f"Bad arguments for {name}: {e}"}
    savepoint = ctx.session.begin_nested()
    try:
        result = fn(ctx, args)
    except ToolError as e:
        savepoint.rollback()
        return {"error": str(e)}
    savepoint.commit()
    return result


# ------------------------------------------------------------------ chats (used by the agent loop)
def open_conversation(session: Session, business_id, contact: str, channel: str = "whatsapp") -> str:
    """The chat with this contact, created on the first message."""
    row = session.execute(
        text("SELECT id FROM conversations WHERE channel = :ch AND contact = :c"),
        {"ch": channel, "c": contact},
    ).scalar()
    if row:
        return str(row)
    return str(
        session.execute(
            text(
                "INSERT INTO conversations (business_id, channel, contact) VALUES (:b, :ch, :c) RETURNING id"
            ),
            {"b": str(business_id), "ch": channel, "c": contact},
        ).scalar_one()
    )


def log_message(
    session: Session, business_id, conversation_id: str, sender: str, body: str, kind: str = "text", meta=None
) -> None:
    import json

    session.execute(
        text(
            "INSERT INTO messages (business_id, conversation_id, sender, kind, body, meta) "
            "VALUES (:b, CAST(:c AS uuid), :s, :k, :body, CAST(:m AS jsonb))"
        ),
        {
            "b": str(business_id),
            "c": conversation_id,
            "s": sender,
            "k": kind,
            "body": body,
            "m": json.dumps(meta or {}, default=str),
        },
    )
    if sender == "customer":
        session.execute(
            text("UPDATE conversations SET last_customer_at = now() WHERE id = CAST(:c AS uuid)"),
            {"c": conversation_id},
        )


def abandoned_carts(session: Session, now: datetime, idle: timedelta = timedelta(hours=2)) -> list[dict]:
    """Carts with items, untouched for `idle`, never followed up, where WhatsApp still allows a
    normal message (the customer wrote in the last 24 hours)."""
    rows = session.execute(
        text(
            "SELECT o.id, o.order_no, o.conversation_id, c.contact FROM orders o "
            "JOIN conversations c ON c.business_id = o.business_id AND c.id = o.conversation_id "
            "WHERE o.status = 'cart' AND o.followup_sent_at IS NULL AND o.updated_at < :idle "
            "AND c.status = 'agent' AND c.last_customer_at > :window "
            "AND EXISTS (SELECT 1 FROM order_items oi WHERE oi.order_id = o.id)"
        ),
        {"idle": now - idle, "window": now - timedelta(hours=24)},
    ).mappings()
    return [dict(r) for r in rows]


def mark_paid(session: Session, token: str, now: datetime) -> dict | None:
    """The TEST payment page calls this, with the shop id from the link set on the session
    (the page has no login). Returns the order, or None for an unknown token."""
    row = (
        session.execute(
            text(
                "UPDATE orders SET status = 'paid', paid_at = :now, updated_at = :now "
                "WHERE pay_token = :t AND status = 'confirmed' RETURNING order_no, status"
            ),
            {"t": token, "now": now},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None
