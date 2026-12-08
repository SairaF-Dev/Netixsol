"""Draw each synthetic supplier bill as an image, like a phone photo of a paper bill.

Day 2 reads these images with a vision model and compares what it reads with
data/bills/ground_truth.json (the true values), to measure extraction accuracy.

Each bill gets one "degradation" so the test is realistic:
  clean, rotated (photo taken at an angle), blurry (shaky hand), noisy (bad camera),
  dark (poor light), blurry+rotated.
"""

import json
import random
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from seed.generate import ShopData

PAPER = (250, 247, 238)
INK = (35, 35, 45)


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


def _money(rng: random.Random, value: int) -> str:
    return f"{value:,}" if rng.random() < 0.7 else str(value)


def render_bill(truth: dict, shop_name: str, shop_city: str) -> Image.Image:
    rng = random.Random(truth["bill_no"] + truth["shop"])
    width = 820
    height = 430 + 44 * len(truth["items"])
    img = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(img)
    x0 = 40 + rng.randint(-8, 8)

    draw.text((x0, 30), truth["supplier"], font=_font(34), fill=INK)
    draw.text((x0, 76), f"Wholesale supplier  |  Ph: {_fake_phone(rng)}", font=_font(18), fill=INK)
    draw.line((x0, 110, width - 40, 110), fill=INK, width=2)
    printed_date = date.fromisoformat(truth["date"]).strftime(truth["date_format"])
    draw.text((x0, 125), f"Bill No: {truth['bill_no']}", font=_font(22), fill=INK)
    draw.text((width - 300, 125), f"Date: {printed_date}", font=_font(22), fill=INK)
    draw.text((x0, 160), f"To: {shop_name}, {shop_city}", font=_font(22), fill=INK)

    cols = (x0, 470, 570, 680)  # item, qty, rate, amount
    y = 210
    for col, label in zip(cols, ("Item", "Qty", "Rate", "Amount"), strict=True):
        draw.text((col, y), label, font=_font(22), fill=INK)
    draw.line((x0, y + 32, width - 40, y + 32), fill=INK, width=1)
    y += 46
    for item in truth["items"]:
        draw.text((cols[0], y), item["description"], font=_font(21), fill=INK)
        draw.text((cols[1], y), str(item["qty"]), font=_font(21), fill=INK)
        draw.text((cols[2], y), _money(rng, item["unit_cost"]), font=_font(21), fill=INK)
        draw.text((cols[3], y), _money(rng, item["amount"]), font=_font(21), fill=INK)
        y += 44
    draw.line((x0, y + 4, width - 40, y + 4), fill=INK, width=2)
    draw.text((cols[2] - 60, y + 18), f"TOTAL  Rs. {truth['printed_total']:,}", font=_font(26), fill=INK)
    draw.text((x0, y + 80), "Goods once sold will not be taken back.  Thank you!", font=_font(17), fill=INK)
    return _degrade(img, truth["degradation"], rng)


def _fake_phone(rng: random.Random) -> str:
    return f"0399-{rng.randint(1000000, 9999999)}"


def _degrade(img: Image.Image, kind: str, rng: random.Random) -> Image.Image:
    if "rotated" in kind:
        img = img.rotate(rng.choice([-1, 1]) * rng.uniform(2, 6), expand=True, fillcolor=(120, 110, 100))
    if "blurry" in kind:
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(1.2, 2.0)))
    if kind == "noisy":
        noise = Image.effect_noise(img.size, 60).convert("RGB")
        img = Image.blend(img, noise, 0.18)
    if kind == "dark":
        img = ImageEnhance.Contrast(ImageEnhance.Brightness(img).enhance(0.55)).enhance(0.7)
    return img


def write_bill_images(shops: list[ShopData], out_dir: Path) -> Path:
    """Writes every bill image plus ground_truth.json; returns the ground-truth path."""
    truths = []
    for shop in shops:
        for truth in shop.bill_truth:
            path = out_dir.parent.parent / truth["file"]  # truth["file"] starts with data/bills/...
            path.parent.mkdir(parents=True, exist_ok=True)
            quality = 55 if "blurry" in truth["degradation"] else 72
            render_bill(truth, shop.spec.name, shop.spec.city).save(path, "JPEG", quality=quality)
            truths.append(truth)
    gt_path = out_dir / "ground_truth.json"
    gt_path.write_text(json.dumps(truths, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return gt_path
