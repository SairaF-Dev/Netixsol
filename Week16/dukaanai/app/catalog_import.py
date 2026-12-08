"""Getting a new shop's first products in fast: starter templates and a simple CSV upload.

(Day 2 adds the smart import: an LLM maps any column names, and price-list photos are read
by a vision model. This file is the simple, rule-based version used during onboarding.)
"""

import csv
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

# Common products per shop type, with typical Pakistani prices (PKR). The owner ticks the ones
# they sell and corrects the price/stock, which is much faster than typing products from zero.
STARTER_TEMPLATES: dict[str, list[dict]] = {
    "boutique": [
        {"name": "Lawn 3-Pc Printed Suit", "category": "lawn", "price": 4500, "cost": 2700},
        {"name": "Lawn 2-Pc Shirt + Dupatta", "category": "lawn", "price": 3200, "cost": 1900},
        {"name": "Embroidered Chiffon Formal", "category": "formal", "price": 12000, "cost": 6800},
        {"name": "Cotton Kurta", "category": "kurta", "price": 2200, "cost": 1200},
        {"name": "Khaddar 3-Pc Suit", "category": "winter", "price": 4800, "cost": 2900},
        {"name": "Chiffon Dupatta", "category": "dupatta", "price": 1000, "cost": 500},
        {"name": "Cotton Trouser", "category": "trouser", "price": 1200, "cost": 600},
        {"name": "Kids Frock", "category": "kids", "price": 2000, "cost": 1100},
        {"name": "Woollen Shawl", "category": "winter", "price": 3500, "cost": 2000},
        {"name": "Silk Stole", "category": "dupatta", "price": 1600, "cost": 800},
    ],
    "mobile": [
        {"name": "Android Phone (budget, 4/128)", "category": "phone", "price": 32000, "cost": 29800},
        {"name": "Android Phone (mid, 8/256)", "category": "phone", "price": 55000, "cost": 51000},
        {"name": "Back Cover", "category": "cover", "price": 700, "cost": 280},
        {"name": "Tempered Glass", "category": "glass", "price": 450, "cost": 140},
        {"name": "Fast Charger 33W (Type-C)", "category": "charger", "price": 1800, "cost": 900},
        {"name": "Type-C Cable 1m", "category": "cable", "price": 450, "cost": 160},
        {"name": "Wireless Earbuds", "category": "audio", "price": 2500, "cost": 1250},
        {"name": "Power Bank 10000mAh", "category": "powerbank", "price": 3200, "cost": 1750},
        {"name": "Car Charger", "category": "charger", "price": 900, "cost": 400},
        {"name": "Memory Card 64GB", "category": "accessory", "price": 1500, "cost": 900},
    ],
    "bakery_grocery": [
        {"name": "Bread Large", "category": "bread", "unit": "loaf", "price": 220, "cost": 165},
        {"name": "Eggs (1 dozen)", "category": "dairy_eggs", "unit": "dozen", "price": 420, "cost": 370},
        {"name": "Milk 1L Pack", "category": "dairy_eggs", "unit": "pack", "price": 290, "cost": 260},
        {"name": "Cake Rusk 400g", "category": "bakery_snack", "unit": "pack", "price": 380, "cost": 265},
        {"name": "Chicken Patty", "category": "bakery_snack", "price": 120, "cost": 70},
        {"name": "Birthday Cake 1 lb", "category": "cake", "price": 1600, "cost": 960},
        {"name": "Black Tea 450g", "category": "staples", "unit": "pack", "price": 1350, "cost": 1215},
        {"name": "Sugar 1kg", "category": "staples", "unit": "kg", "price": 165, "cost": 155},
        {"name": "Cooking Oil 1L", "category": "staples", "unit": "pack", "price": 560, "cost": 515},
        {"name": "Cola 1.5L", "category": "cold_drinks", "unit": "bottle", "price": 200, "cost": 170},
        {"name": "Mineral Water 1.5L", "category": "cold_drinks", "unit": "bottle", "price": 110, "cost": 80},
        {"name": "Masala Chips", "category": "snacks", "unit": "pack", "price": 100, "cost": 80},
    ],
    "other": [
        {"name": "Product 1", "category": "general", "price": 500, "cost": 300},
        {"name": "Product 2", "category": "general", "price": 1000, "cost": 600},
        {"name": "Product 3", "category": "general", "price": 1500, "cost": 900},
    ],
}

