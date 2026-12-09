"""Supplier bills: photo -> AI reading -> checks -> owner confirms -> stock and costs update.

Flow
  1. read_bill()      Gemini reads the photo and returns supplier, bill no, date, lines, printed total.
                      The prompt includes THIS shop's product list, so the AI can say which product
                      each line is ("Emb. Chiffon Formal" -> SKU NB-FRM-01).
  2. check_bill()     plain Python checks, no AI: does qty x cost = amount on each line? do the lines
                      add up to the printed total? is the date sensible? is every line matched to a
                      product? was this bill already entered?
  3. save as pending  nothing changes in stock yet (ADR 0005: AI never changes stock by itself).
  4. confirm_bill()   the owner reviews and corrects, then confirms. Only now: stock goes up and each
                      product's cost price becomes the cost on this bill.

Matching a line to a product has two methods, compared in tools/bill_eval.py:
  AI          the SKU Gemini picked from the catalogue in the prompt
  fuzzy       plain text similarity (baseline), also used when the AI gave no or an unknown SKU
"""

from __future__ import annotations

import difflib
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.formatting import group, rs
from app.llm import ask_json, image_part

TOLERANCE = 1.0  # rupees: rounding on printed bills
FUZZY_MIN = 0.6  # below this similarity, a line is left unmatched for the owner to pick


# ---------------------------------------------------------------- what the AI must return
class BillLine(BaseModel):
    description: str = Field(description="item name exactly as printed")
    qty: int = Field(description="quantity")
    unit_cost: float = Field(description="price per unit as printed")
    amount: float | None = Field(None, description="line amount as printed, or null if not printed")
    product_sku: str | None = Field(None, description="SKU from the catalogue for this item, or null")


class BillReading(BaseModel):
    supplier: str = Field(description="supplier / seller name at the top of the bill")
    bill_no: str | None = Field(None, description="bill or invoice number as printed")
    date_printed: str | None = Field(None, description="the bill date exactly as printed, unchanged")
    date: str | None = Field(None, description="bill date as YYYY-MM-DD")
    items: list[BillLine]
    printed_total: float | None = Field(None, description="grand total exactly as printed")


PROMPT = """You are reading a supplier bill (purchase invoice) for a small shop in Pakistan.
Return the fields exactly as printed. Do not calculate or correct anything: if the printed total
looks wrong, still return the printed number.

Dates are written day first in Pakistan (03-04-26 is 3 April 2026). Return the date twice: exactly
as printed (date_printed), and as YYYY-MM-DD (date).
Amounts are in Pakistani rupees; return plain numbers without commas or "Rs".

Item names may be shortened on the bill (for example "Emb." for "Embroidered"). For each line, pick
the SKU of the same product from the shop's catalogue below, or null if none of them is that product.

Shop catalogue (SKU | product name):
{catalogue}
"""


DAY_FIRST = [
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d.%m.%y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%Y-%m-%d",
]


def resolve_date(reading: BillReading) -> BillReading:
    """Use OUR day-first reading of the printed date; the AI's own conversion only as a fallback.

    Found in the evaluation: the AI once read "04/03/2026" as 3 April instead of 4 March,
    although the prompt says day first. Parsing the printed text ourselves cannot swap them.
    """
    printed = re.sub(r"\s+", " ", (reading.date_printed or "").strip().rstrip("."))
    for fmt in DAY_FIRST:
        try:
            reading.date = datetime.strptime(printed, fmt).date().isoformat()
            return reading
        except ValueError:
            continue
    return reading


def read_bill(
    image: bytes, catalogue: list[tuple[str, str]], *, mime_type: str = "image/jpeg", model=None, **log
) -> tuple[BillReading, dict]:
    """Ask Gemini to read one bill photo. `log` = session/business_id for the usage log."""
    lines = "\n".join(f"{sku} | {name}" for sku, name in catalogue)
    reading, info = ask_json(
        BillReading,
        [image_part(image, mime_type), PROMPT.format(catalogue=lines)],
        feature="bill",
        model=model,
        **log,
    )
    return resolve_date(reading), info


# ---------------------------------------------------------------- matching (baseline + fallback)
def _norm(s: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).split()


