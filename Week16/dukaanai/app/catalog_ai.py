"""Smart catalogue import (Day 2): any spreadsheet or a photo of a price list -> products.

Two ways in, one review step:
  spreadsheet (CSV or Excel)  read_table() finds the header row; the AI says which column is the
                              name, price, cost, stock, SKU, category (ai_mapping). The rule-based
                              synonyms (rule_mapping, the Day 1 importer) are the baseline and the fallback.
  price-list photo            the vision model reads "name ..... price" lines (read_price_list),
                              skipping lines that are crossed out.
Then plain Python (no AI):
  check_drafts()              price present and > 0, cost not above price, the same product twice in the
                              file, or a product the shop ALREADY has (similar name) -> skip or update price.
  save_import()               only the rows the owner kept are added (or their price updated).

The AI only reads; it never adds a product. The owner sees every row before saving.
"""

from __future__ import annotations

import csv
import difflib
import io
import re
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.catalog_import import COLUMN_SYNONYMS, _normalise
from app.config import get_settings
from app.formatting import rs
from app.llm import LLMError, ask_json, image_part

FIELDS = ["name", "price", "cost", "stock", "sku", "category"]
MAX_ROWS = 2000
MAX_BYTES = 2_000_000
SAME_PRODUCT = 0.9  # letter similarity at which two names are the same product (if their numbers match)


# ---------------------------------------------------------------- reading files
def read_table(raw: bytes, filename: str) -> tuple[list[str], list[list[str]]]:
    """(header, rows) from a CSV or Excel file. The header is the first row with 2+ text cells,
    so a title line above it ("Stock list - Nov 2026") is skipped."""
    if len(raw) > MAX_BYTES:
        raise ValueError("The file is bigger than 2 MB. Please split it.")
    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        try:
            ws = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).active
        except Exception as exc:
            raise ValueError("This Excel file could not be opened") from exc
        table = [["" if v is None else str(v).strip() for v in row] for row in ws.iter_rows(values_only=True)]
    else:
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = raw.decode("cp1252", errors="replace")
        table = [[c.strip() for c in row] for row in csv.reader(io.StringIO(content))]
    table = [r for r in table if any(r)]
    for i, row in enumerate(table[:6]):
        texts = [c for c in row if c and not re.fullmatch(r"[\d.,%\s-]+", c)]
        if len(texts) >= 2:
            header = row
            width = len(header)
            rows = [(r + [""] * width)[:width] for r in table[i + 1 : i + 1 + MAX_ROWS]]
            return header, rows
    raise ValueError("No header row found: the file needs column names such as Name and Price")


# ---------------------------------------------------------------- column mapping
class ColumnMapping(BaseModel):
    """For each of our fields: the column header EXACTLY as given, or null if there is none."""

    name: str | None = Field(None, description="column with the product name")
    price: str | None = Field(None, description="column with the SALE price the customer pays")
    cost: str | None = Field(None, description="column with the purchase / cost price, if any")
    stock: str | None = Field(None, description="column with the quantity in stock, if any")
    sku: str | None = Field(None, description="column with a product code / SKU / barcode, if any")
    category: str | None = Field(None, description="column with a category / type, if any")


MAPPING_PROMPT = """A small shop in Pakistan uploaded a product list. Match its columns to our fields.
Column names may be English, Urdu or Roman Urdu (e.g. "qeemat" = price, "khareed" = purchase cost,
"maal" = stock, "naam" = name). If there is both a sale rate and a purchase rate, price = the sale one.
Ignore columns that are none of our fields (supplier, remarks, discount, tax, dates, rack ...).
Use each column at most once, and copy the header text exactly.

Columns: {headers}
First rows:
{rows}
"""


def rule_mapping(headers: list[str]) -> dict[str, str]:
    """The Day 1 rules: known synonyms only (baseline)."""
    out: dict[str, str] = {}
    for ours, words in COLUMN_SYNONYMS.items():
        for h in headers:
            if _normalise(h) in words and h not in out.values():
                out[ours] = h
                break
    return out


