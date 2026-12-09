"""Test data for catalogue import (Day 2): 10 handwritten-style price-list photos and 12 messy spreadsheets.

    python -m seed.import_samples      # writes data/imports/ (images, sheets, ground_truth.json)

Price lists look like what a shop owner writes on a page and photographs:
  - handwriting-style fonts (Windows: Ink Free, Segoe Print, Segoe Script, MV Boli, Comic Sans),
    lined paper, a red margin;
  - informal writing: "Lawn suit ...... 4500/-", "Rs 450", "doodh 1 ltr = 290", Roman Urdu names;
  - layouts: one column, two columns, a ruled table;
  - one list has a CROSSED-OUT line (the owner stopped selling it): it must NOT be imported;
  - one problem per photo: tilted, blurry, shadow, noisy, faded, or tilted + blurry.

Spreadsheets have the column names real shops use (Urdu/Roman Urdu, "Rate" vs "Purchase Rate",
"Opening Stock", "Article No."), extra columns that must be ignored, and sometimes a title row above
the header. Each comes with the correct column mapping, to score the AI against the rule-based mapping.

Fonts are taken from Windows; on other systems a default font is used (the committed images are what
the evaluation reads, so CI never needs these fonts).
"""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "imports"
FONTS = ["Inkfree.ttf", "segoepr.ttf", "segoesc.ttf", "mvboli.ttf", "comic.ttf"]
INK = [(20, 30, 110), (25, 25, 30), (10, 60, 120)]  # blue and black pens

# (name as written, price) per shop type. Written the way owners write: short, mixed spelling.
LISTS = {
    "boutique": [
        ("Lawn 3pc printed", 4500),
        ("Lawn 2pc shirt+dupatta", 3200),
        ("Chiffon formal (emb)", 12500),
        ("Cotton kurta", 2200),
        ("Khaddar 3 pc suit", 4800),
        ("Chiffon dupatta", 1000),
        ("Cigarette pants black", 1450),
        ("Kids frock 3-5y", 1950),
        ("Woollen shawl", 3500),
        ("Silk stole", 1600),
        ("Chikankari kurta", 3900),
        ("Velvet shawl", 6800),
        ("Linen 2pc", 3700),
        ("Organza dupatta", 2400),
    ],
    "mobile": [
        ("Infinix Hot 50 8/128", 37999),
        ("Tecno Spark 30", 41500),
        ("Redmi 14C 4/128", 31999),
        ("Samsung A16", 52999),
        ("Back cover (any)", 700),
        ("Tempered glass", 450),
        ("Charger 33W type C", 1800),
        ("Data cable type-C", 450),
        ("Earbuds", 2500),
        ("Power bank 10000", 3200),
        ("Car charger", 900),
        ("Memory card 64GB", 1500),
        ("Handsfree", 350),
        ("Ring light", 1200),
    ],
    "bakery_grocery": [
        ("Double roti bari", 220),
        ("Anday (darjan)", 420),
        ("Doodh 1 ltr", 290),
        ("Cake rusk", 380),
        ("Chicken patty", 120),
        ("Cake 1 pound", 1600),
        ("Chai patti 450g", 1350),
        ("Cheeni 1kg", 165),
        ("Cooking oil 1 ltr", 560),
        ("Coke 1.5 ltr", 200),
        ("Pani bottle 1.5", 110),
        ("Chips", 100),
        ("Bun", 60),
        ("Biscuit pack", 80),
        ("Dahi 1kg", 340),
        ("Sewaiyan", 150),
    ],
}

# (file, shop type, layout, problem, font index)
PHOTOS = [
    ("PL-01", "boutique", "dots", "clean", 0),
    ("PL-02", "boutique", "two_columns", "tilted", 1),
    ("PL-03", "boutique", "table", "shadow", 3),
    ("PL-04", "mobile", "dots", "blurry", 4),
    ("PL-05", "mobile", "dash", "noisy", 0),
    ("PL-06", "mobile", "table", "faded", 2),
    ("PL-07", "bakery_grocery", "equals", "tilted+blurry", 1),
    ("PL-08", "bakery_grocery", "dots", "clean", 3),
    ("PL-09", "bakery_grocery", "two_columns", "shadow", 4),
    ("PL-10", "bakery_grocery", "dash", "noisy", 0),
]
CROSSED_OUT = {"PL-05"}  # one line struck through: not for sale any more


