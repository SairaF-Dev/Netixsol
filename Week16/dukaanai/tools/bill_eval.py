"""Bill reading accuracy: Gemini on the 36 synthetic supplier bills vs their ground truth.

    python -m tools.bill_eval                      # use saved AI answers (calls Gemini only for missing ones)
    python -m tools.bill_eval --refresh            # call Gemini again for every bill
    python -m tools.bill_eval --write              # also write docs/bill_eval.md
    python -m tools.bill_eval --offline --write    # rebuild the report from saved answers, no API calls
    python -m tools.bill_eval --models gemini-3.5-flash gemini-3.5-flash-lite

Each AI answer is saved in data/bills/extractions/<model>/<bill_no>.json (with time and tokens),
so the report can be rebuilt without paying for the API again, and CI never calls Gemini.

What is scored (per bill: 4 header fields + 4 fields per line):
  header   supplier, bill number, date, printed total
  lines    description (as printed), quantity, unit cost, line amount
  product  which product each line is: AI choice vs fuzzy text match (baseline) vs both (app)
  checks   are the 3 bills with a wrong printed total caught, without false alarms?
"""

from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.bills import BillReading, check_bill, fuzzy_match, match_lines, parse_date, read_bill, resolve_date
from app.config import get_settings
from seed.generate import build_dataset

ROOT = Path(__file__).resolve().parent.parent
TRUTH = ROOT / "data" / "bills" / "ground_truth.json"
CACHE = ROOT / "data" / "bills" / "extractions"
DOC = ROOT / "docs" / "bill_eval.md"
TODAY = parse_date("2026-12-01")
SPACING = 13.0  # seconds between requests to one model (free tier: 5 per minute)


def _text(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("–", "-")).strip().lower()


def catalogues() -> dict[str, list[tuple[str, str]]]:
    """Each shop's own product list (the prompt only ever gets the bill's own shop)."""
    out = {}
    for shop in build_dataset(42):
        key = re.sub(r"[^a-z]+", "-", shop.spec.name.lower()).strip("-")
        out[key] = [(p["sku"], p["name"]) for p in shop.products]
    return out


def _catalogue_for(cats: dict, shop: str) -> list[tuple[str, str]]:
    # bill folders use short names ("haji-bakers" for "Haji Bakers & General Store")
    return next(v for k, v in cats.items() if k.startswith(shop))


def extract(models: list[str], refresh: bool) -> None:
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    cats = catalogues()
    jobs = []
    for model in models:
        folder = CACHE / model
        folder.mkdir(parents=True, exist_ok=True)
        for bill in truth:
            path = folder / f"{bill['bill_no']}.json"
            failed_before = path.exists() and json.loads(path.read_text(encoding="utf-8"))["error"]
            if refresh or not path.exists() or failed_before:
                jobs.append((model, bill, path))

    def run(job):
        model, bill, path = job
        image = (ROOT / bill["file"]).read_bytes()
        t0 = time.perf_counter()
        try:
            reading, info = read_bill(image, _catalogue_for(cats, bill["shop"]), model=model)
            record = {"reading": reading.model_dump(), "info": info, "error": None}
        except Exception as exc:  # keep going; a failed bill scores 0
            record = {
                "reading": None,
                "info": {"seconds": round(time.perf_counter() - t0, 1)},
                "error": str(exc),
            }
        path.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"  {model} {bill['bill_no']} {'ERROR ' + record['error'][:80] if record['error'] else 'ok'}")

    if jobs:
        # One worker per model, one request every SPACING seconds: the free tier allows 5 a minute per model.
        print(f"calling Gemini for {len(jobs)} bills (about {SPACING:.0f} s apart per model) ...")
        by_model: dict[str, list] = {}
        for job in jobs:
            by_model.setdefault(job[0], []).append(job)

        def worker(model_jobs):
            for job in model_jobs:
                t0 = time.perf_counter()
                run(job)
                time.sleep(max(0.0, SPACING - (time.perf_counter() - t0)))

        with ThreadPoolExecutor(max_workers=len(by_model)) as pool:
            list(pool.map(worker, by_model.values()))


def read_ok(model: str) -> set[str]:
    """Bill numbers this model actually read (no API error)."""
    return {
        f.stem for f in (CACHE / model).glob("*.json") if json.loads(f.read_text(encoding="utf-8"))["reading"]
    }


