"""Segmentation and recommendation evaluation on the 3 synthetic shops.

    python -m tools.reco_eval            # print the report
    python -m tools.reco_eval --write    # also write docs/segments_reco_eval.md

Data: `seed.generate.build_dataset(42)`, the same data `python -m seed` loads.

1. Segments: our RFM groups vs the true groups the generator planted (kept for testing only).
2. Recommendations, Precision@5 = share of the 5 suggestions the customer really bought next month.
   Two folds: train up to 30 Sep -> test October; train up to 31 Oct -> test November.
   A  next month      anything the customer buys next month (repeat buys count)
   B  new to them     only products the customer had never bought (cross-sell)
   C  basket          hide one item of each multi-item sale; is it in the top 5? (hit rate)
   Baseline everywhere: popularity (best sellers of the last 30 days).
"""

from __future__ import annotations

import argparse
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from app.recommend import Recommender
from app.segments import LABELS, SEGMENTS, rfm
from seed.generate import END, ShopData, build_dataset

K = 5
FOLDS = [(date(2026, 9, 30), date(2026, 10, 31)), (date(2026, 10, 31), date(2026, 11, 30))]
METHODS_A = ["popular", "own", "taste", "together", "hybrid"]
METHODS_B = ["popular", "taste", "together", "hybrid"]
DOC = Path(__file__).resolve().parent.parent / "docs" / "segments_reco_eval.md"