# Column names we understand, including common Urdu/Roman-Urdu words shop owners use.
COLUMN_SYNONYMS = {
    "name": ["name", "product", "product name", "item", "item name", "naam", "cheez"],
    "price": ["price", "sale price", "selling price", "rate", "qeemat", "keemat", "mrp", "retail price"],
    "cost": ["cost", "cost price", "purchase price", "buying price", "khareed", "khareed qeemat"],
    "stock": ["stock", "qty", "quantity", "stock qty", "in stock", "maal"],
    "sku": ["sku", "code", "item code", "product code", "barcode"],
    "category": ["category", "type", "kism"],
}
MAX_CSV_BYTES = 1_000_000
MAX_ROWS = 2000


@dataclass
class ParsedRow:
    name: str
    price: Decimal
    cost: Decimal
    stock: int
    sku: str | None = None
    category: str = "general"


@dataclass
class ParseResult:
    rows: list[ParsedRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # messages the owner sees
    columns: dict[str, str] = field(default_factory=dict)  # our field -> their column name


def _normalise(header: str) -> str:
    return re.sub(r"[^a-z ]", "", header.strip().lower().replace("_", " ")).strip()


def _money(text: str) -> Decimal:
    cleaned = re.sub(r"(?i)rs\.?|pkr|,|\s", "", text)  # "Rs. 1,250" -> "1250"
    value = Decimal(cleaned)
    if value < 0 or value != value.quantize(Decimal("0.01")):
        raise InvalidOperation
    return value


def parse_products_csv(raw: bytes) -> ParseResult:
    result = ParseResult()
    if len(raw) > MAX_CSV_BYTES:
        result.errors.append("The file is bigger than 1 MB. Please split it.")
        return result
    try:
        text = raw.decode("utf-8-sig")  # -sig: Excel adds an invisible marker at the start
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = reader.fieldnames or []
    for ours, words in COLUMN_SYNONYMS.items():
        for header in headers:
            if _normalise(header) in words:
                result.columns[ours] = header
                break
    missing = [c for c in ("name", "price") if c not in result.columns]
    if missing:
        result.errors.append(
            f"Could not find a column for: {', '.join(missing)}. "
            f"Your columns are: {', '.join(headers) or '(none)'}. Rename them, e.g. 'name' and 'price'."
        )
        return result

    seen_names: set[str] = set()
    for line_no, record in enumerate(reader, start=2):  # line 1 is the header
        if line_no - 1 > MAX_ROWS:
            result.errors.append(f"Only the first {MAX_ROWS} products were read.")
            break

        def get(field_name: str, record=record) -> str:
            column = result.columns.get(field_name)
            return (record.get(column) or "").strip() if column else ""

        name = get("name")
        if not name:
            if any((v or "").strip() for v in record.values()):
                result.errors.append(f"Line {line_no}: no product name, skipped.")
            continue
        if name.lower() in seen_names:
            result.errors.append(f"Line {line_no}: '{name}' appears twice in the file, skipped.")
            continue
        try:
            price = _money(get("price"))
            cost = _money(get("cost")) if get("cost") else (price * Decimal("0.7")).quantize(Decimal("1"))
            stock = int(Decimal(get("stock"))) if get("stock") else 0
        except (InvalidOperation, ValueError):
            result.errors.append(
                f"Line {line_no}: '{name}' has a price, cost or stock that is not a number, skipped."
            )
            continue
        seen_names.add(name.lower())
        result.rows.append(
            ParsedRow(
                name=name[:120],
                price=price,
                cost=cost,
                stock=stock,
                sku=get("sku")[:40] or None,
                category=get("category")[:40] or "general",
            )
        )
    if not result.rows and not result.errors:
        result.errors.append("The file has no products.")
    return result


def sample_csv(shop_type: str) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["name", "price", "cost", "stock", "category"])
    for item in STARTER_TEMPLATES.get(shop_type, STARTER_TEMPLATES["other"])[:5]:
        writer.writerow([item["name"], item["price"], item["cost"], 10, item["category"]])
    return out.getvalue()