def similarity(printed: str, name: str) -> float:
    """0..1. Word by word: a printed word counts if it equals or starts a catalogue word
    ("emb" -> "embroidered"), then blended with plain character similarity."""
    a, b = _norm(printed), _norm(name)
    if not a or not b:
        return 0.0
    hits = sum(any(w == x or (len(w) >= 3 and x.startswith(w)) for x in b) for w in a)
    words = hits / max(len(a), len(b))
    chars = difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()
    return 0.6 * words + 0.4 * chars


def fuzzy_match(description: str, catalogue: list[tuple[str, str]]) -> tuple[str | None, float]:
    best = max(catalogue, key=lambda c: similarity(description, c[1]), default=None)
    if best is None:
        return None, 0.0
    score = similarity(description, best[1])
    return (best[0], score) if score >= FUZZY_MIN else (None, score)


def match_lines(reading: BillReading, catalogue: list[tuple[str, str]]) -> list[dict]:
    """Final SKU per line: the AI's choice if it is a real SKU, else the fuzzy match."""
    skus = {sku for sku, _ in catalogue}
    out = []
    for line in reading.items:
        if line.product_sku in skus:
            out.append({"sku": line.product_sku, "method": "ai"})
            continue
        sku, score = fuzzy_match(line.description, catalogue)
        out.append({"sku": sku, "method": "fuzzy" if sku else "none", "score": round(score, 2)})
    return out


# ---------------------------------------------------------------- checks (no AI)
def parse_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def check_bill(reading: BillReading, matches: list[dict], today: date, duplicate: bool = False) -> list[dict]:
    """Problems for the owner to look at. level "error" = must be fixed or accepted before confirming."""
    checks: list[dict] = []
    for i, line in enumerate(reading.items, 1):
        if line.qty <= 0 or line.unit_cost < 0:
            checks.append(
                {
                    "level": "error",
                    "code": "bad_line",
                    "line": i,
                    "msg": f"Line {i}: quantity or cost is not valid",
                }
            )
        if line.amount is not None and abs(line.qty * line.unit_cost - line.amount) > TOLERANCE:
            checks.append(
                {
                    "level": "warning",
                    "code": "line_maths",
                    "line": i,
                    "msg": f"Line {i}: {line.qty} x {group(line.unit_cost)} = "
                    f"{group(line.qty * line.unit_cost)}, "
                    f"but the bill says {group(line.amount)}",
                }
            )
    lines_total = sum(line.qty * line.unit_cost for line in reading.items)
    if reading.printed_total is None:
        checks.append({"level": "warning", "code": "no_total", "msg": "No total found on the bill"})
    elif abs(lines_total - reading.printed_total) > TOLERANCE:
        diff = reading.printed_total - lines_total
        checks.append(
            {
                "level": "error",
                "code": "total_mismatch",
                "msg": f"The lines add up to {rs(lines_total)}, but the printed total is "
                f"{rs(reading.printed_total)} ({'over' if diff > 0 else 'under'} by {rs(abs(diff))})",
            }
        )
    bill_date = parse_date(reading.date)
    if bill_date is None:
        checks.append({"level": "error", "code": "no_date", "msg": "The date could not be read"})
    elif bill_date > today:
        checks.append(
            {"level": "error", "code": "future_date", "msg": f"The date {bill_date} is in the future"}
        )
    elif bill_date < today - timedelta(days=365):
        checks.append(
            {"level": "warning", "code": "old_date", "msg": f"The date {bill_date} is over a year ago"}
        )
    for i, m in enumerate(matches, 1):
        if not m["sku"]:
            checks.append(
                {
                    "level": "warning",
                    "code": "unmatched",
                    "line": i,
                    "msg": f"Line {i}: no matching product, pick one",
                }
            )
    if duplicate:
        checks.append(
            {
                "level": "error",
                "code": "duplicate",
                "msg": "A bill with this supplier and number was already entered",
            }
        )
    return checks


# ---------------------------------------------------------------- database
def shop_catalogue(session: Session) -> list[tuple[str, str]]:
    rows = session.execute(text("SELECT sku, name FROM products WHERE is_active ORDER BY sku")).all()
    return [(r.sku, r.name) for r in rows]


