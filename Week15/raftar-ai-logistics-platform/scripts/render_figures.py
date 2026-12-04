"""Redraw every report figure from persisted results, without retraining.

Most figures read data/processed directly. A few need arrays the pipelines do not
store (COD scores, rider waits, the citywide forecast series); those are recomputed
from the saved models or PostGIS, and checked against the saved metrics first so a
redraw can never quietly show different numbers.

    python scripts/render_figures.py            # all figures
    python scripts/render_figures.py d2 d3      # only some days
"""

from __future__ import annotations

import json
import sys
import warnings

import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.viz import figures as F

warnings.filterwarnings("ignore")
P = settings.processed_dir


def _csv(name: str) -> pd.DataFrame:
    return pd.read_csv(P / name)


def _json(name: str) -> dict:
    return json.loads((P / name).read_text(encoding="utf-8"))


def _check(label: str, got: float, want: float, tol: float) -> None:
    if abs(got - want) > tol:
        raise SystemExit(f"[render_figures] {label}: recomputed {got} but saved metrics say {want}. Not redrawing.")
    print(f"  ok  {label}: {got} (saved {want})")


def day1() -> None:
    from sqlalchemy import text

    from raftar.db import get_sqlalchemy_engine

    print(F.circuity(_csv("day1_circuity_comparison.csv")))
    print(F.h3_tradeoff(_csv("day1_h3_resolution_justification.csv")))
    print(F.address_eval(_csv("address_eval_200_results.csv"), _json("day1_address_eval_metrics.json")))

    # same query as raftar.eda.day1_maps (not persisted there)
    with get_sqlalchemy_engine().connect() as conn:
        refusal = pd.read_sql(text("""
            SELECT
                CASE
                    WHEN eta_error_mins <= 5 THEN 'On-Time (<= +5m)'
                    WHEN eta_error_mins <= 15 THEN 'Mild Delay (+5..15m)'
                    WHEN eta_error_mins <= 25 THEN 'Late (+15..25m)'
                    ELSE 'Severe Late (> +25m)'
                END AS delay_bucket,
                CASE WHEN address_confidence < 0.50 THEN 'Low Conf (<0.50)' ELSE 'Good Conf (>=0.50)' END AS addr_tier,
                COUNT(*) AS cod_orders,
                ROUND((AVG(CASE WHEN is_cod_refused THEN 1.0 ELSE 0.0 END) * 100.0)::numeric, 2) AS refusal_rate_pct
            FROM orders
            WHERE payment_method = 'COD'
            GROUP BY 1, 2
        """), conn)
    refusal["refusal_rate_pct"] = refusal["refusal_rate_pct"].astype(float)
    print(F.eda_summary(_csv("eda_area_delivery_summary.csv"), refusal, _csv("eda_rider_utilization.csv"),
                        _csv("eda_hourly_regimes.csv")))


