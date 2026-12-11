"""Attach the demo product photos (data/photos/photos.json) to the demo shops' products.

    python -m seed.photos      # safe to run again; does not touch sales or anything else

`python -m seed` runs this too. The photos are Unsplash photos, hotlinked (see tools/fetch_photos.py):
  products.image_path      the photo's address on images.unsplash.com
  attributes.look          what the photo shows, written once by Gemini ("maroon kurta, paisley print")
  attributes.photo_by      credit shown under the photo: photographer + Unsplash, with links
Runs as the limited app user, one shop at a time (row-level security), matched by SKU.
"""

import json
from pathlib import Path

from sqlalchemy import Engine, create_engine, text

from app.config import get_settings
from seed.catalog import SHOPS

PHOTOS = Path(__file__).resolve().parents[1] / "data" / "photos" / "photos.json"


def apply_photos(app_engine: Engine, business_ids: list[str]) -> int:
    photos = json.loads(PHOTOS.read_text(encoding="utf-8"))
    updated = 0
    for bid in business_ids:
        with app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.business_id', :b, true)"), {"b": str(bid)})
            for sku, p in photos.items():
                extra = {
                    "look": p.get("look", {}).get("summary", ""),
                    "photo_by": {
                        "name": p["photographer"],
                        "page": p["photographer_page"],
                        "photo_page": p["page"],
                        "unsplash": p["unsplash"],
                    },
                }
                updated += conn.execute(
                    text(
                        "UPDATE products SET image_path = :url, attributes = attributes || CAST(:a AS jsonb) "
                        "WHERE sku = :sku"
                    ),
                    {"url": p["regular"], "a": json.dumps(extra), "sku": sku},
                ).rowcount
    return updated


def main() -> None:
    settings = get_settings()
    admin, app = create_engine(settings.admin_database_url), create_engine(settings.database_url)
    with admin.connect() as conn:
        ids = conn.execute(
            text(
                "SELECT m.business_id FROM memberships m JOIN users u ON u.id = m.user_id "
                "WHERE m.role = 'owner' AND u.email = ANY(:e)"
            ),
            {"e": [s.owner_email for s in SHOPS]},
        ).scalars()
        ids = [str(i) for i in ids]
    print(f"{apply_photos(app, ids)} products got a photo in {len(ids)} demo shops")


if __name__ == "__main__":
    main()
