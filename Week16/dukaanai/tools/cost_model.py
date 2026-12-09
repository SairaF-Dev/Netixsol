"""Cost of running DukaanAI for ONE shop for ONE month.

    python -m tools.cost_model            # print the tables
    python -m tools.cost_model --write    # also write docs/cost_per_business.md

Every number below is an ASSUMPTION, written down so it can be checked and changed.
Prices were taken from public (mostly third-party) price pages in Dec 2026 and must be checked
against the official pages before quoting them to anyone:
  Gemini API:       https://ai.google.dev/gemini-api/docs/pricing
  WhatsApp (Meta):  https://developers.facebook.com/docs/whatsapp/pricing
  Hetzner Cloud:    https://www.hetzner.com/cloud
"""

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USD_TO_PKR = 280  # assumption; check the current rate

# ---- model prices, USD per 1 million tokens (input, output) ----
# "lite" = a Flash-Lite class model (chat, captions); "flash" = a Flash class model (vision, copilot).
# We use the HIGHER of the prices we found, so the estimate is on the safe side.
PRICES = {"lite": (0.30, 2.50), "flash": (1.50, 7.50)}

# ---- what a typical shop does in a month (one "medium" shop like the personas) ----
# (feature, model, calls per month, input tokens per call, output tokens per call, note)
AI_USAGE = [
    (
        "WhatsApp bot replies",
        "lite",
        30 * 30 * 4,
        1500,
        150,
        "30 chats/day x 4 replies; prompt = instructions + matching products + recent messages",
    ),
    ("Supplier bill photos", "lite", 30, 2000, 400, "30 bills/month; Lite = Flash accuracy (bill_eval.md)"),
    ("Price-list photos / CSV mapping", "lite", 5, 2000, 800, "few imports; Lite read all (import_eval.md)"),
    ("Owner copilot questions", "flash", 60, 3000, 400, "2 questions/day; data summary in, answer out"),
    ("Marketing captions", "lite", 20, 800, 400, "5 posts/week"),
]

# ---- WhatsApp fees charged by Meta in Pakistan (USD per message) ----
# Meta's published rule (since 2025): replies inside the 24-hour window after a customer writes are
# free, and so are utility templates (e.g. "order confirmed") sent while that window is open.
# Messages the shop starts later are charged. Late-2026 sources disagree for Pakistan, so the
# report shows two scenarios: A = that rule, B = every bot reply charged at the utility rate.
WA_UTILITY = 0.015  # e.g. "your order is ready" sent the next day (outside the window)
WA_MARKETING = 0.0473  # offers sent to customers
WA_UPDATES_OUTSIDE_WINDOW = 5 * 30  # half of 10 orders/day get a later "ready/dispatched" message
WA_MARKETING_MESSAGES = 200  # e.g. one offer to 200 opted-in customers
WA_SERVICE_REPLIES = 30 * 30 * 4  # every bot reply (only charged in scenario B)

# ---- servers, shared by all shops ----
SERVER_USD = 25.0  # app server + database (one ~4 vCPU / 8 GB VPS), backups, monitoring
STORAGE_USD_PER_SHOP = 0.05  # bill images (~30 x 150 KB/month) + database growth
FORECAST_CPU = "included"  # forecasts/recommendations run nightly on the same server


def ai_rows() -> list[dict]:
    rows = []
    for feature, model, calls, tok_in, tok_out, note in AI_USAGE:
        price_in, price_out = PRICES[model]
        usd = calls * (tok_in * price_in + tok_out * price_out) / 1_000_000
        rows.append(
            {
                "feature": feature,
                "model": model,
                "calls": calls,
                "in": tok_in,
                "out": tok_out,
                "usd": usd,
                "note": note,
            }
        )
    return rows


def per_shop(shops: int) -> dict:
    ai = sum(r["usd"] for r in ai_rows())
    hosting = SERVER_USD / shops + STORAGE_USD_PER_SHOP
    wa_utility = WA_UPDATES_OUTSIDE_WINDOW * WA_UTILITY
    wa_marketing = WA_MARKETING_MESSAGES * WA_MARKETING
    wa_service_if_charged = WA_SERVICE_REPLIES * WA_UTILITY
    platform = ai + hosting + wa_utility
    return {
        "shops": shops,
        "ai": ai,
        "hosting": hosting,
        "wa_utility": wa_utility,
        "platform": platform,
        "wa_marketing": wa_marketing,
        "wa_service_if_charged": wa_service_if_charged,
    }


def _usd_pkr(usd: float) -> str:
    return f"${usd:,.2f} (PKR {usd * USD_TO_PKR:,.0f})"


def to_markdown() -> str:
    out = [
        "## 1. AI cost per shop per month",
        "",
        "| Feature | Model class | Calls | Tokens in / out per call | Cost | Assumption |",
        "|---|---|---:|---:|---:|---|",
    ]
    for r in ai_rows():
        out.append(
            f"| {r['feature']} | {r['model']} | {r['calls']:,} | {r['in']:,} / {r['out']:,} | "
            f"{_usd_pkr(r['usd'])} | {r['note']} |"
        )
    total_ai = sum(r["usd"] for r in ai_rows())
    out += [f"| **Total AI** | | | | **{_usd_pkr(total_ai)}** | |", ""]
    out += [
        "## 2. Total per shop, depending on how many shops share the server",
        "",
        "| Shops on the platform | AI | Server share + storage "
        "| WhatsApp order updates (outside the window) | "
        "**Our cost per shop** | + optional marketing messages (passed on to the shop) |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for n in (50, 200, 1000):
        c = per_shop(n)
        out.append(
            f"| {n} | {_usd_pkr(c['ai'])} | {_usd_pkr(c['hosting'])} | {_usd_pkr(c['wa_utility'])} | "
            f"**{_usd_pkr(c['platform'])}** | {_usd_pkr(c['wa_marketing'])} |"
        )
    c = per_shop(200)
    out += [
        "",
        "This is **scenario A** (Meta's published rule: replies inside the 24-hour window are free).",
        "",
        f"**Scenario B** (every bot reply charged at {WA_UTILITY} USD): add "
        f"**{_usd_pkr(c['wa_service_if_charged'])}** per shop per month for {WA_SERVICE_REPLIES:,} replies. "
        "That would be the biggest cost by far and more than a small shop would pay.",
        "",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="DukaanAI cost per shop per month")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    body = to_markdown()
    print(body)
    if args.write:
        path = ROOT / "docs" / "cost_per_business.md"
        text = path.read_text(encoding="utf-8")
        start, end = "<!-- cost-tables:start -->", "<!-- cost-tables:end -->"
        before, rest = text.split(start)
        _, after = rest.split(end)
        path.write_text(f"{before}{start}\n{body}\n{end}{after}", encoding="utf-8")
        print(f"\nupdated {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