def ai_mapping(headers: list[str], rows: list[list[str]], **log) -> dict[str, str]:
    sample = "\n".join(" | ".join(r) for r in rows[:3])
    answer, _ = ask_json(
        ColumnMapping,
        [MAPPING_PROMPT.format(headers=" | ".join(headers), rows=sample)],
        feature="import_columns",
        model=get_settings().llm_fast_model,
        **log,
    )
    out, used = {}, set()
    for f in FIELDS:
        col = getattr(answer, f)
        if col in headers and col not in used:  # a made-up or repeated column is ignored
            out[f] = col
            used.add(col)
    return out


def map_columns(headers: list[str], rows: list[list[str]], **log) -> tuple[dict[str, str], str]:
    """AI mapping if it finds name and price; otherwise the rules. Returns (mapping, method)."""
    try:
        mapping = ai_mapping(headers, rows, **log)
        if "name" in mapping and "price" in mapping:
            return mapping, "ai"
    except LLMError:
        pass
    return rule_mapping(headers), "rules"


# ---------------------------------------------------------------- price-list photos
class PriceListItem(BaseModel):
    name: str = Field(description="product name exactly as written")
    price: float | None = Field(None, description="price in rupees as a plain number, or null if none")


class PriceList(BaseModel):
    items: list[PriceListItem]
    crossed_out: list[str] = Field(default_factory=list, description="names on lines that are struck through")


PHOTO_PROMPT = """This is a photo of a handwritten or printed price list (rate list) from a small shop in
Pakistan. List every product with its price. Copy names as written (Roman Urdu is fine, do not translate).
Prices may look like "450/-", "Rs 450", "Rs.1,250/-" or "450 rs": return 450 or 1250.
A line that is crossed out (struck through) is no longer sold: put its name in crossed_out, not in items.
Do not include the title or column headings."""


def read_price_list(
    image: bytes, mime_type: str = "image/jpeg", model: str | None = None, **log
) -> PriceList:
    parts = [image_part(image, mime_type), PHOTO_PROMPT]
    answer, _ = ask_json(PriceList, parts, feature="import_photo", model=model, **log)
    return answer


# ---------------------------------------------------------------- drafts and checks
def _money(value) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    cleaned = re.sub(r"(?i)rs\.?|pkr|/-|,|\s", "", str(value))
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        return None
    return number if number >= 0 else None


def _int(value) -> int | None:
    m = _money(value)
    return int(m) if m is not None else None


def rows_to_drafts(headers: list[str], rows: list[list[str]], mapping: dict[str, str]) -> list[dict]:
    idx = {f: headers.index(col) for f, col in mapping.items()}

    def get(row, f):
        return row[idx[f]].strip() if f in idx and idx[f] < len(row) else ""

    drafts = []
    for row in rows:
        if not get(row, "name") and not get(row, "price"):
            continue
        drafts.append(
            {
                "name": " ".join(get(row, "name").split()),
                "price": _money(get(row, "price")),
                "cost": _money(get(row, "cost")),
                "stock": _int(get(row, "stock")) or 0,
                "sku": get(row, "sku") or None,
                "category": get(row, "category") or "general",
            }
        )
    return drafts


def price_list_drafts(pl: PriceList) -> list[dict]:
    return [
        {
            "name": " ".join(i.name.split()),
            "price": _money(i.price),
            "cost": None,
            "stock": 0,
            "sku": None,
            "category": "general",
        }
        for i in pl.items
    ]


def _key(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())


def same_product(a: str, b: str) -> bool:
    """A spelling slip ("Chiffon Dupata" / "Chiffon Dupatta") is the same product; a different number
    ("Samsung A15" / "Samsung A25", "3pc" / "2pc") or a different word ("Plain" / "Printed") is not."""
    ka, kb = _key(a), _key(b)
    if ka == kb:
        return True
    if re.findall(r"\d+", ka) != re.findall(r"\d+", kb):
        return False
    return difflib.SequenceMatcher(None, ka, kb).ratio() >= SAME_PRODUCT


