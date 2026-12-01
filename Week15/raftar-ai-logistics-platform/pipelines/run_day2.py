"""Day 2 unified ML pipeline runner for RaftarExpress Week 15 Capstone."""

from __future__ import annotations

import argparse
import json
import sys

from raftar.config import settings
from raftar.db import apply_sql_file
from raftar.ml.cod_risk import train_and_evaluate_cod_risk
from raftar.ml.demand_forecast import train_and_evaluate_h3_demand_forecast
from raftar.ml.eta_models import train_and_benchmark_eta_models
from raftar.ml.eta_quantile import train_quantile_eta_and_calibrate
from raftar.ml.features import load_or_build_order_feature_frame
from raftar.ml.prep_time import train_prep_time_and_simulate_jit


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Day 2 Predictive ML Pipeline")
    parser.add_argument(
        "--step",
        choices=["all", "prep", "eta", "quantile", "demand", "cod"],
        default="all",
        help="Day 2 pipeline stage to run",
    )
    parser.add_argument("--rebuild-features", action="store_true", help="Force re-extracting feature store from PostGIS")
    args = parser.parse_args()

    apply_sql_file(settings.sql_dir / "02_day2_ml_predictions.sql")

    df = None
    if args.step in ("all", "prep", "eta", "quantile", "cod"):
        df = load_or_build_order_feature_frame(force_rebuild=args.rebuild_features)

    if args.step in ("all", "prep"):
        print("\n=== [Task 5] Prep-Time Prediction & Just-in-Time Rider Dispatch ===", flush=True)
        assert df is not None
        df, prep_metrics, fig_p = train_prep_time_and_simulate_jit(df)
        print(json.dumps(prep_metrics, indent=2), flush=True)
        print(f"  Saved figure -> {fig_p}", flush=True)

    if args.step in ("all", "eta"):
        print("\n=== [Task 1] Point ETA Benchmark (OSRM vs LinearReg, LightGBM & XGBoost) ===", flush=True)
        assert df is not None
        if "pred_prep_mins" not in df.columns:
            df, _, _ = train_prep_time_and_simulate_jit(df)
        comp_df, _, fig_p = train_and_benchmark_eta_models(df)
        print(comp_df.to_string(index=False), flush=True)
        print(f"  Saved figure -> {fig_p}", flush=True)

    if args.step in ("all", "quantile"):
        print("\n=== [Task 2] Probabilistic Quantile ETA (P10/P50/P90), Calibration & Live Tracker ===", flush=True)
        assert df is not None
        if "pred_prep_mins" not in df.columns:
            df, _, _ = train_prep_time_and_simulate_jit(df)
        calib_df, q_metrics, fig_p = train_quantile_eta_and_calibrate(df)
        print(calib_df.to_string(index=False), flush=True)
        print("  Sample customer promises:", json.dumps(q_metrics["sample_customer_messages"][:3], indent=2), flush=True)
        print(f"  Saved figure -> {fig_p}", flush=True)
        # Reload enriched parquet with eta_p50_mins & eta_p90_mins
        df = load_or_build_order_feature_frame(force_rebuild=False)

    if args.step in ("all", "demand"):
        print("\n=== [Task 3] 24-Hour H3 Hexagon Demand Forecasting (Seasonal Naive vs LightGBM) ===", flush=True)
        wape_df, _, fig_p = train_and_evaluate_h3_demand_forecast()
        print(wape_df.to_string(index=False), flush=True)
        print(f"  Saved figure -> {fig_p}", flush=True)

    if args.step in ("all", "cod"):
        print("\n=== [Task 4] COD Failed-Delivery Risk Classifier, SHAP & Action Tiers ===", flush=True)
        assert df is not None
        if "eta_p90_mins" not in df.columns:
            train_quantile_eta_and_calibrate(df)
            df = load_or_build_order_feature_frame(force_rebuild=False)
        tier_df, cod_metrics, pr_fig, shap_fig = train_and_evaluate_cod_risk(df)
        print(
            f"  PR-AUC={cod_metrics['imbalance_lgbm_pr_auc']:.4f} | "
            f"Recall@Top10%={cod_metrics['recall_at_top_10pct']:.2f}% | "
            f"Lift@Top10%={cod_metrics['lift_at_top_10pct']:.2f}x",
            flush=True,
        )
        print(tier_df[["risk_tier", "orders_count", "mean_pred_prob_pct", "empirical_refusal_rate_pct", "share_of_all_refusals_pct", "est_protected_gmv_pkr_per_week"]].to_string(index=False), flush=True)
        print(f"  Saved figures -> {pr_fig.name}, {shap_fig.name}", flush=True)

    print("\n[Day 2 ML Pipeline] Completed successfully!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