def _font(index: int, size: int) -> ImageFont.ImageFont:
    for name in [FONTS[index % len(FONTS)], *FONTS]:
        path = Path("C:/Windows/Fonts") / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def _price_text(rng: random.Random, price: int) -> str:
    style = rng.choice(["{p}/-", "Rs {p}", "{p}", "Rs.{p}/-", "{p} rs"])
    p = f"{price:,}" if price >= 1000 and rng.random() < 0.5 else str(price)
    return style.format(p=p)


def render_price_list(code: str, shop_type: str, layout: str, problem: str, font_i: int, rng: random.Random):
    items = rng.sample(LISTS[shop_type], k=rng.randint(9, 13))
    width, line_h = 1000, 62
    rows = len(items) if layout != "two_columns" else (len(items) + 1) // 2
    height = 230 + rows * line_h + 80
    page = Image.new("RGB", (width, height), (250, 246, 232))
    draw = ImageDraw.Draw(page)
    for y in range(150, height - 20, line_h):  # ruled paper
        draw.line([(0, y + 48), (width, y + 48)], fill=(170, 195, 225), width=2)
    draw.line([(80, 0), (80, height)], fill=(225, 140, 140), width=3)  # margin
    ink = INK[font_i % len(INK)]
    title_font, font = _font(font_i, 46), _font(font_i, 34)
    title = {
        "boutique": "Rate List - Suits",
        "mobile": "Mobile + Accessories RATES",
        "bakery_grocery": "Rate list",
    }
    draw.text((110, 50), title[shop_type], font=title_font, fill=ink)

    truth, crossed = [], None
    if code in CROSSED_OUT:
        crossed = rng.randrange(len(items))
    positions = []
    for i, (name, price) in enumerate(items):
        if layout == "two_columns":
            col, row = divmod(i, rows)
            x, y = 110 + col * 450, 150 + row * line_h
        else:
            x, y = 110, 150 + i * line_h
        positions.append((x, y))
        price_s = _price_text(rng, price)
        if layout == "dots":
            text = f"{name} {'.' * rng.randint(4, 10)} {price_s}"
        elif layout == "dash":
            text = f"{name} - {price_s}"
        elif layout == "equals":
            text = f"{name} = {price_s}"
        elif layout == "two_columns":
            text = f"{name}  {price_s}"
            font = _font(font_i, 28)
        else:  # table
            text = None
            draw.text((x, y), name, font=font, fill=ink)
            draw.text((700, y), price_s, font=font, fill=ink)
        if text:
            draw.text((x + rng.randint(-6, 6), y + rng.randint(-3, 3)), text, font=font, fill=ink)
        if i == crossed:
            end = x + int(draw.textlength(text or name, font=font))
            draw.line([(x - 5, y + 22), (end + 5, y + 16)], fill=ink, width=4)
        else:
            truth.append({"name": name, "price": price})
    if layout == "table":
        draw.text((110, 112), "Item", font=_font(font_i, 30), fill=ink)
        draw.text((700, 112), "Rate", font=_font(font_i, 30), fill=ink)
        draw.line([(670, 110), (670, height - 40)], fill=ink, width=2)

    img = page
    if "tilted" in problem:
        img = img.rotate(rng.choice([-1, 1]) * rng.uniform(4, 8), expand=True, fillcolor=(90, 80, 70))
    if "blurry" in problem:
        img = img.filter(ImageFilter.GaussianBlur(1.6))
    if problem == "shadow":
        shade = Image.linear_gradient("L").rotate(90).resize(img.size)
        img = Image.composite(img, ImageEnhance.Brightness(img).enhance(0.45), shade)
    if problem == "noisy":
        noise = Image.effect_noise(img.size, 40).convert("RGB")
        img = Image.blend(img, noise, 0.18)
    if problem == "faded":
        img = ImageEnhance.Contrast(img).enhance(0.45)
        img = ImageEnhance.Brightness(img).enhance(1.15)
    return img.convert("RGB"), truth, (items[crossed][0] if crossed is not None else None)


