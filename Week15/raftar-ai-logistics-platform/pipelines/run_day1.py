"""Day 1 unified pipeline runner for RaftarExpress Week 15 Capstone."""

from __future__ import annotations

import argparse
import json
import sys
import pandas as pd
from sqlalchemy import text

from raftar.address.evaluator import evaluate_200_addresses
from raftar.config import settings
from raftar.db import check_postgis_version, get_sqlalchemy_engine
from raftar.eda.day1_maps import generate_all_day1_eda
from raftar.routing.osmnx_graph import (
    load_or_download_lahore_graph,
    run_circuity_analysis,
    summarize_road_network,
)
from raftar.routing.osrm_client import OSRMClient
from raftar.simulation.lahore_hubs import generate_hubs_df, generate_riders_df
from raftar.simulation.order_generator import run_simulation_and_load_postgis
from raftar.spatial.h3_grid import (
    build_h3_hex_heatmap,
    build_resolution_justification,
)


def step_routing() -> None:
    print("\n=== [Task 1] Road Network & OSRM Routing ===")
    G = load_or_download_lahore_graph()
    net_summary = summarize_road_network(G)
    print(f"  Lahore OSMnx Network: {net_summary['nodes_count']:,} nodes | {net_summary['edges_count']:,} edges | {net_summary['total_directed_road_km']:,.1f} km")

    osrm = OSRMClient()
    if not osrm.is_healthy():
        raise RuntimeError(f"OSRM not healthy at {settings.osrm_base_url}. Run `docker compose up -d osrm`.")
    df_circ, fig_p, map_p = run_circuity_analysis(osrm, n_pairs=3000)
    print(
        f"  Circuity across {len(df_circ):,} Lahore OD pairs: "
        f"Mean={df_circ['circuity_ratio'].mean():.2f}x | Median={df_circ['circuity_ratio'].median():.2f}x | "
        f"P90={df_circ['circuity_ratio'].quantile(0.90):.2f}x"
    )
    print(f"  Saved chart -> {fig_p}")
    print(f"  Saved map   -> {map_p}")


def step_h3() -> None:
    print("\n=== [Task 2] H3 Spatial Indexing & Resolution Justification ===")
    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        sample_orders = pd.read_sql(
            text("SELECT order_id, dropoff_lat, dropoff_lon, h3_res7, h3_res8, h3_res9, actual_delivery_mins, is_late FROM orders LIMIT 50000"),
            conn,
        )
    hubs_df = generate_hubs_df()
    riders_df = generate_riders_df(hubs_df)
    just_df, fig_p = build_resolution_justification(sample_orders, hubs_df, riders_df)
    map_p = build_h3_hex_heatmap(sample_orders, hubs_df, riders_df)
    print(just_df[["h3_resolution", "hex_area_km2", "edge_length_m", "active_lahore_cells", "mean_daily_orders_per_cell"]].to_string(index=False))
    print(f"  Saved chart -> {fig_p}")
    print(f"  Saved map   -> {map_p}")


def step_address(enable_nominatim: bool = True, use_llm: bool = True) -> None:
    print("\n=== [Task 3] AI Address Intelligence & 200-Address Evaluation ===")
    _, metrics, fig_p, map_p = evaluate_200_addresses(
        enable_nominatim=enable_nominatim,
        use_llm=use_llm,
        save_to_db=True,
    )
    print(json.dumps(metrics, indent=2))
    print(f"  Saved chart -> {fig_p}")
    print(f"  Saved map   -> {map_p}")


def step_simulate(days: int = 60, avg_daily_orders: int = 25000) -> None:
    print(f"\n=== [Task 4] Synthetic Data Generator ({days} days x ~{avg_daily_orders:,}/day) ===")
    ver = check_postgis_version()
    print(f"  Connected to PostGIS: {ver}")
    sim_summary = run_simulation_and_load_postgis(days=days, avg_daily_orders=avg_daily_orders)
    print(json.dumps(sim_summary, indent=2))


def step_eda() -> None:
    print("\n=== [Task 5] Geospatial Exploratory Data Analysis ===")
    insights = generate_all_day1_eda()
    for k, v in insights.items():
        if k.endswith("_insight"):
            print(f"  * {k}: {v}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Day 1 RaftarExpress Geospatial Pipeline")
    parser.add_argument(
        "--step",
        choices=["all", "routing", "simulate", "h3", "address", "eda"],
        default="all",
        help="Pipeline stage to execute",
    )
    parser.add_argument("--days", type=int, default=60, help="Number of days to simulate (default: 60)")
    parser.add_argument("--daily-orders", type=int, default=25000, help="Average daily orders (default: 25000)")
    parser.add_argument("--skip-nominatim", action="store_true", help="Offline OSM-gazetteer-only geocoding")
    args = parser.parse_args()

    if args.step in ("all", "routing"):
        step_routing()
    if args.step in ("all", "simulate"):
        step_simulate(days=args.days, avg_daily_orders=args.daily_orders)
    if args.step in ("all", "h3"):
        step_h3()
    if args.step in ("all", "address"):
        step_address(enable_nominatim=not args.skip_nominatim, use_llm=True)
    if args.step in ("all", "eda"):
        step_eda()

    print("\n[Day 1 Pipeline] Completed successfully!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