def check_drafts(drafts: list[dict], existing: list[dict]) -> list[dict]:
    """Adds `problems` (what the owner should know) and a suggested `action` to every draft:
    add, skip, or update (= update the price of the existing product `match_id`)."""
    seen: dict[str, int] = {}
    for i, d in enumerate(drafts):
        problems, action, match = [], "add", None
        if not d["name"]:
            problems.append("No name")
        if d["price"] is None or d["price"] <= 0:
            problems.append("No price")
        if d["cost"] is not None and d["price"] and d["cost"] > d["price"]:
            problems.append("Cost is higher than the price")
        if d["cost"] is None and not problems:
            problems.append("No cost price yet: profit shows once you add it")
        key = _key(d["name"])
        if key in seen:
            problems.append(f"Same name as row {seen[key] + 1} in this list")
            action = "skip"
        else:
            seen[key] = i
        if action == "add" and d["name"]:
            best = next((p for p in existing if same_product(d["name"], p["name"])), None)
            if best:
                match = best
                same_price = d["price"] is not None and Decimal(str(best["price"])) == d["price"]
                problems.append(
                    f'You already have "{best["name"]}" ({rs(best["price"])})'
                    + ("" if same_price else ": update its price?")
                )
                action = "skip" if same_price or d["price"] is None else "update"
        if any(p in ("No name", "No price") for p in problems):
            action = "skip"
        d.update({"problems": problems, "action": action, "match_id": match["id"] if match else None})
    return drafts


# ---------------------------------------------------------------- database
def existing_products(session: Session) -> list[dict]:
    rows = session.execute(text("SELECT id, name, sale_price::float AS price FROM products WHERE is_active"))
    return [{"id": str(r.id), "name": r.name, "price": r.price} for r in rows]


class ImportRow(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    price: Decimal = Field(gt=0)
    cost: Decimal | None = Field(None, ge=0)
    stock: int = Field(0, ge=0)
    sku: str | None = Field(None, max_length=60)
    category: str = Field("general", max_length=60)
    action: str = Field("add", pattern="^(add|update|skip)$")
    match_id: str | None = None


def save_import(session: Session, business_id, shop_name: str, rows: list[ImportRow]) -> dict:
    """Add (or update the price of) the rows the owner kept. RLS keeps everything in this shop."""
    skus = {r[0] for r in session.execute(text("SELECT sku FROM products"))}
    names = {_key(r[0]) for r in session.execute(text("SELECT name FROM products"))}
    ids = {r[0] for r in session.execute(text("SELECT id::text FROM products"))}
    prefix = "".join(w[0] for w in re.findall(r"[A-Za-z]+", shop_name))[:3].upper() or "SKU"
    counter = len(skus)
    added = updated = skipped = 0
    for row in rows:
        if row.action == "skip":
            skipped += 1
            continue
        if row.action == "update":
            if row.match_id not in ids:
                skipped += 1
                continue
            session.execute(
                text("UPDATE products SET sale_price = :p WHERE id = CAST(:id AS uuid)"),
                {"p": row.price, "id": row.match_id},
            )
            updated += 1
            continue
        if _key(row.name) in names:  # never create a second product with the same name
            skipped += 1
            continue
        sku = row.sku if row.sku and row.sku not in skus else None
        while sku is None or sku in skus:
            counter += 1
            sku = f"{prefix}-{counter:03d}"
        session.execute(
            text(
                "INSERT INTO products (business_id, sku, name, category, cost_price, sale_price, stock_qty) "
                "VALUES (:b, :sku, :n, :c, :cost, :p, :s)"
            ),
            {
                "b": str(business_id),
                "sku": sku,
                "n": row.name,
                "c": row.category or "general",
                "cost": row.cost if row.cost is not None else 0,
                "p": row.price,
                "s": row.stock,
            },
        )
        skus.add(sku)
        names.add(_key(row.name))
        added += 1
    return {"added": added, "updated": updated, "skipped": skipped}
