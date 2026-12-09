"""Catalogue import accuracy: 10 price-list photos and 12 messy spreadsheets (data/imports/).

    python -m tools.import_eval                 # use saved AI answers, call Gemini only for missing ones
    python -m tools.import_eval --refresh       # call Gemini again for everything
    python -m tools.import_eval --offline --write   # rebuild docs/import_eval.md without calling Gemini

Photos:  are all written products found, with the right price? Nothing invented? Is the crossed-out
         line left out?
Sheets:  which column is name / price / cost / stock / SKU / category: AI vs the Day 1 rules (baseline),
         and how many rows come in with the right name and price.
AI answers are saved in data/imports/extractions/<model>/ (same idea as the bill evaluation).
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from app.bills import similarity
from app.catalog_ai import (
    PriceList,
    ai_mapping,
    price_list_drafts,
    read_price_list,
    read_table,
    rows_to_drafts,
    rule_mapping,
)
from app.config import get_settings

ROOT = Path(__file__).resolve().parent.parent
TRUTH = ROOT / "data" / "imports" / "ground_truth.json"
CACHE = ROOT / "data" / "imports" / "extractions"
DOC = ROOT / "docs" / "import_eval.md"
SPACING = 13.0  # free tier: 5 requests a minute per model
NAME_MATCH = 0.8


def _key(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def _cached(path: Path, refresh: bool, offline: bool, call):
    if path.exists() and not refresh:
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec.get("answer") is not None or offline:
            return rec
    if offline:
        return {"answer": None, "error": "not run"}
    t0 = time.perf_counter()
    try:
        rec = {"answer": call(), "error": None}
    except Exception as exc:
        rec = {"answer": None, "error": str(exc)}
    rec["seconds"] = round(time.perf_counter() - t0, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    time.sleep(max(0.0, SPACING - rec["seconds"]))
    return rec


def match_items(truth: list[dict], read: list[dict]) -> list[tuple[dict, dict | None]]:
    """Pair each written item with the most similar read item (each read item used once)."""
    pairs, free = [], list(read)
    for t in truth:
        best = max(free, key=lambda r: similarity(t["name"], r["name"]), default=None)
        if best is not None and (
            _key(best["name"]) == _key(t["name"]) or similarity(t["name"], best["name"]) >= NAME_MATCH
        ):
            free.remove(best)
            pairs.append((t, best))
        else:
            pairs.append((t, None))
    return pairs


def eval_photos(model: str, refresh: bool, offline: bool) -> dict:
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))["price_lists"]
    res = {
        "items": 0,
        "found": 0,
        "exact_name": 0,
        "price_ok": 0,
        "extra": 0,
        "crossed_ok": 0,
        "crossed": 0,
        "perfect": 0,
        "failed": 0,
        "seconds": [],
        "by_problem": {},
        "misses": [],
    }
    for pl in truth:
        code = Path(pl["file"]).stem
        rec = _cached(
            CACHE / model / f"{code}.json",
            refresh,
            offline,
            lambda pl=pl: read_price_list((ROOT / pl["file"]).read_bytes(), model=model).model_dump(),
        )
        res["items"] += len(pl["items"])
        if rec["answer"] is None:
            res["failed"] += 1
            continue
        res["seconds"].append(rec.get("seconds", 0))
        answer = PriceList.model_validate(rec["answer"])
        read = [{"name": d["name"], "price": d["price"]} for d in price_list_drafts(answer)]
        pairs = match_items(pl["items"], read)
        found = sum(r is not None for _, r in pairs)
        exact = sum(r is not None and _key(r["name"]) == _key(t["name"]) for t, r in pairs)
        price_ok = sum(
            r is not None and r["price"] is not None and float(r["price"]) == t["price"] for t, r in pairs
        )
        extra = len(read) - found
        res["found"] += found
        res["exact_name"] += exact
        res["price_ok"] += price_ok
        res["extra"] += extra
        for t, r in pairs:
            if r is None or r["price"] is None or float(r["price"]) != t["price"]:
                res["misses"].append(
                    f'{code}: "{t["name"]}" {t["price"]} -> '
                    + (f'"{r["name"]}" {r["price"]}' if r else "not found")
                )
        if pl["crossed_out"]:
            res["crossed"] += 1
            res["crossed_ok"] += not any(similarity(pl["crossed_out"], r["name"]) >= NAME_MATCH for r in read)
        ok = price_ok == len(pl["items"]) and extra == 0
        res["perfect"] += ok
        q = res["by_problem"].setdefault(pl["problem"], [0, 0])
        q[0] += price_ok
        q[1] += len(pl["items"])
    return res


def eval_sheets(model: str, refresh: bool, offline: bool) -> dict:
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))["sheets"]
    res = {
        m: {"fields": 0, "right": 0, "wrong_extra": 0, "sheets_ok": 0, "rows": 0, "rows_ok": 0}
        for m in ("rules", "ai")
    }
    res["failed"] = 0
    res["details"] = []
    for sh in truth:
        path = ROOT / sh["file"]
        headers, rows = read_table(path.read_bytes(), path.name)
        rec = _cached(
            CACHE / model / f"{path.stem}.json",
            refresh,
            offline,
            lambda h=headers, r=rows: ai_mapping(h, r),
        )
        mappings = {"rules": rule_mapping(headers), "ai": rec["answer"]}
        if rec["answer"] is None:
            res["failed"] += 1
        expected = sh["mapping"]
        # the rows as they should come in: mapping = the true one
        want = rows_to_drafts(headers, rows, expected)
        detail = {"file": path.name, "expected": expected}
        for m, mapping in mappings.items():
            r = res[m]
            r["fields"] += len(expected)
            r["rows"] += len(want)
            if mapping is None:
                continue
            right = sum(mapping.get(f) == col for f, col in expected.items())
            wrong_extra = sum(1 for f, col in mapping.items() if expected.get(f) != col)
            r["right"] += right
            r["wrong_extra"] += wrong_extra
            r["sheets_ok"] += right == len(expected) and wrong_extra == 0
            if "name" in mapping and "price" in mapping:
                got = rows_to_drafts(headers, rows, mapping)
                r["rows_ok"] += sum(
                    g["name"] == w["name"] and g["price"] == w["price"]
                    for g, w in zip(got, want, strict=False)
                )
            detail[m] = mapping
        res["details"].append(detail)
    return res


def _pct(a: int, n: int) -> str:
    return f"{a} of {n} ({a / n:.1%})" if n else "-"


def to_markdown(model: str, ph: dict, sh: dict) -> str:
    n_lists = len(json.loads(TRUTH.read_text(encoding="utf-8"))["price_lists"])
    secs = sum(ph["seconds"]) / max(len(ph["seconds"]), 1)
    L = [
        "# Catalogue import: accuracy",
        "",
        "Generated by `python -m tools.import_eval --write`. The numbers above the findings are rewritten on",
        f"every run. Model: `{model}`. Test data: `python -m seed.import_samples` (`data/imports/`).",
        "",
        f"## Price-list photos ({n_lists} photos, {ph['items']} written products)",
        "",
        "| | Result |",
        "|---|---:|",
        f"| **Products found with the right price** | **{_pct(ph['price_ok'], ph['items'])}** |",
        f"| Products found (name recognised) | {_pct(ph['found'], ph['items'])} |",
        f"| Name copied exactly (ignoring case and punctuation) | {ph['exact_name']} of {ph['found']} |",
        f"| Invented / extra products | {ph['extra']} |",
        f"| Crossed-out line correctly left out | {ph['crossed_ok']} of {ph['crossed']} |",
        f"| Photos with every product and price right | {ph['perfect']} of {n_lists - ph['failed']} |",
        f"| Photos the AI could not read (API error) | {ph['failed']} |",
        f"| Seconds per photo (average) | {secs:.1f} |",
        "",
        "By photo problem (products with the right price):",
        "",
        "| Problem | Right |",
        "|---|---:|",
    ]
    for p, (ok, n) in sorted(ph["by_problem"].items()):
        L.append(f"| {p} | {ok} of {n} |")
    if ph["misses"]:
        L += ["", "Every product that was missed or got a wrong price:", ""]
        L += [f"- {m}" for m in ph["misses"]]
    n_sheets = len(sh["details"])
    L += [
        "",
        f"## Spreadsheets ({n_sheets} files: CSV and Excel): which column is which",
        "",
        "| | Rules (Day 1, baseline) | AI mapping |",
        "|---|---:|---:|",
    ]
    ru, ai = sh["rules"], sh["ai"]
    L += [
        f"| **Fields mapped to the right column** | **{_pct(ru['right'], ru['fields'])}** "
        f"| **{_pct(ai['right'], ai['fields'])}** |",
        f"| Wrong column used for a field | {sh['rules']['wrong_extra']} | {sh['ai']['wrong_extra']} |",
        f"| Files mapped completely right | {ru['sheets_ok']} of {n_sheets} "
        f"| {ai['sheets_ok']} of {n_sheets} |",
        f"| Rows imported with the right name and price | {sh['rules']['rows_ok']} of {sh['rules']['rows']} "
        f"| {sh['ai']['rows_ok']} of {sh['ai']['rows']} |",
        f"| AI calls that failed (then the app uses the rules) | - | {sh['failed']} |",
        "",
        "Per file (true mapping; what each method chose when it differs):",
        "",
        "| File | True columns | Rules got wrong | AI got wrong |",
        "|---|---|---|---|",
    ]
    for d in sh["details"]:
        exp = d["expected"]

        def wrong(m, exp=exp, d=d):
            got = d.get(m)
            if got is None:
                return "(no answer)"
            bad = [f"{f}: {got.get(f) or 'none'}" for f in exp if got.get(f) != exp[f]]
            bad += [f"{f}: {c} (should be none)" for f, c in got.items() if f not in exp]
            return ", ".join(bad) or "-"

        cols = ", ".join(f"{f}={c}" for f, c in exp.items())
        L.append(f"| {d['file']} | {cols} | {wrong('rules')} | {wrong('ai')} |")
    return "\n".join(L) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=None)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--offline", action="store_true", help="never call Gemini")
    parser.add_argument("--write", action="store_true", help="write docs/import_eval.md")
    args = parser.parse_args()
    model = args.model or get_settings().llm_vision_model
    md = to_markdown(
        model, eval_photos(model, args.refresh, args.offline), eval_sheets(model, args.refresh, args.offline)
    )
    print(md)
    if args.write:
        old = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
        marker = "<!-- findings -->"
        tail = old[old.index(marker) :] if marker in old else ""
        DOC.write_text(md + ("\n" + tail if tail else ""), encoding="utf-8", newline="\n")
        print(f"wrote {DOC}")


if __name__ == "__main__":
    main()