def _is_duplicate(session: Session, supplier: str, bill_no: str | None, exclude=None) -> bool:
    if not bill_no:
        return False
    return bool(
        session.execute(
            text(
                "SELECT 1 FROM bills WHERE lower(bill_no) = lower(:n) AND lower(supplier_name) = lower(:s) "
                "AND (CAST(:x AS uuid) IS NULL OR id <> CAST(:x AS uuid)) LIMIT 1"
            ),
            {"n": bill_no, "s": supplier, "x": str(exclude) if exclude else None},
        ).first()
    )


def save_pending(session: Session, business_id, reading: BillReading, image_path: str, today: date) -> str:
    """Store the AI reading as a pending bill (stock unchanged). Returns the bill id."""
    catalogue = shop_catalogue(session)
    matches = match_lines(reading, catalogue)
    checks = check_bill(reading, matches, today, _is_duplicate(session, reading.supplier, reading.bill_no))
    ids = dict(session.execute(text("SELECT sku, id FROM products")).all())
    bill_date = parse_date(reading.date) or today
    total = (
        reading.printed_total
        if reading.printed_total is not None
        else sum(line.qty * line.unit_cost for line in reading.items)
    )
    bill_id = session.execute(
        text(
            "INSERT INTO bills (business_id, bill_date, total, image_path, status, bill_no, supplier_name, "
            "extracted, checks) VALUES (:b, :d, :t, :img, 'pending', :no, :sup, CAST(:ex AS jsonb), "
            "CAST(:ch AS jsonb)) RETURNING id"
        ),
        {
            "b": str(business_id),
            "d": bill_date,
            "t": max(total, 0),
            "img": image_path,
            "no": reading.bill_no,
            "sup": reading.supplier,
            "ex": reading.model_dump_json(),
            "ch": _json(checks),
        },
    ).scalar_one()
    for n, (line, m) in enumerate(zip(reading.items, matches, strict=True), 1):
        session.execute(
            text(
                "INSERT INTO bill_items "
                "(business_id, bill_id, product_id, description, qty, unit_cost, line_no) "
                "VALUES (:b, :bill, :p, :desc, :q, :c, :n)"
            ),
            {
                "n": n,
                "b": str(business_id),
                "bill": bill_id,
                "p": ids.get(m["sku"]),
                "desc": line.description,
                "q": max(line.qty, 1),
                "c": max(line.unit_cost, 0),
            },
        )
    return str(bill_id)


class ConfirmLine(BaseModel):
    description: str
    qty: int = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)
    product_id: str | None = None  # None = not a product we stock (e.g. delivery charge)


class ConfirmBill(BaseModel):
    supplier: str = Field(min_length=1, max_length=200)
    bill_no: str | None = None
    bill_date: date
    total: Decimal = Field(ge=0)
    items: list[ConfirmLine] = Field(min_length=1)
    accept_warnings: bool = False  # the owner saw the red checks and confirms anyway


class ConfirmError(ValueError):
    pass