def score(model: str, only: set[str] | None = None, label: str | None = None) -> dict:
    """Accuracy over the bills the model read (failed API calls are counted separately).
    `only`: score just these bills (to compare two models on the same bills)."""
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    if only is not None:
        truth = [b for b in truth if b["bill_no"] in only]
    cats = catalogues()
    s = {
        k: [0, 0]
        for k in ("supplier", "bill_no", "date", "total", "description", "qty", "unit_cost", "amount")
    }
    lines_found = [0, 0]
    product = {"ai": [0, 0], "fuzzy": [0, 0], "app": [0, 0]}
    by_quality: dict[str, list[int]] = {}
    mismatch = {"tp": 0, "fp": 0, "fn": 0}
    perfect, seconds, tok_in, tok_out, errors = 0, [], [], [], 0

    def add(key, ok):
        s[key][0] += int(ok)
        s[key][1] += 1
        return int(ok)

    for bill in truth:
        rec = json.loads((CACHE / model / f"{bill['bill_no']}.json").read_text(encoding="utf-8"))
        catalogue = _catalogue_for(cats, bill["shop"])
        good = total = 0
        if rec["reading"] is None:
            errors += 1
            continue
        r = resolve_date(BillReading.model_validate(rec["reading"]))
        seconds.append(rec["info"].get("seconds", 0))
        tok_in.append(rec["info"].get("input_tokens", 0))
        tok_out.append(rec["info"].get("output_tokens", 0))

        good += add("supplier", _text(r.supplier) == _text(bill["supplier"]))
        good += add("bill_no", _text(r.bill_no) == _text(bill["bill_no"]))
        good += add("date", r.date == bill["date"])
        good += add(
            "total", r.printed_total is not None and abs(r.printed_total - bill["printed_total"]) <= 1
        )
        total += 4

        lines_found[0] += int(len(r.items) == len(bill["items"]))
        lines_found[1] += 1
        matches = match_lines(r, catalogue)
        for i, t in enumerate(bill["items"]):
            p = r.items[i] if i < len(r.items) else None
            good += add("description", p is not None and _text(p.description) == _text(t["description"]))
            good += add("qty", p is not None and p.qty == t["qty"])
            good += add("unit_cost", p is not None and abs(p.unit_cost - t["unit_cost"]) <= 1)
            good += add("amount", p is not None and p.amount is not None and abs(p.amount - t["amount"]) <= 1)
            total += 4
            ai_sku = p.product_sku if p is not None else None
            fz_sku = fuzzy_match(p.description, catalogue)[0] if p is not None else None
            app_sku = matches[i]["sku"] if i < len(matches) else None
            for k, sku in (("ai", ai_sku), ("fuzzy", fz_sku), ("app", app_sku)):
                product[k][0] += int(sku == t["product_sku"])
                product[k][1] += 1
        perfect += int(good == total and len(r.items) == len(bill["items"]))
        q = by_quality.setdefault(bill["degradation"], [0, 0])
        q[0] += good
        q[1] += total

        flagged = any(c["code"] == "total_mismatch" for c in check_bill(r, matches, TODAY))
        if flagged and bill["total_mismatch"]:
            mismatch["tp"] += 1
        elif flagged:
            mismatch["fp"] += 1
        elif bill["total_mismatch"]:
            mismatch["fn"] += 1

    fields_ok = sum(v[0] for v in s.values())
    fields_all = sum(v[1] for v in s.values())
    return {
        "model": label or model,
        "bills": len(truth),
        "read": len(truth) - errors,
        "errors": errors,
        "field_accuracy": fields_ok / fields_all,
        "fields": {k: v[0] / v[1] for k, v in s.items()},
        "line_count": lines_found[0] / max(lines_found[1], 1),
        "perfect_bills": perfect,
        "product": {k: v[0] / v[1] for k, v in product.items()},
        "by_quality": {k: v[0] / v[1] for k, v in sorted(by_quality.items())},
        "mismatch": mismatch,
        "seconds": sum(seconds) / max(len(seconds), 1),
        "tokens_in": sum(tok_in) / max(len(tok_in), 1),
        "tokens_out": sum(tok_out) / max(len(tok_out), 1),
    }


FIELD_NAMES = {
    "supplier": "Supplier name",
    "bill_no": "Bill number",
    "date": "Date (3 printed formats → YYYY-MM-DD)",
    "total": "Printed total",
    "description": "Line description (as printed)",
    "qty": "Line quantity",
    "unit_cost": "Line unit cost",
    "amount": "Line amount",
}


