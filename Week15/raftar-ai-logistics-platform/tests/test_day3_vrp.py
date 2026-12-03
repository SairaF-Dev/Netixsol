"""Automated pytest suite for Week 15 Day 3 Route Optimization & OR-Tools VRP."""

from __future__ import annotations

import json
import pandas as pd
from sqlalchemy import text

from raftar.config import settings
from raftar.db import get_sqlalchemy_engine


def test_formulation_document_completeness():
    doc_path = settings.project_root / "docs" / "day3_vrp_formulation.md"
    assert doc_path.exists()
    content = doc_path.read_text(encoding="utf-8")
    for required_term in ("CVRP", "VRPTW", "PDPTW", "MDVRP", "NP-hard", "25\\text{ kg}"):
        assert required_term in content


def test_single_rider_18p_target_and_constraints():
    df = pd.read_csv(settings.processed_dir / "day3_single_rider_18p_benchmark.csv").set_index("method")
    base_km = float(df.loc["Rider_Chosen_Order", "total_road_km"])
    nn_km = float(df.loc["Nearest_Neighbour", "total_road_km"])
    two_opt_km = float(df.loc["Two_Opt_Local_Search", "total_road_km"])
    gls_km = float(df.loc["ORTools_GuidedLocalSearch", "total_road_km"])
    km_saved_pct = float(df.loc["ORTools_GuidedLocalSearch", "km_saved_vs_baseline_pct"])

    # Monotonic improvement across unconstrained distance heuristics + >= 15% target & 100% Express SLA!
    assert two_opt_km <= nn_km + 1e-4
    assert gls_km < base_km * 0.85
    assert km_saved_pct >= 15.0, f"Expected >=15% km reduction, got {km_saved_pct}%"
    assert float(df.loc["ORTools_GuidedLocalSearch", "max_bike_load_kg"]) <= 25.0
    assert float(df.loc["ORTools_GuidedLocalSearch", "express_on_time_pct"]) == 100.0


def test_fleet_md_pdptw_and_postgis_persistence():
    df = pd.read_csv(settings.processed_dir / "day3_fleet_md_pdptw_benchmark.csv").set_index("method")
    km_saved_pct = float(df.loc["ORTools_GuidedLocalSearch", "km_saved_vs_baseline_pct"])
    assert km_saved_pct >= 15.0, f"Expected >=15% fleet km reduction, got {km_saved_pct}%"
    assert float(df.loc["ORTools_GuidedLocalSearch", "max_bike_load_kg"]) <= 25.0

    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        b_cnt = conn.execute(text("SELECT COUNT(*) FROM dispatch_benchmarks")).scalar_one()
        s_cnt = conn.execute(text("SELECT COUNT(*) FROM dispatch_route_stops")).scalar_one()
        assert b_cnt >= 10
        assert s_cnt >= 150


def test_directional_batching_and_rolling_horizon_stability():
    m = json.loads((settings.processed_dir / "day3_rolling_batching_metrics.json").read_text())
    assert m["directional_batching"]["batching_km_saved_pct"] > 5.0
    assert m["mid_route_cancellations_handled"] >= 3
    assert m["doorstep_failures_retained_on_bike"] >= 2
    assert m["stability_locked_churn_pct"] < m["unconstrained_churn_pct"]


def test_fairness_breaks_cod_gate_and_pareto():
    summary = json.loads((settings.processed_dir / "day3_fairness_summary.json").read_text())
    assert summary["fair_policy_gini"] < summary["pure_min_km_gini"]
    assert summary["cod_confirmation_gate"]["unconfirmed_held_before_dispatch"] >= 3
    assert (settings.figures_day3_dir / "04_cost_ontime_fairness_tradeoff.png").exists()
