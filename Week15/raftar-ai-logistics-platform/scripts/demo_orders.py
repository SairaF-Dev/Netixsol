"""Place the two orders used in the demo video and print their tracking links.

    python scripts/demo_orders.py [--api http://localhost:8015]

1. An ordinary COD order in Gulberg: gets an ETA range and a rider within seconds.
2. A PKR 18,500 COD order with a messy address in an area with many past refusals: scored CRITICAL
   and held until the customer confirms (ops "Confirm" button or "haan, cash dunga" in the chat).
"""

from __future__ import annotations

import argparse

import httpx

ORDERS = [
    ("Ordinary COD order, Gulberg", {
        "hub_id": "HUB_GUL", "drop_lat": 31.5204, "drop_lon": 74.3587, "order_value_pkr": 2400,
        "payment_method": "COD", "address_confidence": 0.92,
        "address_text": "House 24-B, Block E, Gulberg III, Lahore"}),
    ("High-risk COD order, messy address", {
        "hub_id": "HUB_ANK", "drop_lat": 31.59457, "drop_lon": 74.31474, "order_value_pkr": 18500,
        "payment_method": "COD", "address_confidence": 0.35,
        "address_text": "masjid wali gali, doodh wale ki dukaan ke saath, Shad Bagh"}),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8015")
    a = ap.parse_args()
    with httpx.Client(base_url=a.api, timeout=20) as c:
        for label, body in ORDERS:
            o = c.post("/api/orders", json=body).raise_for_status().json()
            print(f"{label}: order #{o['order_id']}  ETA {o['eta_banner']}  COD risk {float(o['cod_prob']):.0%} "
                  f"({o['cod_tier']})  status {o['status']}")
            print(f"   {a.api}/static/track.html?order={o['order_id']}")


if __name__ == "__main__":
    main()
