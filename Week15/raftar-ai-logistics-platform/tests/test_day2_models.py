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

    # Verify ETA models are explicitly evaluated on unseen Rain deliveries and beat OSRM in rain
    assert pd.notna(comp.loc["XGBoost", "rain_mae_mins"])
    assert pd.notna(comp.loc["LightGBM", "rain_mae_mins"])
    assert float(comp.loc["XGBoost", "rain_mae_mins"]) < float(comp.loc["OSRM_Baseline", "rain_mae_mins"])
    assert float(comp.loc["LightGBM", "rain_mae_mins"]) < float(comp.loc["OSRM_Baseline", "rain_mae_mins"])


def test_quantile_eta_calibration_and_live_tracker():
    q_metrics = json.loads((settings.processed_dir / "day2_quantile_eta_metrics.json").read_text())
    cov = q_metrics["nominal_vs_empirical_coverage_pct"]
    assert 44.0 <= float(cov["P50_target_50pct"]) <= 56.0
    assert 85.0 <= float(cov["P90_target_90pct"]) <= 95.0

    msg = format_customer_eta_range(26.4, 34.2, is_rain=False)
    assert "min" in msg and "–" in msg
    rain_msg = format_customer_eta_range(26.4, 34.2, is_rain=True)
    assert rain_msg.endswith("(Rain)")

    calib_df = pd.read_csv(settings.processed_dir / "day2_eta_quantile_calibration.csv").set_index("segment")
    assert "Rainy Weather" in calib_df.index
    assert int(calib_df.loc["Rainy Weather", "orders"]) >= 500
    assert 80.0 <= float(calib_df.loc["Rainy Weather", "empirical_p90_cov_pct"]) <= 97.0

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
    assert m["imbalance_lgbm_pr_auc"] > m["unweighted_pr_auc"]
    assert m["imbalance_lgbm_f1_at_05"] > m["unweighted_f1_at_05"] + 0.10
    assert m["best_iteration_trees"] >= 20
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
    # Verify incremental ML JIT gain strictly beats Simple Static Hub-Median Hold!
    assert m["vs_static_hold_wait_saved_mins_per_order"] > 0.40
    assert m["vs_static_hold_daily_fleet_hours_saved"] > 150.0
    assert m["ml_jit_avg_food_wait_mins"] < m["static_hold_avg_food_wait_mins"]
    assert m["avg_rider_wait_saved_mins_per_order"] > 1.0
    assert m["daily_fleet_hours_saved_at_25k_orders"] > 400.0


def test_live_portal_exports_real_trees_with_exact_parity():
    import joblib
    import numpy as np
    from raftar.ml.cod_risk import COD_RISK_FEATURES, _enrich_cod_features
    from raftar.ml.eta_models import _prepare_tree_frame
    from raftar.ml.prep_time import _prep_X

    portal_dir = settings.project_root / "live_portal"
    models_json = json.loads((portal_dir / "data" / "models.json").read_text(encoding="utf-8"))
    index_html = (portal_dir / "index.html").read_text(encoding="utf-8")

    # Ensure hand-written approximations are gone and live GBDT evaluator is wired in
    assert "predictLgbm(MODELS.eta_point" in index_html
    assert "predictLgbm(MODELS.cod_clf" in index_html
    assert "predictLgbm(MODELS.prep_p50" in index_html
    assert "regimeSpec.prep + osrmBase" not in index_html

    def eval_tree(node, row):
        while isinstance(node, list):
            f = node[0]
            go_left = (row[f] <= node[1]) if f >= 0 else (((node[1] >> int(row[~f])) & 1) != 0)
            node = node[2] if go_left else node[3]
        return node

    def pred_exported(spec, mat):
        trees = spec["trees"]
        return np.array([sum(eval_tree(t, r) for t in trees) for r in mat], dtype=np.float64)

    df = pd.read_parquet(settings.processed_dir / "day2_order_features.parquet")
    te = df[df["split"] == "test"].head(120).copy()

    # 1. Verify Point ETA exported tree parity against `eta_lightgbm.joblib`
    X_eta = _prepare_tree_frame(te)
    X_eta_num = X_eta.copy()
    for c_idx, col in enumerate(["hub_id", "vehicle_type", "experience_tier"]):
        cmap = {v: i for i, v in enumerate(models_json["eta_point"]["pandas_categorical"][c_idx])}
        X_eta_num[col] = X_eta_num[col].astype(str).map(cmap)
    eta_lgb = joblib.load(settings.models_day2_dir / "eta_lightgbm.joblib")
    assert np.allclose(pred_exported(models_json["eta_point"], X_eta_num.to_numpy(dtype=float)), eta_lgb.predict(X_eta), atol=0.02)

    # 2. Verify Prep-Time exported tree parity against `prep_time_lgbm.joblib`
    X_prep = _prep_X(te)
    X_prep_num = X_prep.copy()
    pmap = {v: i for i, v in enumerate(models_json["prep_p50"]["pandas_categorical"][0])}
    X_prep_num["hub_id"] = X_prep_num["hub_id"].astype(str).map(pmap)
    prep_lgb = joblib.load(settings.models_day2_dir / "prep_time_lgbm.joblib")
    assert np.allclose(pred_exported(models_json["prep_p50"], X_prep_num.to_numpy(dtype=float)), prep_lgb.predict(X_prep), atol=0.02)

    # 3. Verify COD Risk + Isotonic exported parity against `cod_risk_lgbm_calibrated.joblib`
    cod_te = _enrich_cod_features(te).head(80)
    X_cod = cod_te[COD_RISK_FEATURES].copy()
    X_cod_num = X_cod.copy()
    amap = {v: i for i, v in enumerate(models_json["cod_clf"]["pandas_categorical"][0])}
    X_cod_num["area_name"] = X_cod_num["area_name"].astype(str).map(amap)
    margins = pred_exported(models_json["cod_clf"], X_cod_num.to_numpy(dtype=float))
    raw_probs = 1.0 / (1.0 + np.exp(-margins))
    cal_js = np.interp(raw_probs, models_json["cod_isotonic"]["x"], models_json["cod_isotonic"]["y"])

    cod_bundle = joblib.load(settings.models_day2_dir / "cod_risk_lgbm_calibrated.joblib")
    cal_py = cod_bundle["calibrator"].transform(cod_bundle["model"].predict_proba(X_cod)[:, 1])
    assert np.allclose(cal_js, cal_py, atol=1e-3)
