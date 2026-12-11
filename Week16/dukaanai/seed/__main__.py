"""Command line:  python -m seed [--seed 42] [--no-images] [--no-db]

1. builds the 3 synthetic shops (same seed -> same data),
2. draws the 36 supplier bill images + data/bills/ground_truth.json,
3. loads everything into the database (replacing earlier demo shops), plus the sales agent's
   shop rules, policy texts and product sizes/colours (seed/agent_setup.py) and the
   product photos (seed/photos.py),
4. writes data/summary.json and prints the counts.
"""

import argparse
import json
import time
from pathlib import Path

from sqlalchemy import create_engine

from app.config import get_settings
from seed.agent_setup import setup_agent
from seed.bills import write_bill_images
from seed.generate import DEMO_PASSWORD, build_dataset, summary
from seed.load import load, reset
from seed.photos import apply_photos

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and load DukaanAI synthetic data")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-images", action="store_true", help="skip drawing bill images")
    parser.add_argument("--no-db", action="store_true", help="do not touch the database")
    args = parser.parse_args()

    t0 = time.perf_counter()
    shops = build_dataset(args.seed)
    print(f"built in {time.perf_counter() - t0:.1f}s")

    if not args.no_images:
        gt = write_bill_images(shops, ROOT / "data" / "bills")
        print(f"bill images + {gt.relative_to(ROOT)}")

    if not args.no_db:
        settings = get_settings()
        admin, app = create_engine(settings.admin_database_url), create_engine(settings.database_url)
        t1 = time.perf_counter()
        reset(admin, shops)
        load(app, shops)
        setup_agent(app, {s.spec.shop_type: s.business["id"] for s in shops})
        apply_photos(app, [s.business["id"] for s in shops])
        print(f"loaded into the database in {time.perf_counter() - t1:.1f}s (as the limited app user)")

    info = summary(shops)
    info["seed"] = args.seed
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "summary.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    columns = ("products", "customers", "sales", "sale_items", "bills")
    print(f"\n{'shop':30}" + "".join(f"{c:>11}" for c in columns))
    for r in [*info["shops"], {"shop": "TOTAL", **info["totals"]}]:
        print(f"{r['shop']:30}" + "".join(f"{r[c]:>11}" for c in columns))
    print("\nDemo logins (password for all: " + DEMO_PASSWORD + "):")
    for shop in shops:
        print(f"  {shop.spec.name:30} owner {shop.spec.owner_email}   staff {shop.spec.staff_email}")


if __name__ == "__main__":
    main()