def day2() -> None:
    import joblib
    import lightgbm as lgb
    from sklearn.metrics import average_precision_score

    from raftar.db import get_sqlalchemy_engine
    from raftar.ml.cod_risk import COD_RISK_FEATURES, _enrich_cod_features
    from raftar.ml.prep_time import _prep_X

    print(F.eta_comparison(_csv("day2_eta_model_comparison.csv"), _csv("day2_eta_feature_importance.csv")))
    print(F.eta_quantile(_csv("day2_eta_quantile_calibration.csv"), _csv("day2_live_eta_examples.csv")))

    # demand: the pipeline persists the last two forecast days to PostGIS
    ts = pd.read_sql(
        "SELECT target_timestamp AS target_ts, SUM(actual_orders) AS actual, "
        "SUM(seasonal_naive_pred) AS naive, SUM(lgbm_pred) AS lgbm "
        "FROM h3_demand_forecasts_24h GROUP BY 1 ORDER BY 1",
        get_sqlalchemy_engine(),
    )
    print(F.demand_wape(_csv("day2_demand_forecast_wape.csv"), ts))

    df = pd.read_parquet(P / "day2_order_features.parquet")

    # COD: saved calibrated model for the weighted curve; the unweighted comparison model
    # is not saved, so it is refit with the pipeline's exact parameters and seed.
    cod_m = _json("day2_cod_risk_metrics.json")
    cod = _enrich_cod_features(df)
    tr, va, te = (cod[cod["split"] == s] for s in ("train", "val", "test"))
    y_tr, y_va = tr["is_cod_refused"].astype(np.int32).to_numpy(), va["is_cod_refused"].astype(np.int32).to_numpy()
    y_te = te["is_cod_refused"].astype(np.int32).to_numpy()
    bundle = joblib.load(settings.models_day2_dir / "cod_risk_lgbm_calibrated.joblib")
    imb_scores = bundle["model"].predict_proba(te[COD_RISK_FEATURES])[:, 1]
    _check("COD weighted PR-AUC", round(float(average_precision_score(y_te, imb_scores)), 4), cod_m["imbalance_lgbm_pr_auc"], 1e-4)
    base_params = dict(n_estimators=500, learning_rate=0.03, num_leaves=31, min_child_samples=200, reg_lambda=10.0,
                       metric="average_precision", colsample_bytree=0.85, subsample=0.85, subsample_freq=1,
                       n_jobs=-1, random_state=42, verbose=-1)
    unw = lgb.LGBMClassifier(**base_params)
    unw.fit(tr[COD_RISK_FEATURES], y_tr, eval_set=[(va[COD_RISK_FEATURES], y_va)],
            callbacks=[lgb.early_stopping(40, first_metric_only=True, verbose=False)])
    unw_scores = unw.predict_proba(te[COD_RISK_FEATURES])[:, 1]
    _check("COD unweighted PR-AUC", round(float(average_precision_score(y_te, unw_scores)), 4), cod_m["unweighted_pr_auc"], 1e-4)
    print(F.cod_pr_tiers(y_te, imb_scores, unw_scores, _csv("day2_cod_risk_tiers.csv"), cod_m))

    import shap

    sample = te[COD_RISK_FEATURES].sample(n=min(5000, len(te)), random_state=42)
    sv = shap.TreeExplainer(bundle["model"]).shap_values(sample)
    sv = sv[1] if isinstance(sv, list) else sv
    top = _csv("day2_cod_shap_importance.csv").iloc[0]
    got = round(float(np.abs(sv[:, COD_RISK_FEATURES.index(top["feature"])]).mean()), 4)
    _check(f"SHAP mean |{top['feature']}|", got, float(top["mean_abs_shap"]), 2e-4)
    print(F.cod_shap(sv, sample))

    # prep-time JIT: saved q38 model + the pipeline's three dispatch rules on the test split
    prep_m = _json("day2_prep_time_metrics.json")
    tm, trm = df["split"] == "test", df["split"] == "train"
    jit = joblib.load(settings.models_day2_dir / "prep_time_jit_q38_lgbm.joblib").predict(_prep_X(df).loc[tm])
    y = df.loc[tm, "prep_wait_mins"].to_numpy(np.float32)
    t = df.loc[tm, "rider_to_hub_mins"].to_numpy(np.float32)
    med = df.loc[trm].groupby("hub_id")["prep_wait_mins"].median().to_dict()
    base = df.loc[tm, "hub_id"].map(med).fillna(float(np.median(df.loc[trm, "prep_wait_mins"]))).to_numpy(np.float32)
    s_arr = np.maximum(0.0, base - t - 1.5) + t
    m_arr = np.maximum(0.0, jit - t - 1.0) + t
    waits = dict(
        naive_wait=np.maximum(0.0, y - t), static_wait=np.maximum(0.0, y - s_arr), ml_wait=np.maximum(0.0, y - m_arr),
        naive_food=np.maximum(0.0, t - y), static_food=np.maximum(0.0, s_arr - y), ml_food=np.maximum(0.0, m_arr - y),
    )
    _check("immediate rider wait", round(float(waits["naive_wait"].mean()), 2), prep_m["naive_avg_rider_wait_mins"], 0.005)
    _check("static-hold rider wait", round(float(waits["static_wait"].mean()), 2), prep_m["static_hold_avg_rider_wait_mins"], 0.005)
    _check("model-hold rider wait", round(float(waits["ml_wait"].mean()), 2), prep_m["ml_jit_avg_rider_wait_mins"], 0.005)
    print(F.prep_jit(**waits))


def day3() -> None:
    print(F.vrp_benchmarks(_csv("day3_single_rider_18p_benchmark.csv"), _csv("day3_fleet_md_pdptw_benchmark.csv")))
    print(F.batching_rolling(_json("day3_rolling_batching_metrics.json")))
    print(F.pareto(_csv("day3_pareto_tradeoff.csv")))


def day4() -> None:
    twin = _json("day4_twin_validation.json")
    print(F.twin_validation(pd.DataFrame(twin["daily_trajectory"]), _csv("day4_twin_validation_table.csv")))
    print(F.policies_10day(_csv("day4_policy_10day_daily.csv"), _csv("day4_policy_10day_summary.csv")))
    print(F.rl_learning(_csv("day4_rl_learning_curve.csv"), _csv("day4_rl_regime_evaluation.csv")))


def main(argv: list[str]) -> int:
    days = {"d1": day1, "d2": day2, "d3": day3, "d4": day4}
    chosen = argv or list(days)
    for d in chosen:
        print(f"[{d}]")
        days[d]()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