def confirm_bill(session: Session, business_id, bill_id: str, body: ConfirmBill, today: date) -> dict:
    """Apply the owner's corrections, then add stock and update cost prices, all in one transaction."""
    bill = session.execute(
        text("SELECT id, status FROM bills WHERE id = CAST(:id AS uuid) FOR UPDATE"), {"id": bill_id}
    ).first()
    if bill is None:
        raise LookupError("bill not found")
    if bill.status == "confirmed":
        raise ConfirmError("This bill is already confirmed; stock was added then")

    reading = BillReading(
        supplier=body.supplier,
        bill_no=body.bill_no,
        date=body.bill_date.isoformat(),
        items=[
            BillLine(description=i.description, qty=i.qty, unit_cost=float(i.unit_cost)) for i in body.items
        ],
        printed_total=float(body.total),
    )
    matches = [{"sku": i.product_id} for i in body.items]  # unmatched lines just are not stocked
    checks = [
        c
        for c in check_bill(
            reading, matches, today, _is_duplicate(session, body.supplier, body.bill_no, bill_id)
        )
        if c["code"] != "unmatched"
    ]
    errors = [c for c in checks if c["level"] == "error"]
    if errors and not body.accept_warnings:
        raise ConfirmError("; ".join(c["msg"] for c in errors))

    valid = {str(r[0]) for r in session.execute(text("SELECT id FROM products")).all()}
    for line in body.items:
        if line.product_id and line.product_id not in valid:  # other shop's product id looks like none
            raise ConfirmError(f"Unknown product for line '{line.description}'")

    supplier_id = session.execute(
        text("SELECT id FROM suppliers WHERE lower(name) = lower(:n) LIMIT 1"), {"n": body.supplier}
    ).scalar()
    if supplier_id is None:
        supplier_id = session.execute(
            text("INSERT INTO suppliers (business_id, name) VALUES (:b, :n) RETURNING id"),
            {"b": str(business_id), "n": body.supplier},
        ).scalar_one()

    session.execute(text("DELETE FROM bill_items WHERE bill_id = CAST(:id AS uuid)"), {"id": bill_id})
    stocked = 0
    for n, line in enumerate(body.items, 1):
        session.execute(
            text(
                "INSERT INTO bill_items "
                "(business_id, bill_id, product_id, description, qty, unit_cost, line_no) "
                "VALUES (:b, CAST(:bill AS uuid), CAST(:p AS uuid), :d, :q, :c, :n)"
            ),
            {
                "b": str(business_id),
                "bill": bill_id,
                "p": line.product_id,
                "d": line.description,
                "q": line.qty,
                "c": line.unit_cost,
                "n": n,
            },
        )
        if line.product_id:
            session.execute(
                text(
                    "UPDATE products SET stock_qty = stock_qty + :q, cost_price = :c "
                    "WHERE id = CAST(:p AS uuid)"
                ),
                {"q": line.qty, "c": line.unit_cost, "p": line.product_id},
            )
            stocked += line.qty
    session.execute(
        text(
            "UPDATE bills SET status = 'confirmed', confirmed_at = :now, supplier_id = :s, "
            "supplier_name = :sn, bill_no = :no, bill_date = :d, total = :t, checks = CAST(:ch AS jsonb) "
            "WHERE id = CAST(:id AS uuid)"
        ),
        {
            "now": datetime.now(UTC),
            "s": supplier_id,
            "sn": body.supplier,
            "no": body.bill_no,
            "d": body.bill_date,
            "t": body.total,
            "ch": _json(checks),
            "id": bill_id,
        },
    )
    return {"bill_id": bill_id, "units_added": stocked, "accepted_checks": [c["code"] for c in errors]}


# ---------------------------------------------------------------- profit and loss
def profit_and_loss(session: Session, months: int = 6, tz: str = "Asia/Karachi") -> list[dict]:
    """Per month: sales, cost of the goods sold, gross profit, and money paid to suppliers.

    Cost of goods sold uses each product's CURRENT cost price (updated by every confirmed bill).
    That is an approximation: we do not track which batch each unit came from. Good enough for a
    small shop's monthly view; noted in docs/bill_eval.md.
    """
    rows = session.execute(
        text(
            f"""
            WITH sold AS (
                SELECT date_trunc('month', s.sold_at AT TIME ZONE '{tz}')::date AS month,
                       SUM(si.qty * si.unit_price) AS revenue,
                       SUM(si.qty * p.cost_price) AS cogs
                FROM sales s
                JOIN sale_items si ON si.business_id = s.business_id AND si.sale_id = s.id
                JOIN products p ON p.business_id = si.business_id AND p.id = si.product_id
                GROUP BY 1
            ), bought AS (
                SELECT date_trunc('month', bill_date)::date AS month, SUM(total) AS purchases
                FROM bills WHERE status = 'confirmed' GROUP BY 1
            )
            SELECT COALESCE(sold.month, bought.month) AS month, COALESCE(revenue, 0) AS revenue,
                   COALESCE(cogs, 0) AS cogs, COALESCE(purchases, 0) AS purchases
            FROM sold FULL JOIN bought ON bought.month = sold.month
            ORDER BY 1 DESC LIMIT :n
            """
        ),
        {"n": months},
    ).all()
    out = []
    for r in reversed(rows):
        revenue, cogs = float(r.revenue), float(r.cogs)
        profit = revenue - cogs
        out.append(
            {
                "month": r.month.strftime("%Y-%m"),
                "revenue": round(revenue),
                "cost_of_goods_sold": round(cogs),
                "gross_profit": round(profit),
                "gross_margin": round(profit / revenue, 3) if revenue else None,
                "paid_to_suppliers": round(float(r.purchases)),
            }
        )
    return out


def _json(value) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)
