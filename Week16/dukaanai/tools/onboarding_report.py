"""Onboarding time report: how long each shop took to get through the sign-up wizard.

    python -m tools.onboarding_report            # print the table
    python -m tools.onboarding_report --write    # also write docs/onboarding_time.md

Reads ALL shops, so it uses the admin database user (row-level security would otherwise
show only one shop). Shops made by the seed script or the API have no wizard times and are skipped.
"""

import argparse
from datetime import datetime
from pathlib import Path
from statistics import median

from sqlalchemy import create_engine, text

from app.config import get_settings

ROOT = Path(__file__).resolve().parents[1]
TARGET_SECONDS = 10 * 60  # the brief: "any shop can join in 10 minutes"


def _secs(a: str | datetime | None, b: str | datetime | None) -> int | None:
    if a is None or b is None:
        return None
    a = datetime.fromisoformat(a) if isinstance(a, str) else a
    b = datetime.fromisoformat(b) if isinstance(b, str) else b
    return int((b - a).total_seconds())  # whole seconds, cut down like the "done" page shows


def summarise(rows: list[dict]) -> dict:
    """rows: name, shop_type, started, completed, steps (dict). Returns per-shop timings + totals."""
    shops = []
    for r in rows:
        steps = r["steps"] or {}
        last_before_done = steps.get("products") or steps.get("account")
        shops.append(
            {
                "name": r["name"],
                "shop_type": r["shop_type"],
                "started": r["started"],
                "total": _secs(r["started"], r["completed"]),
                "shop_step": _secs(r["started"], steps.get("shop")),
                "account_step": _secs(steps.get("shop"), steps.get("account")),
                "products_step": _secs(steps.get("account"), steps.get("products")),
                "finish_step": _secs(last_before_done, r["completed"]),
                "method": steps.get("products_method", "skipped"),
                "products_added": steps.get("products_added", 0),
            }
        )
    finished = [s["total"] for s in shops if s["total"] is not None]
    return {
        "shops": shops,
        "started": len(shops),
        "finished": len(finished),
        "median_seconds": round(median(finished)) if finished else None,
        "max_seconds": max(finished) if finished else None,
        "under_target": sum(t <= TARGET_SECONDS for t in finished),
    }


def _fmt(seconds: int | None) -> str:
    return "-" if seconds is None else f"{seconds // 60}:{seconds % 60:02d}"


def to_markdown(report: dict) -> str:
    lines = [
        "| Shop | Type | Total | 1 Shop | 2 Account | 3 Products | 4 Finish | Products added (how) |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for s in report["shops"]:
        lines.append(
            f"| {s['name']} | {s['shop_type']} | **{_fmt(s['total'])}** | {_fmt(s['shop_step'])} | "
            f"{_fmt(s['account_step'])} | {_fmt(s['products_step'])} | {_fmt(s['finish_step'])} | "
            f"{s['products_added']} ({s['method']}) |"
        )
    lines.append("")
    lines.append(
        f"Finished: {report['finished']} of {report['started']} started. "
        f"Median: **{_fmt(report['median_seconds'])}** (min:s), slowest: {_fmt(report['max_seconds'])}. "
        f"Under 10 minutes: {report['under_target']} of {report['finished']}."
    )
    return "\n".join(lines)


def load_rows() -> list[dict]:
    engine = create_engine(get_settings().admin_database_url)
    with engine.connect() as conn:
        result = conn.execute(
            text("""
                SELECT name, shop_type, onboarding_started_at AS started,
                       onboarding_completed_at AS completed, onboarding_steps AS steps
                FROM businesses WHERE onboarding_started_at IS NOT NULL
                ORDER BY onboarding_started_at
            """)
        )
        return [dict(r._mapping) for r in result]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write docs/onboarding_time.md")
    args = parser.parse_args()
    report = summarise(load_rows())
    table = to_markdown(report)
    print(table)
    if args.write:
        out = ROOT / "docs" / "onboarding_time.md"
        header = (
            "# Onboarding time (measured)\n\n"
            "Each row is one real run of the sign-up wizard. Times come from the server:\n"
            "the start is when the wizard page opened (in a signed ticket), each step's time\n"
            "is saved when it is submitted, and the end is the first visit to the\n"
            '"your shop is ready" page. Times are min:s.\n\n'
        )
        out.write_text(header + table + "\n", encoding="utf-8")
        print(f"\nwritten to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
