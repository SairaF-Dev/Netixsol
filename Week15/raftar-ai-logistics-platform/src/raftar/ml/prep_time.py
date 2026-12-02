"""Task 5: Hub/Restaurant Prep-Time Prediction & Just-in-Time (JIT) Rider Dispatch."""

from __future__ import annotations

import json
from pathlib import Path
import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.model_selection import KFold

from raftar.config import settings
from raftar.ml.features import register_model_metrics

PREP_FEATURES = [
    "hub_id",
    "hub_orders_hour",
    "capacity_orders_hr",
    "hub_load_ratio",
    "order_value_pkr",
    "order_hour",
    "hour_sin",
    "hour_cos",
    "day_of_week",
    "is_weekend",
    "is_ramadan",
    "is_iftar_window",
    "is_sehri_window",
    "is_sale_day",
    "is_rain",
]


def _prep_X(df: pd.DataFrame) -> pd.DataFrame:
    X = df[PREP_FEATURES].copy()
    X["hub_id"] = X["hub_id"].astype("category")
    for bcol in ("is_ramadan", "is_sale_day"):
        X[bcol] = X[bcol].astype(np.int8)
    return X


def train_prep_time_and_simulate_jit(df: pd.DataFrame) -> tuple[pd.DataFrame, dict, Path]:
    """
    1. Train LightGBM Prep-Time Predictor (`prep_wait_mins`) + generate out-of-fold
       predictions on Train and causal predictions on Val/Test (`pred_prep_mins`) so
       downstream ETA models never leak realized prep times.
    2. Simulate Immediate Dispatch vs Just-in-Time (JIT) Rider Dispatch on unseen Test split
       and quantify rider waiting minutes & daily fleet-hours saved.
    """
    df = df.copy()
    train_mask = df["split"] == "train"
    val_mask = df["split"] == "val"
    test_mask = df["split"] == "test"

    X_all = _prep_X(df)
    y_all = df["prep_wait_mins"].to_numpy(dtype=np.float32)

    X_train, y_train = X_all.loc[train_mask], y_all[train_mask]
    X_val, y_val = X_all.loc[val_mask], y_all[val_mask]
    X_test, y_test = X_all.loc[test_mask], y_all[test_mask]

    lgb_params = {
        "objective": "regression_l1",
        "n_estimators": 450,
        "learning_rate": 0.05,
        "num_leaves": 63,
        "subsample_for_bin": 100_000,
        "min_child_samples": 60,
        "n_jobs": -1,
        "random_state": 42,
        "verbose": -1,
    }

    # Out-of-fold predictions on Train so Task 1 & 2 ETA training sees realistic predicted prep error
    oof_preds = np.zeros(len(X_train), dtype=np.float32)
    kf = KFold(n_splits=4, shuffle=True, random_state=42)
    for tr_idx, va_idx in kf.split(X_train):
        fold_model = lgb.LGBMRegressor(**lgb_params)
        fold_model.fit(
            X_train.iloc[tr_idx],
            y_train[tr_idx],
            eval_set=[(X_train.iloc[va_idx], y_train[va_idx])],
            callbacks=[lgb.early_stopping(30, verbose=False)],
        )
        oof_preds[va_idx] = fold_model.predict(X_train.iloc[va_idx]).astype(np.float32)

    # Final model fit on full Train with Val early stopping
    final_model = lgb.LGBMRegressor(**lgb_params)
    final_model.fit(
        X_train,
        y_train,
        eval_set=[(X_val, y_val)],
        callbacks=[lgb.early_stopping(35, verbose=False)],
    )
    joblib.dump(final_model, settings.models_day2_dir / "prep_time_lgbm.joblib")

    # Also train a slightly conservative P35 quantile dispatch model so food rarely waits for rider!
    jit_q_model = lgb.LGBMRegressor(
        **{**lgb_params, "objective": "quantile", "alpha": 0.38}
    )
    jit_q_model.fit(
        X_train,
        y_train,
        eval_set=[(X_val, y_val)],
        callbacks=[lgb.early_stopping(35, verbose=False)],
    )
    joblib.dump(jit_q_model, settings.models_day2_dir / "prep_time_jit_q38_lgbm.joblib")

    val_preds = final_model.predict(X_val).astype(np.float32)
    test_preds = final_model.predict(X_test).astype(np.float32)
    test_jit_preds = jit_q_model.predict(X_test).astype(np.float32)

    df.loc[train_mask, "pred_prep_mins"] = oof_preds
    df.loc[val_mask, "pred_prep_mins"] = val_preds
    df.loc[test_mask, "pred_prep_mins"] = test_preds

    # Baseline comparison: Hub Static Median Prep Time
    hub_medians = df.loc[train_mask].groupby("hub_id")["prep_wait_mins"].median().to_dict()
    global_med = float(np.median(y_train))
    baseline_test = df.loc[test_mask, "hub_id"].map(hub_medians).fillna(global_med).to_numpy(dtype=np.float32)

    baseline_mae = float(np.mean(np.abs(y_test - baseline_test)))
    lgbm_mae = float(np.mean(np.abs(y_test - test_preds)))

    # =========================================================================
    # Dispatch Policy Simulation on Test Split: Immediate vs ML Just-in-Time
    # =========================================================================
    t_to_hub = df.loc[test_mask, "rider_to_hub_mins"].to_numpy(dtype=np.float32)
    actual_prep = y_test

    # Policy A: Naive Immediate Dispatch (assign & send rider at t=0 -> arrives at t_to_hub)
    naive_rider_wait = np.maximum(0.0, actual_prep - t_to_hub)
    naive_food_wait = np.maximum(0.0, t_to_hub - actual_prep)

    # Policy B: Static Buffer Hold (hold based on hub median prep - 1.5m buffer)
    static_hold = np.maximum(0.0, baseline_test - t_to_hub - 1.5)
    static_arrival = static_hold + t_to_hub
    static_rider_wait = np.maximum(0.0, actual_prep - static_arrival)
    static_food_wait = np.maximum(0.0, static_arrival - actual_prep)

    # Policy C: ML Just-in-Time Dispatch (hold = max(0, pred_q38_prep - t_to_hub - 1.0m safety buffer))
    safety_buffer_mins = 1.0
    ml_hold = np.maximum(0.0, test_jit_preds - t_to_hub - safety_buffer_mins)
    ml_arrival = ml_hold + t_to_hub
    ml_rider_wait = np.maximum(0.0, actual_prep - ml_arrival)
    ml_food_wait = np.maximum(0.0, ml_arrival - actual_prep)

    wait_saved_vs_immediate = float(np.mean(naive_rider_wait - ml_rider_wait))
    fleet_hours_saved_vs_immediate = wait_saved_vs_immediate * 25_000.0 / 60.0

    # Incremental ML JIT gain strictly above Simple Static Hub-Median Hold (Policy B -> Policy C)
    wait_saved_vs_static = float(np.mean(static_rider_wait - ml_rider_wait))
    fleet_hours_saved_vs_static = wait_saved_vs_static * 25_000.0 / 60.0

    metrics = {
        "hub_median_baseline_mae_mins": round(baseline_mae, 3),
        "lgbm_prep_mae_mins": round(lgbm_mae, 3),
        "mae_improvement_pct": round((1.0 - lgbm_mae / baseline_mae) * 100.0, 2),
        "naive_avg_rider_wait_mins": round(float(np.mean(naive_rider_wait)), 2),
        "static_hold_avg_rider_wait_mins": round(float(np.mean(static_rider_wait)), 2),
        "ml_jit_avg_rider_wait_mins": round(float(np.mean(ml_rider_wait)), 2),
        # Incremental ML savings vs Simple Static Hold (honest ML attribution)
        "vs_static_hold_wait_saved_mins_per_order": round(wait_saved_vs_static, 2),
        "vs_static_hold_wait_reduction_pct": round((1.0 - float(np.mean(ml_rider_wait)) / max(float(np.mean(static_rider_wait)), 0.01)) * 100.0, 1),
        "vs_static_hold_daily_fleet_hours_saved": round(fleet_hours_saved_vs_static, 1),
        "vs_static_hold_fte_riders_unlocked": round(fleet_hours_saved_vs_static / 8.0, 1),
        # Total policy savings vs Naive Immediate Dispatch (0-hold legacy baseline)
        "avg_rider_wait_saved_mins_per_order": round(wait_saved_vs_immediate, 2),
        "rider_wait_reduction_pct": round((1.0 - float(np.mean(ml_rider_wait)) / max(float(np.mean(naive_rider_wait)), 0.01)) * 100.0, 1),
        "daily_fleet_hours_saved_at_25k_orders": round(fleet_hours_saved_vs_immediate, 1),
        "equivalent_fte_riders_unlocked": round(fleet_hours_saved_vs_immediate / 8.0, 1),
        "naive_avg_food_wait_mins": round(float(np.mean(naive_food_wait)), 2),
        "static_hold_avg_food_wait_mins": round(float(np.mean(static_food_wait)), 2),
        "ml_jit_avg_food_wait_mins": round(float(np.mean(ml_food_wait)), 2),
        "pct_orders_food_waits_over_3m": round(float(np.mean(ml_food_wait > 3.0) * 100.0), 2),
    }

    register_model_metrics("task5_prep_time", "Hub_Median_Baseline", {"mae_mins": round(baseline_mae, 3)})
    register_model_metrics("task5_prep_time", "LightGBM_Prep_JIT", metrics)
    (settings.processed_dir / "day2_prep_time_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    # Plot Prep-Time & JIT Rider Wait Savings
    fig, axes = plt.subplots(1, 2, figsize=(12.8, 5.0), dpi=140)
    ax1, ax2 = axes

    policies = ["Immediate\nDispatch", "Static Median\nHold", "LightGBM JIT\nDispatch"]
    r_waits = [float(np.mean(naive_rider_wait)), float(np.mean(static_rider_wait)), float(np.mean(ml_rider_wait))]
    f_waits = [float(np.mean(naive_food_wait)), float(np.mean(static_food_wait)), float(np.mean(ml_food_wait))]

    x = np.arange(len(policies))
    b1 = ax1.bar(x - 0.18, r_waits, width=0.35, color="#ea580c", label="Rider Idle Wait at Hub (min)")
    b2 = ax1.bar(x + 0.18, f_waits, width=0.35, color="#0284c7", label="Food Shelf Wait for Rider (min)")
    ax1.set_xticks(x)
    ax1.set_xticklabels(policies)
    ax1.set_ylabel("Mean Minutes per Order")
    ax1.set_title(
        f"ML JIT Saves {wait_saved_vs_static:.2f}m/ord vs Fixed Hold ({fleet_hours_saved_vs_static / 8.0:.1f} FTEs; {wait_saved_vs_immediate:.2f}m vs Immediate)",
        fontsize=9.5,
    )
    ax1.legend()
    ax1.grid(alpha=0.25, axis="y")
    for bar in list(b1) + list(b2):
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.08, f"{bar.get_height():.2f}m", ha="center", fontsize=8.5)

    # Distribution of Rider Wait: Naive vs ML JIT
    bins = np.linspace(0, 22, 36)
    ax2.hist(np.clip(naive_rider_wait, 0, 22), bins=bins, alpha=0.55, color="#ea580c", label=f"Immediate Dispatch (Mean {np.mean(naive_rider_wait):.1f}m)", density=True)
    ax2.hist(np.clip(ml_rider_wait, 0, 22), bins=bins, alpha=0.65, color="#16a34a", label=f"ML JIT Dispatch (Mean {np.mean(ml_rider_wait):.1f}m)", density=True)
    ax2.set_xlabel("Rider Waiting Time at Hub Counter (mins)")
    ax2.set_ylabel("Density")
    ax2.set_title("Shift in Rider Counter Waiting Time Distribution")
    ax2.legend()
    ax2.grid(alpha=0.25)

    plt.tight_layout()
    fig_path = settings.figures_day2_dir / "06_prep_time_jit_dispatch_savings.png"
    fig.savefig(fig_path)
    plt.close(fig)

    # Persist updated feature store with `pred_prep_mins` column for Tasks 1 & 2!
    df.to_parquet(settings.processed_dir / "day2_order_features.parquet", index=False)
    return df, metrics, fig_path