def shop_frames(shop: ShopData) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(purchases: one row per sale, lines: one row per sale line)."""
    purchases = pd.DataFrame(
        [
            {
                "customer_id": s["customer_id"],
                "sale_id": s["id"],
                "day": s["sold_at"].date(),
                "amount": float(s["total"]),
            }
            for s in shop.sales
        ]
    )
    info = purchases.set_index("sale_id")
    lines = pd.DataFrame(
        [
            {
                "sale_id": i["sale_id"],
                "customer_id": info.at[i["sale_id"], "customer_id"],
                "day": info.at[i["sale_id"], "day"],
                "product_id": i["product_id"],
                "qty": i["qty"],
            }
            for i in shop.sale_items
        ]
    )
    lines["customer_id"] = lines["customer_id"].astype(object).where(lines["customer_id"].notna(), None)
    return purchases, lines


def _precision(rec: Recommender, test: pd.DataFrame, col: dict, method: str, new_only: bool) -> list[float]:
    out = []
    for customer, g in test.groupby("customer_id"):
        if customer not in rec.customer_ids:
            continue
        bought = {col[p] for p in g["product_id"]}
        if new_only:
            bought -= set(np.flatnonzero(rec.owned[rec.customer_ids.index(customer)] > 0))
            if not bought:
                continue
        top = rec.recommend(customer, K, method, new_only=new_only)
        out.append(len(set(top) & bought) / K)
    return out


def _basket_hits(rec: Recommender, test: pd.DataFrame, col: dict) -> dict[str, list[int]]:
    hits: dict[str, list[int]] = {"popular": [], "together": []}
    pop_order = np.argsort(-rec.popular, kind="stable")
    for _, g in test.groupby("sale_id"):
        items = sorted({col[p] for p in g["product_id"]})
        if len(items) < 2:
            continue
        for hidden in items:
            rest = [i for i in items if i != hidden]
            hits["together"].append(int(hidden in rec.complete_basket(rest, K)))
            hits["popular"].append(int(hidden in [i for i in pop_order if i not in rest][:K]))
    return hits


def evaluate(seed: int = 42) -> dict:
    shops = build_dataset(seed)
    seg_rows, reco_rows, pair_rows = [], [], []
    for shop in shops:
        purchases, lines = shop_frames(shop)
        pids = [p["id"] for p in shop.products]
        col = {p: i for i, p in enumerate(pids)}
        names = [p["name"] for p in shop.products]

        groups = rfm(purchases, END)
        truth = {p["id"]: ("at_risk" if p["segment"] == "lapsed" else p["segment"]) for p in shop.profiles}
        groups["truth"] = groups["customer_id"].map(truth)
        seg_rows.append({"shop": shop.spec.name, "groups": groups})

        result: dict[str, list] = {}
        for cutoff, test_end in FOLDS:
            rec = Recommender.fit(lines[lines["day"] <= cutoff], pids, cutoff)
            test = lines[(lines["day"] > cutoff) & (lines["day"] <= test_end)]
            known = test[test["customer_id"].notna()]
            for m in METHODS_A:
                result.setdefault(f"A:{m}", []).extend(_precision(rec, known, col, m, False))
            for m in METHODS_B:
                result.setdefault(f"B:{m}", []).extend(_precision(rec, known, col, m, True))
            for m, h in _basket_hits(rec, test, col).items():
                result.setdefault(f"C:{m}", []).extend(h)
        reco_rows.append({"shop": shop.spec.name, "result": result})

        rec = Recommender.fit(lines, pids, END)
        best = []
        for a in range(len(pids)):
            for _, r in rec.pairs(a).head(1).iterrows():
                best.append((r["confidence"], names[a], names[int(r["product"])], r["lift"], int(r["sales"])))
        pair_rows.append({"shop": shop.spec.name, "pairs": sorted(best, reverse=True)[:4]})
    return {"segments": seg_rows, "reco": reco_rows, "pairs": pair_rows}


def to_markdown(ev: dict) -> str:
    L = [
        "# Customer segments and recommendations: evaluation",
        "",
        "Generated by `python -m tools.reco_eval --write` (synthetic data, seed 42). The numbers above the",
        "findings are rewritten on every run.",
        "",
        "## 1. Segments (RFM) vs the groups planted in the data",
        "",
        "| Shop | Customers | Agreement | " + " | ".join(f"{LABELS[s]} found" for s in SEGMENTS) + " |",
        "|---|---:|---:|" + "---:|" * len(SEGMENTS),
    ]
    all_groups = []
    for row in ev["segments"]:
        g = row["groups"]
        all_groups.append(g)
        cells = []
        for s in SEGMENTS:
            true_n = int((g["truth"] == s).sum())
            hit = int(((g["truth"] == s) & (g["segment"] == s)).sum())
            flagged = int((g["segment"] == s).sum())
            cells.append(f"{hit}/{true_n} (flagged {flagged})")
        L.append(
            f"| {row['shop']} | {len(g)} | {(g['truth'] == g['segment']).mean():.0%} | "
            + " | ".join(cells)
            + " |"
        )
    allg = pd.concat(all_groups)
    L += [
        "",
        '"x/y (flagged z)": x of the y customers who truly are in the group were found; z were put in it.',
        "",
        "All shops together (rows = true group, columns = our group):",
        "",
        "| true \\ ours | " + " | ".join(LABELS[s] for s in SEGMENTS) + " |",
        "|---|" + "---:|" * len(SEGMENTS),
    ]
    for t in SEGMENTS:
        L.append(
            f"| {LABELS[t]} | "
            + " | ".join(str(int(((allg["truth"] == t) & (allg["segment"] == s)).sum())) for s in SEGMENTS)
            + " |"
        )
    L += [
        f"\nOverall agreement: **{(allg['truth'] == allg['segment']).mean():.1%}** of {len(allg)} customers.",
        "",
        "## 2. Recommendations: Precision@5 vs popularity",
        "",
        "| Shop | A next month: popular | own history | similar taste | bought together | **hybrid** "
        "| B new to them: popular | similar taste | bought together | **hybrid** "
        "| C basket: popular | **bought together** |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    tot: dict[str, list] = {}
    for row in ev["reco"]:
        r = row["result"]
        for k, v in r.items():
            tot.setdefault(k, []).extend(v)
        cells = [f"{np.mean(r[f'A:{m}']):.3f}" for m in METHODS_A]
        cells += [f"{np.mean(r[f'B:{m}']):.3f}" for m in METHODS_B]
        cells += [f"{np.mean(r['C:popular']):.3f}", f"{np.mean(r['C:together']):.3f}"]
        L.append(f"| {row['shop']} | " + " | ".join(cells) + " |")
    cells = [f"**{np.mean(tot[f'A:{m}']):.3f}**" for m in METHODS_A]
    cells += [f"**{np.mean(tot[f'B:{m}']):.3f}**" for m in METHODS_B]
    cells += [f"**{np.mean(tot['C:popular']):.3f}**", f"**{np.mean(tot['C:together']):.3f}**"]
    L.append("| **All** | " + " | ".join(cells) + " |")
    n_a, n_b, n_c = len(tot["A:popular"]), len(tot["B:popular"]), len(tot["C:popular"])
    L += [
        "",
        f"Cases: A {n_a} customer-months, B {n_b} customer-months, C {n_c} hidden items (two folds).",
        "C is a hit rate (is the hidden item in the top 5?), A and B are Precision@5.",
        "",
        '## 3. Strongest "bought together" pairs (all data)',
        "",
        "| Shop | Customer buys | Also offer | Confidence | Lift | Sales together |",
        "|---|---|---|---:|---:|---:|",
    ]
    for row in ev["pairs"]:
        for conf, a, b, lift, n in row["pairs"]:
            L.append(f"| {row['shop']} | {a} | {b} | {conf:.0%} | {lift:.1f} | {n} |")
    return "\n".join(L) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write docs/segments_reco_eval.md")
    args = parser.parse_args()
    t0 = time.perf_counter()
    md = to_markdown(evaluate())
    print(md)
    print(f"took {time.perf_counter() - t0:.1f} s")
    if args.write:
        text = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
        marker = "<!-- findings -->"
        tail = text[text.index(marker) :] if marker in text else ""
        DOC.write_text(md + ("\n" + tail if tail else ""), encoding="utf-8", newline="\n")
        print(f"wrote {DOC}")


if __name__ == "__main__":
    main()
