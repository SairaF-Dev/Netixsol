"""Redraw the interactive maps in the shared style.

Day 1 maps are rebuilt from PostGIS, OSRM and data/processed (all deterministic).
Day 3 route maps come from time-limited OR-Tools runs, so re-solving could change the
reported kilometres; those saved files are restyled in place instead (tiles, colours,
fonts, key), leaving every route and number untouched.

    python scripts/render_maps.py          # everything
    python scripts/render_maps.py d1 d3    # pick
"""

from __future__ import annotations

import json
import sys

import pandas as pd
from sqlalchemy import text

from raftar.config import settings
from raftar.viz import theme as T

OLD_ROUTE_PALETTE = ["#2563eb", "#16a34a", "#9333ea", "#0891b2", "#ea580c", "#db2777", "#4f46e5", "#0d9488"]


def day1() -> None:
    from raftar.address.evaluator import _build_address_accuracy_map
    from raftar.db import get_sqlalchemy_engine
    from raftar.eda.day1_maps import generate_all_day1_eda
    from raftar.routing.osmnx_graph import build_circuity_map
    from raftar.routing.osrm_client import OSRMClient
    from raftar.simulation.lahore_hubs import generate_hubs_df, generate_riders_df
    from raftar.spatial.h3_grid import build_h3_hex_heatmap

    print(build_circuity_map(OSRMClient()))

    with get_sqlalchemy_engine().connect() as conn:  # same inputs as pipelines/run_day1.py step_h3
        sample = pd.read_sql(text(
            "SELECT order_id, dropoff_lat, dropoff_lon, h3_res7, h3_res8, h3_res9, actual_delivery_mins, is_late "
            "FROM orders LIMIT 50000"), conn)
    hubs = generate_hubs_df()
    print(build_h3_hex_heatmap(sample, hubs, generate_riders_df(hubs)))

    res = pd.read_csv(settings.processed_dir / "address_eval_200_results.csv")
    metrics = json.loads((settings.processed_dir / "day1_address_eval_metrics.json").read_text(encoding="utf-8"))
    print(_build_address_accuracy_map(res, metrics))

    out = generate_all_day1_eda()  # SQL aggregates; also redraws the EDA summary figure
    for p in out["maps"].values():
        print(p)


DAY3_KEY = (
    '<div id="raftar-route-key" class="raftar-key" style="position:absolute; left:10px; bottom:24px; z-index:1000;">'
    "<b>Map key</b>"
    f'<div><i class="dash" style="border-top-color:{T.GREY_DARK};"></i>Rider\'s own order</div>'
    f'<div><i class="line" style="border-top-color:{T.MARK};"></i>Planned route, one colour per rider</div>'
    f'<div><i style="background:{T.INK};"></i>Express stop, due by 1 pm</div>'
    "</div>"
)


def day3() -> None:
    colours = {"#dc2626": T.GREY_DARK, "#b91c1c": T.INK, "#ffffff": T.SURFACE}
    colours.update({old: T.ROUTE_PALETTE[i] for i, old in enumerate(OLD_ROUTE_PALETTE)})
    for name in ("01_single_rider_18p_routes.html", "02_fleet_multi_hub_routes.html"):
        path = settings.maps_day3_dir / name
        html = T.restyle_saved_map(path.read_text(encoding="utf-8"), colours)
        html = html.replace('"opacity": 0.55,', '"opacity": 0.6,')  # baseline dashes: a touch firmer on the light tiles
        for old, new in (("Baseline: Rider_Chosen_Order (", "Rider's own order ("),
                         ("Optimized: ORTools_GuidedLocalSearch (", "OR-Tools plan ("), (", On-Time ", ", on time ")):
            html = html.replace(old, new)
        if "raftar-route-key" not in html:
            html = html.replace("</body>", DAY3_KEY + "\n</body>", 1)
        path.write_text(html, encoding="utf-8")
        print(path)


def main(argv: list[str]) -> int:
    days = {"d1": day1, "d3": day3}
    for d in argv or list(days):
        print(f"[{d}]")
        days[d]()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