# ---------------------------------------------------------------- spreadsheets
# For each of our fields, names shop owners use (some only the AI should understand).
HEADERS = {
    "name": ["Item", "Product Name", "Naam", "Item Description", "Article", "Cheez ka naam", "Description"],
    "price": ["Price", "Sale Rate", "Qeemat", "MRP", "Retail (Rs)", "Selling", "Qeemat-e-farokht", "Rate"],
    "cost": ["Cost", "Purchase Rate", "Khareed", "Buying Price", "Cost (Rs)", "Wholesale"],
    "stock": ["Stock", "Qty", "Opening Stock", "Maal", "Pcs in shop", "Balance"],
    "sku": ["SKU", "Code", "Barcode", "Article No.", "Item Code"],
    "category": ["Category", "Type", "Kism", "Group"],
}
EXTRA = ["Supplier", "Remarks", "Discount %", "Last Updated", "Rack No", "GST"]


def make_sheets(rng: random.Random) -> list[dict]:
    sheets = []
    pool = [(n, p) for items in LISTS.values() for n, p in items]
    for k in range(12):
        fields = ["name", "price"] + rng.sample(["cost", "stock", "sku", "category"], k=rng.randint(1, 4))
        headers = {f: rng.choice(HEADERS[f]) for f in fields}
        if k in (3, 9):  # the tricky one: "Rate" is the sale price, next to "Purchase Rate"
            headers["price"], headers["cost"] = "Rate", "Purchase Rate"
            if "cost" not in fields:
                fields.append("cost")
        extras = rng.sample(EXTRA, k=rng.randint(0, 2))
        columns = [headers[f] for f in fields] + extras
        rng.shuffle(columns)
        rows = []
        for name, price in rng.sample(pool, k=rng.randint(5, 9)):
            values = {
                "name": name,
                "price": f"{price:,}" if rng.random() < 0.3 else str(price),
                "cost": str(round(price * rng.uniform(0.55, 0.85))),
                "stock": str(rng.randint(0, 40)),
                "sku": f"A{rng.randint(100, 999)}",
                "category": rng.choice(["general", "summer", "accessory", "daily"]),
            }
            by_header = {headers[f]: values[f] for f in fields}
            extra_vals = {
                "Supplier": rng.choice(["Lahore Traders", "Karachi Wholesale", "-"]),
                "Remarks": rng.choice(["", "new", "fast selling"]),
                "Discount %": str(rng.choice([0, 5, 10])),
                "Last Updated": f"0{rng.randint(1, 9)}-11-2026",
                "Rack No": f"R{rng.randint(1, 9)}",
                "GST": "17%",
            }
            rows.append([by_header.get(c, extra_vals.get(c, "")) for c in columns])
        title_row = k % 4 == 1  # some sheets start with a title line, the header is below it
        fmt = "xlsx" if k % 3 == 0 else "csv"
        sheets.append(
            {
                "file": f"data/imports/sheets/sheet-{k + 1:02d}.{fmt}",
                "columns": columns,
                "rows": rows,
                "title_row": title_row,
                "mapping": {f: headers[f] for f in fields},
            }
        )
    return sheets


def _write_sheet(sheet: dict) -> None:
    path = ROOT / sheet["file"]
    path.parent.mkdir(parents=True, exist_ok=True)
    table = ([["Stock list - Nov 2026"]] if sheet["title_row"] else []) + [sheet["columns"]] + sheet["rows"]
    if path.suffix == ".csv":
        with path.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(table)
    else:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        for r in table:
            ws.append([int(v) if v.isdigit() else v for v in r])
        wb.save(path)


def main(seed: int = 42) -> None:
    rng = random.Random(seed)
    (OUT / "price_lists").mkdir(parents=True, exist_ok=True)
    lists = []
    for code, shop_type, layout, problem, font_i in PHOTOS:
        img, items, crossed = render_price_list(code, shop_type, layout, problem, font_i, rng)
        file = f"data/imports/price_lists/{code}.jpg"
        img.save(ROOT / file, quality=85)
        lists.append(
            {
                "file": file,
                "shop_type": shop_type,
                "layout": layout,
                "problem": problem,
                "crossed_out": crossed,
                "items": items,
            }
        )
    sheets = make_sheets(rng)
    for s in sheets:
        _write_sheet(s)
    truth = {"price_lists": lists, "sheets": [{k: v for k, v in s.items() if k != "rows"} for s in sheets]}
    (OUT / "ground_truth.json").write_text(
        json.dumps(truth, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    n_items = sum(len(x["items"]) for x in lists)
    print(f"wrote {len(lists)} price-list photos ({n_items} items) and {len(sheets)} spreadsheets to {OUT}")


if __name__ == "__main__":
    main()
