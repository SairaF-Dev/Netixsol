"""Task 1: Point ETA Benchmark — OSRM Baseline vs Linear Regression, LightGBM & XGBoost."""

from __future__ import annotations

import json
from pathlib import Path
import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
import xgboost as xgb

from raftar.config import settings
from raftar.ml.features import register_model_metrics

NUMERIC_ETA_FEATURES = [
    "road_distance_km",
    "straight_line_km",
    "circuity_ratio",
    "osrm_base_mins",
    "address_confidence",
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
    "hist_traffic_index",
    "pred_prep_mins",
    "hub_load_ratio",
    "rider_hist_avg_mins",
    "rider_hist_late_rate",
    "rider_hist_km_per_min",
    "stops_before",
]

CAT_ETA_FEATURES = ["hub_id", "vehicle_type", "experience_tier"]
ALL_ETA_FEATURES = NUMERIC_ETA_FEATURES + CAT_ETA_FEATURES


def _evaluate_predictions(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    abs_err = np.abs(y_true - y_pred)
    return {
        "mae_mins": round(float(np.mean(abs_err)), 3),
        "rmse_mins": round(float(np.sqrt(np.mean((y_true - y_pred) ** 2))), 3),
        "median_ae_mins": round(float(np.median(abs_err)), 3),
        "pct_within_5m": round(float(np.mean(abs_err <= 5.0) * 100.0), 2),
        "pct_within_3m": round(float(np.mean(abs_err <= 3.0) * 100.0), 2),
        "mean_bias_mins": round(float(np.mean(y_pred - y_true)), 3),
    }


def _prepare_tree_frame(df: pd.DataFrame) -> pd.DataFrame:
    X = df[ALL_ETA_FEATURES].copy()
    for bcol in ("is_ramadan", "is_sale_day"):
        X[bcol] = X[bcol].astype(np.int8)
    for ccol in CAT_ETA_FEATURES:
        X[ccol] = X[ccol].astype("category")
    return X


def train_and_benchmark_eta_models(df: pd.DataFrame) -> tuple[pd.DataFrame, dict, Path]:
    """
    Train and evaluate Point ETA estimators on unseen Test orders:
      1. Legacy Straight-Line Formula (Day 1 baseline)
      2. OSRM Static Baseline (OSRM un-congested road mins + train median overhead)
      3. Linear Regression (Ridge with one-hot + standardized features)
      4. LightGBM Regressor
      5. XGBoost Regressor (hist)
    """
    train_df = df[df["split"] == "train"]
    val_df = df[df["split"] == "val"]
    test_df = df[df["split"] == "test"]

    y_train = train_df["actual_delivery_mins"].to_numpy(dtype=np.float32)
    y_val = val_df["actual_delivery_mins"].to_numpy(dtype=np.float32)
    y_test = test_df["actual_delivery_mins"].to_numpy(dtype=np.float32)

    results_rows = []
    test_preds_dict: dict[str, np.ndarray] = {}

    # 1. Legacy Straight-Line ETA (RaftarExpress old formula)
    legacy_pred = test_df["promised_eta_mins"].to_numpy(dtype=np.float32)
    test_preds_dict["Legacy_StraightLine"] = legacy_pred

    # 2. OSRM Baseline (OSRM road base time + static median non-drive overhead on train)
    osrm_overhead = float(np.median(y_train - train_df["osrm_base_mins"].to_numpy(dtype=np.float32)))
    osrm_pred = test_df["osrm_base_mins"].to_numpy(dtype=np.float32) + osrm_overhead
    test_preds_dict["OSRM_Baseline"] = osrm_pred

    # 3. Linear Regression
    X_tr_lin = train_df[ALL_ETA_FEATURES].copy()
    X_te_lin = test_df[ALL_ETA_FEATURES].copy()
    for bcol in ("is_ramadan", "is_sale_day"):
        X_tr_lin[bcol] = X_tr_lin[bcol].astype(np.float32)
        X_te_lin[bcol] = X_te_lin[bcol].astype(np.float32)

    lin_pipe = Pipeline(
        steps=[
            (
                "prep",
                ColumnTransformer(
                    transformers=[
                        ("num", StandardScaler(), NUMERIC_ETA_FEATURES),
                        ("cat", OneHotEncoder(handle_unknown="ignore"), CAT_ETA_FEATURES),
                    ]
                ),
            ),
            ("reg", Ridge(alpha=2.0)),
        ]
    )
    lin_pipe.fit(X_tr_lin, y_train)
    joblib.dump(lin_pipe, settings.models_day2_dir / "eta_linear_regression.joblib")
    lin_pred = lin_pipe.predict(X_te_lin).astype(np.float32)
    test_preds_dict["Linear_Regression"] = lin_pred

    # 4. LightGBM Regressor (MAE / L1 objective optimizes MAE & +/-5m accuracy directly!)
    X_tr_tree = _prepare_tree_frame(train_df)
    X_va_tree = _prepare_tree_frame(val_df)
    X_te_tree = _prepare_tree_frame(test_df)

    lgbm_model = lgb.LGBMRegressor(
        objective="regression_l1",
        n_estimators=700,
        learning_rate=0.05,
        num_leaves=95,
        min_child_samples=50,
        subsample_for_bin=120_000,
        colsample_bytree=0.88,
        n_jobs=-1,
        random_state=42,
        verbose=-1,
    )
    lgbm_model.fit(
        X_tr_tree,
        y_train,
        eval_set=[(X_va_tree, y_val)],
        callbacks=[lgb.early_stopping(40, verbose=False)],
    )
    joblib.dump(lgbm_model, settings.models_day2_dir / "eta_lightgbm.joblib")
    lgbm_pred = lgbm_model.predict(X_te_tree).astype(np.float32)
    test_preds_dict["LightGBM"] = lgbm_pred

    # 5. XGBoost Regressor (Histogram tree builder + native categorical support)
    xgb_model = xgb.XGBRegressor(
        objective="reg:absoluteerror",
        tree_method="hist",
        enable_categorical=True,
        n_estimators=650,
        learning_rate=0.05,
        max_depth=8,
        min_child_weight=40,
        subsample=0.85,
        colsample_bytree=0.88,
        early_stopping_rounds=35,
        n_jobs=-1,
        random_state=42,
    )
    xgb_model.fit(
        X_tr_tree,
        y_train,
        eval_set=[(X_va_tree, y_val)],
        verbose=False,
    )
    joblib.dump(xgb_model, settings.models_day2_dir / "eta_xgboost.joblib")
    xgb_pred = xgb_model.predict(X_te_tree).astype(np.float32)
    test_preds_dict["XGBoost"] = xgb_pred

    # Evaluate overall & hard segments
    rain_mask = (test_df["is_rain"] == 1).to_numpy()
    messy_mask = (test_df["address_confidence"] < 0.50).to_numpy()
    batch_mask = (test_df["stops_before"] >= 1).to_numpy()

    for model_name, preds in test_preds_dict.items():
        m = _evaluate_predictions(y_test, preds)
        m["rain_mae_mins"] = round(float(np.mean(np.abs(y_test[rain_mask] - preds[rain_mask]))), 3) if rain_mask.any() else None
        m["messy_addr_mae_mins"] = round(float(np.mean(np.abs(y_test[messy_mask] - preds[messy_mask]))), 3) if messy_mask.any() else None
        m["multistop_mae_mins"] = round(float(np.mean(np.abs(y_test[batch_mask] - preds[batch_mask]))), 3) if batch_mask.any() else None
        register_model_metrics("task1_point_eta", model_name, m)
        results_rows.append({"model": model_name, **m})

    comp_df = pd.DataFrame(results_rows)
    comp_df.to_csv(settings.processed_dir / "day2_eta_model_comparison.csv", index=False)

    # Extract LightGBM top feature importances
    imp_df = pd.DataFrame(
        {"feature": ALL_ETA_FEATURES, "importance": lgbm_model.feature_importances_}
    ).sort_values("importance", ascending=False)
    imp_df.to_csv(settings.processed_dir / "day2_eta_feature_importance.csv", index=False)

    summary = {
        "osrm_static_overhead_mins": round(osrm_overhead, 2),
        "models": results_rows,
        "best_model": comp_df.sort_values("mae_mins").iloc[0]["model"],
        "best_mae_mins": float(comp_df["mae_mins"].min()),
        "best_pct_within_5m": float(comp_df["pct_within_5m"].max()),
    }
    (settings.processed_dir / "day2_eta_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # Plot Model Comparison (MAE & % Within +/-5m + Feature Importance)
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.2), dpi=140)
    ax1, ax2 = axes

    x = np.arange(len(comp_df))
    colors = ["#94a3b8", "#64748b", "#0284c7", "#16a34a", "#2563eb"]
    bars = ax1.bar(x - 0.18, comp_df["mae_mins"], width=0.35, color=colors, label="MAE (mins, lower=better)")
    ax1_r = ax1.twinx()
    bars2 = ax1_r.bar(x + 0.18, comp_df["pct_within_5m"], width=0.35, color="#f59e0b", alpha=0.85, label="% Within ±5 min (higher=better)")

    ax1.set_xticks(x)
    ax1.set_xticklabels(comp_df["model"].str.replace("_", "\n"), fontsize=8.5)
    ax1.set_ylabel("Mean Absolute Error (minutes)")
    ax1_r.set_ylabel("% Predictions Within ±5 Minutes")
    ax1_r.set_ylim(0, 105)
    ax1.set_title("Task 1: Point ETA Benchmark (Unseen Test Week)")
    ax1.grid(alpha=0.25, axis="y")
    for b in bars:
        ax1.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.08, f"{b.get_height():.2f}m", ha="center", fontsize=8, fontweight="bold")
    for b in bars2:
        ax1_r.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.2, f"{b.get_height():.1f}%", ha="center", fontsize=8)

    top_imp = imp_df.head(12).iloc[::-1]
    ax2.barh(top_imp["feature"], top_imp["importance"], color="#2563eb")
    ax2.set_xlabel("Split Importance Count (LightGBM)")
    ax2.set_title("Top 12 Predictive Drivers of Lahore Delivery ETA")
    ax2.grid(alpha=0.25, axis="x")

    plt.tight_layout()
    fig_path = settings.figures_day2_dir / "01_eta_model_comparison.png"
    fig.savefig(fig_path)
    plt.close(fig)

    return comp_df, summary, fig_path
