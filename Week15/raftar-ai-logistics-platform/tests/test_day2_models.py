"""Automated pytest suite for Week 15 Day 2 Predictive ML Models."""

from __future__ import annotations

import json
import pandas as pd
from sqlalchemy import text

from raftar.config import settings
from raftar.db import get_sqlalchemy_engine
from raftar.ml.cod_risk import assign_risk_tier_and_action
from raftar.ml.eta_quantile import LiveETATracker, format_customer_eta_range


def test_eta_models_beat_osrm_baseline():
    comp = pd.read_csv(settings.processed_dir / "day2_eta_model_comparison.csv").set_index("model")
    osrm_mae = float(comp.loc["OSRM_Baseline", "mae_mins"])
    lgb_mae = float(comp.loc["LightGBM", "mae_mins"])
    xgb_mae = float(comp.loc["XGBoost", "mae_mins"])
    lin_mae = float(comp.loc["Linear_Regression", "mae_mins"])

    assert lin_mae < osrm_mae
    assert lgb_mae < lin_mae
    assert xgb_mae < lin_mae
    assert float(comp.loc["LightGBM", "pct_within_5m"]) > float(comp.loc["OSRM_Baseline", "pct_within_5m"]) + 10.0


def test_quantile_eta_calibration_and_live_tracker():
    q_metrics = json.loads((settings.processed_dir / "day2_quantile_eta_metrics.json").read_text())
    cov = q_metrics["nominal_vs_empirical_coverage_pct"]
    assert 44.0 <= float(cov["P50_target_50pct"]) <= 56.0
    assert 85.0 <= float(cov["P90_target_90pct"]) <= 95.0

    msg = format_customer_eta_range(26.4, 34.2, is_rain=False)
    assert "min" in msg and "–" in msg

    live_df = pd.read_csv(settings.processed_dir / "day2_live_eta_examples.csv")
    first_order = live_df[live_df["order_id"] == live_df["order_id"].iloc[0]]
    widths = (first_order["remaining_p90_mins"] - first_order["remaining_p50_mins"]).tolist()
    # Uncertainty band shrinks from Order Placed -> Arriving at Street
    assert widths[-1] < widths[0]


def test_h3_demand_forecast_beats_seasonal_naive():
    m = json.loads((settings.processed_dir / "day2_demand_metrics.json").read_text())
    assert m["overall_lightgbm_wape_pct"] < m["overall_seasonal_naive_24h_wape_pct"]
    assert m["active_h3_res8_cells"] >= 700

    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        cnt = conn.execute(text("SELECT COUNT(*) FROM h3_demand_forecasts_24h")).scalar_one()
        assert cnt >= 15_000


def test_cod_risk_pr_auc_shap_and_tiers():
    m = json.loads((settings.processed_dir / "day2_cod_risk_metrics.json").read_text())
    base_rate = m["base_refusal_rate_pct"] / 100.0
    assert m["imbalance_lgbm_pr_auc"] > base_rate * 1.65
    assert m["recall_at_top_10pct"] > 21.0
    assert m["lift_at_top_10pct"] > 2.1
    assert len(m["top_5_shap_features"]) == 5

    tier, action = assign_risk_tier_and_action(0.26)
    assert tier == "CRITICAL" and "Prepayment" in action

    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        pred_cnt = conn.execute(text("SELECT COUNT(*) FROM cod_risk_predictions")).scalar_one()
        reg_cnt = conn.execute(text("SELECT COUNT(*) FROM ml_model_metrics WHERE day_tag = 'day2'")).scalar_one()
        assert pred_cnt >= 30_000
        assert reg_cnt >= 8


def test_prep_time_jit_saves_rider_waiting_time():
    m = json.loads((settings.processed_dir / "day2_prep_time_metrics.json").read_text())
    assert m["lgbm_prep_mae_mins"] < m["hub_median_baseline_mae_mins"]
    assert m["avg_rider_wait_saved_mins_per_order"] > 1.0
    assert m["daily_fleet_hours_saved_at_25k_orders"] > 400.0
