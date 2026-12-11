"""Product photos for the demo shops, from Unsplash (needs UNSPLASH_ACCESS_KEY in .env).

    python -m tools.fetch_photos search [SKU ...]  # 1. up to 6 candidates per product -> candidates.json
    (look at the candidates, write the chosen number per SKU into CHOICES below)
    python -m tools.fetch_photos confirm           # 2. data/photos/photos.json + CREDITS.md
    python -m tools.fetch_photos describe          # 3. Gemini describes each photo -> "look" in photos.json
    python -m seed.photos                          # 4. attach the photos to the demo shops' products

Unsplash API rules we follow (https://help.unsplash.com/en/articles/2511245-unsplash-api-guidelines):
  - photos are hotlinked: the app shows the images.unsplash.com address, we do not re-host copies;
  - using a photo is reported to its download_location endpoint ("trigger a download");
  - the photographer and Unsplash are credited with links (CREDITS.md, and under each photo).
The demo key allows 50 requests an hour: 20 searches + 20 download reports fit in one hour.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

from app.config import get_settings

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "photos"
CANDIDATES = OUT / "candidates.json"
API = "https://api.unsplash.com"
UTM = "?utm_source=dukaanai_demo&utm_medium=referral"

# SKU -> search words (plain English works best on Unsplash)
PRODUCTS = {
    # Noor Boutique
    "NB-KRT-08": "maroon kurta",
    "NB-KRT-01": "white cotton kurta",
    "NB-KRT-03": "mustard yellow kurta",
    "NB-TRS-02": "black trousers women",
    "NB-TRS-01": "white trousers women",
    "NB-DUP-01": "chiffon dupatta",
    "NB-LWN-01": "printed lawn suit pakistani",
    "NB-WNT-04": "grey wool shawl",
    "NB-KID-01": "little girl dress",
    # Bilal Mobile Centre
    "MZ-PH-INF50": "android smartphone",
    "MZ-CBL-01": "usb type c cable",
    "MZ-CHG-01": "phone charger adapter",
    "MZ-CVR-INF50": "phone back cover case",
    "MZ-EAR-01": "wireless earbuds",
    # Haji Bakers & General Store
    "HB-EGG-01": "eggs dozen tray",
    "HB-BRD-01": "sliced bread loaf",
    "HB-MLK-01": "milk carton",
    "HB-PTY-01": "chicken puff pastry patty",
    "HB-BSC-01": "chocolate sandwich biscuits",
    "HB-CRL-01": "cream roll pastry",
}

# SKU -> chosen candidate number (0-5), filled in after looking at the candidates
CHOICES = {
    "NB-KRT-08": 2, "NB-KRT-01": 0, "NB-KRT-03": 0, "NB-TRS-02": 0, "NB-TRS-01": 5, "NB-DUP-01": 0,
    "NB-LWN-01": 4, "NB-WNT-04": 1, "NB-KID-01": 3,
    "MZ-PH-INF50": 5, "MZ-CBL-01": 4, "MZ-CHG-01": 3, "MZ-CVR-INF50": 0, "MZ-EAR-01": 5,
    "HB-EGG-01": 1, "HB-BRD-01": 3, "HB-MLK-01": 1, "HB-PTY-01": 0, "HB-BSC-01": 5, "HB-CRL-01": 0,
}  # fmt: skip


def _save(chosen: dict) -> None:
    text = json.dumps(chosen, indent=1, ensure_ascii=False) + "\n"
    (OUT / "photos.json").write_text(text, encoding="utf-8")


def _client() -> httpx.Client:
    key = get_settings().unsplash_access_key
    if not key:
        sys.exit("UNSPLASH_ACCESS_KEY is not set in .env")
    return httpx.Client(
        base_url=API,
        headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"},
        timeout=30,
    )


def search(only: list[str]) -> None:
    """Search every product, or only the SKUs given (the others keep their earlier candidates)."""
    OUT.mkdir(parents=True, exist_ok=True)
    found = json.loads(CANDIDATES.read_text(encoding="utf-8")) if only and CANDIDATES.exists() else {}
    with _client() as api:
        for sku, query in PRODUCTS.items():
            if only and sku not in only:
                continue
            r = api.get("/search/photos", params={"query": query, "per_page": 6, "content_filter": "high"})
            r.raise_for_status()
            found[sku] = [
                {
                    "id": p["id"],
                    "alt": p.get("alt_description") or p.get("description") or "",
                    "thumb": p["urls"]["thumb"],
                    "small": p["urls"]["small"],
                    "regular": p["urls"]["regular"],
                    "download_location": p["links"]["download_location"],
                    "page": p["links"]["html"],
                    "photographer": p["user"]["name"],
                    "photographer_page": p["user"]["links"]["html"],
                }
                for p in r.json()["results"]
            ]
            left = r.headers.get("x-ratelimit-remaining")
            print(f"{sku:13} {len(found[sku])} found  (requests left: {left})")
    CANDIDATES.write_text(json.dumps(found, indent=1), encoding="utf-8")
    print(f"wrote {CANDIDATES}")


def confirm() -> None:
    candidates = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    chosen = {}
    with _client() as api:
        for sku, n in CHOICES.items():
            p = candidates[sku][n]
            api.get(p["download_location"]).raise_for_status()  # Unsplash rule: report the use
            chosen[sku] = {k: p[k] for k in ("id", "alt", "small", "regular")} | {
                "page": p["page"] + UTM,
                "photographer": p["photographer"],
                "photographer_page": p["photographer_page"] + UTM,
                "unsplash": "https://unsplash.com/" + UTM,
            }
            print(f"{sku:13} {p['photographer']}")
    _save(chosen)
    lines = [
        "# Product photo credits",
        "",
        f"Demo product photos come from [Unsplash](https://unsplash.com/{UTM})",
        "under the [Unsplash License](https://unsplash.com/license).",
        "The app shows them hotlinked from Unsplash.",
        "Picked by `python -m tools.fetch_photos`.",
        "",
        "| Product (SKU) | Photo | Photographer |",
        "|---|---|---|",
    ]
    for sku, p in chosen.items():
        photo = f"[{p['alt'][:60] or p['id']}]({p['page']})"
        lines.append(f"| {sku} | {photo} | [{p['photographer']}]({p['photographer_page']}) |")
    (OUT / "CREDITS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT / 'photos.json'} and CREDITS.md")


def describe() -> None:
    """Describe each chosen photo once (needs GEMINI_API_KEY). The image is only read, not stored."""
    from app.photo_search import describe as describe_photo

    path = OUT / "photos.json"
    chosen = json.loads(path.read_text(encoding="utf-8"))
    for sku, p in chosen.items():
        image = httpx.get(p["small"], timeout=30, follow_redirects=True)
        image.raise_for_status()
        look, _ = describe_photo(image.content, image.headers.get("content-type", "image/jpeg"))
        p["look"] = look.model_dump(include={"item", "colour", "details", "summary"})
        print(f"{sku:13} {look.summary}")
    _save(chosen)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("confirm", "describe"):
        {"confirm": confirm, "describe": describe}[sys.argv[1]]()
    else:
        search(sys.argv[2:])
