"""Day 3 unified Operations Research & VRP pipeline runner for RaftarExpress."""

from __future__ import annotations

import argparse
import json
import sys
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.db import apply_sql_file, get_psycopg_conn
from raftar.dispatch.baselines import (
    solve_nearest_neighbour_baseline,
    solve_rider_chosen_baseline,
    solve_two_opt_baseline,
)
from raftar.dispatch.fairness_constraints import run_fairness_and_pareto_sweep
from raftar.dispatch.ortools_vrp import (
    benchmark_ortools_strategies,
    build_route_comparison_map,
    solve_ortools_vrp,
)
from raftar.dispatch.rolling_horizon import simulate_rolling_horizon_reoptimization
from raftar.dispatch.scenarios import (
    SolutionSummary,
    VRPScenario,
    build_multi_hub_fleet_scenario,
    build_single_rider_18_parcel_scenario,
    persist_benchmark_to_postgis,
)


def _persist_route_stops(run_tag: str, scenario: VRPScenario, sol: SolutionSummary) -> None:
    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM dispatch_route_stops WHERE run_tag = %s;", (run_tag,))
            for r in sol.routes:
                if r.stops_count == 0:
                    continue
                for seq_i, (nid, arr_m, kg) in enumerate(
                    zip(r.stop_indices, r.arrival_mins, r.cumulative_loads_kg)
                ):
                    nd = scenario.nodes[nid]
                    is_ot = arr_m <= nd.deadline_min + 1e-5
                    cur.execute(
                        """
                        INSERT INTO dispatch_route_stops (
                            run_tag, rider_id, stop_seq, node_type, order_id,
                            lat, lon, arrival_min, deadline_min, cumulative_kg, is_on_time, stop_geom
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
                        )
                        """,
                        (
                            run_tag, r.rider_id, seq_i, nd.node_type, nd.order_id,
                            nd.lat, nd.lon, arr_m, nd.deadline_min, kg, is_ot, nd.lon, nd.lat,
                        ),
                    )
        conn.commit()


def _summaries_to_df(sols: list[SolutionSummary], base_km: float) -> pd.DataFrame:
    rows = []
    for s in sols:
        rows.append(
            {
                "scenario": s.scenario_name,
                "method": s.method_name,
                "vehicles_used": s.vehicles_used,
                "stops_served": s.stops_served,
                "total_road_km": s.total_road_km,
                "km_saved_vs_baseline_pct": round((1.0 - s.total_road_km / max(base_km, 0.01)) * 100.0, 2),
                "total_time_mins": s.total_time_mins,
                "on_time_pct": s.on_time_pct,
                "express_on_time_pct": s.express_on_time_pct,
                "max_bike_load_kg": s.max_bike_load_kg,
                "workload_gini": s.workload_gini,
                "solve_ms": s.solve_ms,
            }
        )
    return pd.DataFrame(rows)