def to_markdown(results: list[dict]) -> str:
    names = [r["model"] for r in results]
    head = "| | " + " | ".join(f"`{n}`" for n in names) + " |"
    sep = "|---|" + "---:|" * len(names)
    L = [
        "# Bill reading: accuracy",
        "",
        "Generated by `python -m tools.bill_eval --write`. The numbers above the findings are rewritten on",
        f"every run. {results[0]['bills']} synthetic supplier bills (12 per shop; the brief asks for 30),",
        "each with one image problem: clean, rotated, blurry, noisy, dark, or blurry + rotated.",
        "Ground truth: `data/bills/ground_truth.json`. AI answers: `data/bills/extractions/<model>/`.",
        "",
        "## Field accuracy",
        "",
        head,
        sep,
        "| **All fields** | " + " | ".join(f"**{r['field_accuracy']:.1%}**" for r in results) + " |",
    ]
    for k, label in FIELD_NAMES.items():
        L.append(f"| {label} | " + " | ".join(f"{r['fields'][k]:.1%}" for r in results) + " |")
    L += [
        "| Right number of lines | " + " | ".join(f"{r['line_count']:.1%}" for r in results) + " |",
        "| Bills with every field right | "
        + " | ".join(f"{r['perfect_bills']} of {r['read']}" for r in results)
        + " |",
        "| Bills read (rest: API refused, see findings) | "
        + " | ".join(f"{r['read']} of {r['bills']}" for r in results)
        + " |",
        "",
        "## By image quality (all fields)",
        "",
        head,
        sep,
    ]
    for q in results[0]["by_quality"]:
        cells = [f"{r['by_quality'][q]:.1%}" if q in r["by_quality"] else "-" for r in results]
        L.append(f"| {q} | " + " | ".join(cells) + " |")
    L += [
        "",
        "## Matching lines to products",
        "",
        "Which product in the shop's catalogue is each bill line? Item names on bills are often shortened",
        '("Emb.", "T/Glass", "12pc") and cut at 34 characters.',
        "",
        head,
        sep,
        "| Fuzzy text match only (baseline) | "
        + " | ".join(f"{r['product']['fuzzy']:.1%}" for r in results)
        + " |",
        "| AI picks from the catalogue | " + " | ".join(f"{r['product']['ai']:.1%}" for r in results) + " |",
        "| **App: AI, fuzzy if AI gives none** | "
        + " | ".join(f"**{r['product']['app']:.1%}**" for r in results)
        + " |",
        "",
        "## Total validation",
        "",
        "3 bills have a printed total that does not match their lines (on purpose). Our check compares",
        "the lines with the printed total (`app/bills.py`, plain Python, no AI).",
        "",
        head,
        sep,
        "| Wrong totals caught | "
        + " | ".join(f"{r['mismatch']['tp']} of {r['mismatch']['tp'] + r['mismatch']['fn']}" for r in results)
        + " |",
        "| False alarms (correct bills flagged) | "
        + " | ".join(str(r["mismatch"]["fp"]) for r in results)
        + " |",
        "",
        "## Speed and size",
        "",
        head,
        sep,
        "| Seconds per bill (average) | " + " | ".join(f"{r['seconds']:.1f}" for r in results) + " |",
        "| Input tokens per bill | " + " | ".join(f"{r['tokens_in']:,.0f}" for r in results) + " |",
        "| Output tokens per bill | " + " | ".join(f"{r['tokens_out']:,.0f}" for r in results) + " |",
    ]
    return "\n".join(L) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="+", default=None)
    parser.add_argument("--refresh", action="store_true", help="call Gemini again for every bill")
    parser.add_argument("--write", action="store_true", help="write docs/bill_eval.md")
    parser.add_argument("--offline", action="store_true", help="never call Gemini; score saved answers only")
    args = parser.parse_args()
    settings = get_settings()
    models = args.models or [settings.llm_vision_model, settings.llm_compare_model]
    if not args.offline:
        extract(models, args.refresh)
    results = [score(m) for m in models]
    # A model that could not read every bill (e.g. the free tier's 20 requests a day) is also
    # compared with the default model on exactly the bills it did read.
    for m in models[1:]:
        done = read_ok(m)
        if len(done) < results[0]["read"]:
            results.append(score(models[0], only=done, label=f"{models[0]} (same {len(done)} bills)"))
    md = to_markdown(results)
    print(md)
    if args.write:
        text = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
        marker = "<!-- findings -->"
        tail = text[text.index(marker) :] if marker in text else ""
        DOC.write_text(md + ("\n" + tail if tail else ""), encoding="utf-8", newline="\n")
        print(f"wrote {DOC}")


if __name__ == "__main__":
    main()
