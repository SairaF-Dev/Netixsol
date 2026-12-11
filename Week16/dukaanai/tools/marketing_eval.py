"""Marketing writer check on the 3 demo shops: 30 drafts written by the real AI.

    python -m tools.marketing_eval            # print the report (needs GEMINI_API_KEY + demo data)
    python -m tools.marketing_eval --write    # also write docs/marketing_eval.md

Per shop: a WhatsApp broadcast for each of the 5 customer groups, 2 Instagram captions and 1
description from a product photo (products with photos), and 2 festival campaigns.

Measured:
  - passed the fact check on the first try / after the one retry
  - drafts still failing after the retry: shown to the owner as "not safe to use" (never as checked)
  - hallucinated facts shown as checked: must be 0. Every "checked" draft is checked AGAIN here
    independently of the app: prices it mentions must match the database price of a featured
    product, and its percentage must be the allowed discount.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from sqlalchemy import create_engine, text

from app import marketing
from app.config import get_settings
from app.db import SessionLocal
from app.formatting import group
from app.segments import SEGMENTS
from seed.catalog import SHOPS

DOC = Path(__file__).resolve().parent.parent / "docs" / "marketing_eval.md"
PRICE = re.compile(r"Rs\.?\s*(\d{1,3}(?:,\d{2,3})+|\d+)")
PCT = re.compile(r"(\d+)\s*%")


def jobs(session) -> list[tuple[str, dict]]:
    photos = session.execute(
        text("SELECT id FROM products WHERE is_active AND image_path IS NOT NULL ORDER BY sku LIMIT 3")
    ).scalars()
    photos = [str(p) for p in photos]
    out = [("broadcast", {"segment": s}) for s in SEGMENTS]
    out += [("caption", {"product_id": p}) for p in photos[:2]]
    out += [("description", {"product_id": photos[2], "language": "english"})]
    out += [("campaign", {"occasion": "eid_ul_fitr"}), ("campaign", {"occasion": "wedding_season"})]
    return out


def independent_check(result, session) -> list[str]:
    """Re-check a 'checked' draft against the database, without using app/marketing.check()."""
    problems = []
    text_all = " ".join(p["text"] for p in result.pieces)
    real = {}
    for p in result.facts["products"]:
        price = session.execute(
            text("SELECT sale_price FROM products WHERE id = :i"), {"i": p["product_id"]}
        ).scalar()
        real[p["name"]] = group(price)
    for m in PRICE.findall(text_all):
        if group(int(m.replace(",", ""))) not in real.values():
            problems.append(f"price Rs {m} is no featured product's price")
    # each product name followed (within its sentence part) by a price: must be its own price
    for name, price in real.items():
        for hit in re.finditer(re.escape(name), text_all):
            near = PRICE.search(text_all[hit.end() : hit.end() + 25])
            if near and group(int(near.group(1).replace(",", ""))) != price:
                problems.append(f"{name} shown at Rs {near.group(1)}, really Rs {price}")
    for m in PCT.findall(text_all):
        if int(m) != result.facts["discount_pct"]:
            problems.append(f"{m}% is not the allowed discount ({result.facts['discount_pct']}%)")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    admin = create_engine(get_settings().admin_database_url)
    rows = []
    for spec in SHOPS:
        with admin.connect() as conn:
            bid = str(
                conn.execute(
                    text(
                        "SELECT m.business_id FROM memberships m JOIN users u ON u.id = m.user_id "
                        "WHERE u.email = :e"
                    ),
                    {"e": spec.owner_email},
                ).scalar()
            )
        with SessionLocal() as session:
            session.info["business_id"] = bid
            for kind, kw in jobs(session):
                try:
                    r = marketing.generate(session, bid, kind, **kw)
                    again = independent_check(r, session) if r.safe else []
                    row = {"shop": spec.name, "kind": kind, "what": kw, "r": r, "again": again, "error": ""}
                except Exception as exc:  # AI busy etc.: counted, not hidden
                    row = {
                        "shop": spec.name,
                        "kind": kind,
                        "what": kw,
                        "r": None,
                        "again": [],
                        "error": str(exc)[:120],
                    }
                rows.append(row)
                r = row["r"]
                status = "ERROR" if r is None else ("ok" if r.safe else "UNSAFE")
                tries = r.attempts if r else "-"
                print(f"{status:6} {spec.name[:18]:18} {kind:11} attempts={tries} {row['again']}")
            session.rollback()
    report = render(rows)
    print(report.split("## Every draft")[0])
    if args.write:
        DOC.write_text(report, encoding="utf-8")
        print(f"wrote {DOC}")


def render(rows) -> str:
    done = [x for x in rows if x["r"] is not None]
    first = sum(1 for x in done if x["r"].safe and x["r"].attempts == 1)
    retry = sum(1 for x in done if x["r"].safe and x["r"].attempts == 2)
    unsafe = sum(1 for x in done if not x["r"].safe)
    leaked = sum(1 for x in done if x["r"].safe and x["again"])
    errors = len(rows) - len(done)
    lines = [
        "# Marketing writer evaluation",
        "",
        "Generated by `python -m tools.marketing_eval --write` on the 3 demo shops.",
        f"Models: `{get_settings().llm_fast_model}` (text), `{get_settings().llm_vision_model}` (photos).",
        "How drafts are kept to real facts: [app/marketing.py](../app/marketing.py).",
        "",
        "## Results",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Drafts written | {len(done)} of {len(rows)} ({errors} AI errors) |",
        f"| Passed the fact check on the first try | {first} |",
        f"| Passed after the one retry | {retry} |",
        f'| Still failing: shown as "not safe to use" | {unsafe} |',
        f"| **Wrong facts shown as checked** (independent re-check vs database) | **{leaked}** |",
        "",
        "The independent re-check reads each checked draft again without the app's checker: every",
        '"Rs ..." must be the database price of a featured product, every percentage the allowed discount.',
        "",
        "Checker history (earlier runs of this evaluation): one run had a draft that passed the app's",
        "check but failed the re-check, because the app allowed any number found anywhere in the facts",
        'after "Rs" (a group size or a date would have passed). The app now also requires every "Rs"',
        "amount to be a featured product's price, and the price next to a product's name to be that",
        'product\'s own price. A later run showed a false alarm in that new rule (it cut "Rs 1,800" to',
        '"Rs 1"); fixed, with a test for the exact text.',
        "",
        "## Every draft",
        "",
        "| Shop | Kind | Result | First piece |",
        "|---|---|---|---|",
    ]
    for x in rows:
        r = x["r"]
        if r is None:
            lines.append(f"| {x['shop']} | {x['kind']} | AI error | {x['error']} |")
            continue
        what = x["what"].get("segment") or x["what"].get("occasion") or ""
        status = "checked" if r.safe else "not safe: " + "; ".join(r.problems)
        if r.safe and r.attempts == 2:
            status += " (after retry)"
        if x["again"]:
            status += " **RE-CHECK FAILED: " + "; ".join(x["again"]) + "**"
        first_piece = (r.pieces[0]["text"] if r.pieces else "").replace("|", "/").replace("\n", " ")[:160]
        lines.append(f"| {x['shop']} | {x['kind']} {what} | {status} | {first_piece} |")
    flagged = [x for x in done if x["again"]]
    if flagged:
        lines += ["", "## Drafts the re-check flagged (full text)", ""]
        for x in flagged:
            lines += [f"**{x['shop']}, {x['kind']}**: {'; '.join(x['again'])}", ""]
            lines += [f"> [{p['label']}] {p['text']}".replace("\n", " ") for p in x["r"].pieces] + [""]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