def run_baselines_and_ortools() -> dict:
    print("\n=== [Tasks 2 & 3] Baselines vs. Google OR-Tools VRP ===", flush=True)

    # 1. Single-Rider 18-Parcel Benchmark (Prompt Canonical Case)
    scen_18 = build_single_rider_18_parcel_scenario()
    b1_rider = solve_rider_chosen_baseline(scen_18)
    b1_nn = solve_nearest_neighbour_baseline(scen_18)
    b1_2opt = solve_two_opt_baseline(scen_18)
    ort_strats_18 = benchmark_ortools_strategies(scen_18, time_limit_sec=1.5)
    best_18 = ort_strats_18[-1]  # ORTools_GuidedLocalSearch

    all_18 = [b1_rider, b1_nn, b1_2opt] + ort_strats_18
    for s in all_18:
        persist_benchmark_to_postgis(s, baseline_km=b1_rider.total_road_km)
    _persist_route_stops("single_18p_baseline", scen_18, b1_rider)
    _persist_route_stops("single_18p_ortools_gls", scen_18, best_18)

    df_18 = _summaries_to_df(all_18, base_km=b1_rider.total_road_km)
    df_18.to_csv(settings.processed_dir / "day3_single_rider_18p_benchmark.csv", index=False)
    print("\n--- Scenario A: Single Rider (18 Parcels, 3 Pre-1PM Express, 25kg Limit) ---", flush=True)
    print(df_18[["method", "total_road_km", "km_saved_vs_baseline_pct", "total_time_mins", "on_time_pct", "express_on_time_pct", "max_bike_load_kg"]].to_string(index=False), flush=True)

    map_18 = build_route_comparison_map(scen_18, b1_rider, best_18, "01_single_rider_18p_routes.html")

    # 2. Multi-Hub Fleet Wave (`MD-PDPTW`: 4 Hubs, 16 Riders, 128 Deliveries + 8 Pickup-Delivery Pairs)
    scen_fleet = build_multi_hub_fleet_scenario()
    f_rider = solve_rider_chosen_baseline(scen_fleet)
    f_nn = solve_nearest_neighbour_baseline(scen_fleet)
    f_2opt = solve_two_opt_baseline(scen_fleet)
    ort_strats_fleet = benchmark_ortools_strategies(scen_fleet, time_limit_sec=2.5)
    best_fleet = ort_strats_fleet[-1]

    all_fleet = [f_rider, f_nn, f_2opt] + ort_strats_fleet
    for s in all_fleet:
        persist_benchmark_to_postgis(s, baseline_km=f_rider.total_road_km)
    _persist_route_stops("fleet_md_pdptw_ortools_gls", scen_fleet, best_fleet)

    df_fleet = _summaries_to_df(all_fleet, base_km=f_rider.total_road_km)
    df_fleet.to_csv(settings.processed_dir / "day3_fleet_md_pdptw_benchmark.csv", index=False)
    print("\n--- Scenario B: Multi-Hub Fleet Wave (16 Riders, 4 Hubs, CVRP+VRPTW+PDPTW) ---", flush=True)
    print(df_fleet[["method", "total_road_km", "km_saved_vs_baseline_pct", "total_time_mins", "on_time_pct", "express_on_time_pct", "solve_ms"]].to_string(index=False), flush=True)

    map_fleet = build_route_comparison_map(scen_fleet, f_rider, best_fleet, "02_fleet_multi_hub_routes.html")

    # Plot Benchmark Figures
    _plot_vrp_benchmarks(df_18, df_fleet)

    # Extrapolate to full 800-rider / 25,000-order daily Lahore scale
    fleet_km_saved_pct = float(df_fleet.loc[df_fleet["method"] == "ORTools_GuidedLocalSearch", "km_saved_vs_baseline_pct"].iloc[0])
    single_km_saved_pct = float(df_18.loc[df_18["method"] == "ORTools_GuidedLocalSearch", "km_saved_vs_baseline_pct"].iloc[0])
    scale_factor_to_25k = 25_000.0 / max(best_fleet.stops_served, 1)
    daily_km_saved_800 = (f_rider.total_road_km - best_fleet.total_road_km) * scale_factor_to_25k
    daily_fuel_pkr_saved = daily_km_saved_800 * 28.0

    summary = {
        "single_rider_18p_baseline_km": b1_rider.total_road_km,
        "single_rider_18p_ortools_km": best_18.total_road_km,
        "single_rider_km_saved_pct": single_km_saved_pct,
        "fleet_wave_baseline_km": f_rider.total_road_km,
        "fleet_wave_ortools_km": best_fleet.total_road_km,
        "fleet_wave_km_saved_pct": fleet_km_saved_pct,
        "target_15pct_achieved": bool(single_km_saved_pct >= 15.0 and fleet_km_saved_pct >= 15.0),
        "citywide_800_riders_daily_km_saved": round(daily_km_saved_800, 1),
        "citywide_800_riders_daily_pkr_saved": int(round(daily_fuel_pkr_saved)),
        "maps": [str(map_18), str(map_fleet)],
    }
    (settings.processed_dir / "day3_vrp_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return {"summary": summary, "scen_fleet": scen_fleet}


def _plot_vrp_benchmarks(df_18: pd.DataFrame, df_fleet: pd.DataFrame) -> None:
    # Figure 1: Single-Rider 18-Parcel Comparison
    keep_methods = ["Rider_Chosen_Order", "Nearest_Neighbour", "Two_Opt_Local_Search", "ORTools_Savings_Greedy", "ORTools_GuidedLocalSearch"]
    s1 = df_18[df_18["method"].isin(keep_methods)].copy()

    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.0), dpi=140)
    ax1, ax2 = axes
    x = np.arange(len(s1))
    cols = ["#dc2626", "#f59e0b", "#0284c7", "#6366f1", "#16a34a"]
    bars = ax1.bar(x, s1["total_road_km"], width=0.5, color=cols)
    ax1.axhline(float(s1.iloc[0]["total_road_km"]) * 0.85, color="#111827", linestyle="--", lw=1.6, label="-15% Target Threshold")
    ax1.set_xticks(x)
    ax1.set_xticklabels(s1["method"].str.replace("_", "\n"), fontsize=8)
    ax1.set_ylabel("Total OSRM Road Distance (km)")
    ax1.set_title("Scenario A: Single Rider (18 Parcels, 3 Pre-1PM, 25kg)")
    ax1.legend()
    ax1.grid(alpha=0.25, axis="y")
    for b, pct in zip(bars, s1["km_saved_vs_baseline_pct"]):
        lbl = f"{b.get_height():.1f}km" if pct == 0 else f"{b.get_height():.1f}km\n(-{pct:.1f}%)"
        ax1.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.6, lbl, ha="center", fontsize=8, fontweight="bold")

    # Panel 2: Multi-Hub Fleet Search Strategies Comparison
    ax2.barh(df_fleet["method"], df_fleet["total_road_km"], color="#2563eb", height=0.55)
    ax2.axvline(float(df_fleet.iloc[0]["total_road_km"]) * 0.85, color="#dc2626", linestyle="--", lw=1.6, label="-15% Target")
    ax2.set_xlabel("Total Multi-Hub Fleet Distance (km)")
    ax2.set_title("Scenario B: Multi-Hub Fleet (CVRP + VRPTW + PDPTW)")
    ax2.legend(loc="lower right")
    ax2.grid(alpha=0.25, axis="x")

    plt.tight_layout()
    fig.savefig(settings.figures_day3_dir / "01_vrp_baseline_vs_ortools.png")
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Day 3 Route Optimization & OR-Tools VRP Pipeline")
    parser.add_argument(
        "--step",
        choices=["all", "vrp", "rolling", "fairness"],
        default="all",
        help="Day 3 stage to execute",
    )
    args = parser.parse_args()

    apply_sql_file(settings.sql_dir / "03_day3_dispatch_routes.sql")

    scen_fleet = None
    if args.step in ("all", "vrp"):
        res = run_baselines_and_ortools()
        scen_fleet = res["scen_fleet"]
        print("\n  Summary:", json.dumps(res["summary"], indent=2), flush=True)

    if args.step in ("all", "rolling"):
        print("\n=== [Task 4] Directional Batching & Rolling-Horizon Re-Optimization ===", flush=True)
        _, roll_metrics, fig_r = simulate_rolling_horizon_reoptimization()
        print(json.dumps(roll_metrics, indent=2), flush=True)
        print(f"  Saved figure -> {fig_r}", flush=True)

    if args.step in ("all", "fairness"):
        print("\n=== [Task 5] Fairness, Express, Prayer/Meal Breaks, COD Gate & Pareto ===", flush=True)
        if scen_fleet is None:
            scen_fleet = build_multi_hub_fleet_scenario()
        pareto_df, _, fig_f = run_fairness_and_pareto_sweep(scen_fleet)
        print(pareto_df[["policy", "total_road_km", "cost_per_stop_pkr", "on_time_pct", "express_on_time_pct", "workload_gini", "min_rider_stops", "max_rider_stops"]].to_string(index=False), flush=True)
        print(f"  Saved figure -> {fig_f}", flush=True)

    print("\n[Day 3 VRP Pipeline] Completed successfully!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
