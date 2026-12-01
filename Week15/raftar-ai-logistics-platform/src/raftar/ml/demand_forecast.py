"""Task 3: 24-Hour H3 Hexagon Hourly Demand Forecasting (Seasonal Naive vs LightGBM)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import h3
import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sqlalchemy import text

from raftar.config import settings
from raftar.db import get_psycopg_conn, get_sqlalchemy_engine
from raftar.ml.features import register_model_metrics


def wape_pct(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Weighted Absolute Percentage Error (%): robust to zero-count H3 hex-hours."""
    denom = float(np.sum(np.abs(y_true)))
    if denom <= 0:
        return 0.0
    return float(np.sum(np.abs(y_true - y_pred)) / denom * 100.0)


def _build_dense_h3_hourly_panel() -> pd.DataFrame:
    """
    Aggregate all 1.48M orders in PostGIS into a complete zero-filled Cartesian grid
    of (active H3 Res-8 hexagon x 1,440 hours across 60 days).
    """
    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        agg_df = pd.read_sql(
            text(
                """
                SELECT
                    order_date,
                    order_hour,
                    h3_res8,
                    COUNT(*)::int AS order_count
                FROM orders
                GROUP BY order_date, order_hour, h3_res8
                """
            ),
            conn,
        )
        cal_df = pd.read_sql(
            text(
                """
                SELECT
                    order_date,
                    order_hour,
                    BOOL_OR(is_ramadan) AS is_ramadan,
                    BOOL_OR(is_sale_day) AS is_sale_day,
                    BOOL_OR(weather_condition = 'Rain') AS is_rain
                FROM orders
                GROUP BY order_date, order_hour
                ORDER BY order_date, order_hour
                """
            ),
            conn,
        )
        hex_hub_df = pd.read_sql(
            text(
                """
                SELECT DISTINCT ON (h3_res8) h3_res8, hub_id
                FROM orders
                GROUP BY h3_res8, hub_id
                ORDER BY h3_res8, COUNT(*) DESC
                """
            ),
            conn,
        )

    # Active urban H3 Res-8 hexagons (>= 20 orders across 60 days)
    hex_totals = agg_df.groupby("h3_res8")["order_count"].sum()
    active_hexes = sorted(hex_totals[hex_totals >= 20].index.tolist())

    cal_df = cal_df.sort_values(["order_date", "order_hour"]).reset_index(drop=True)
    cal_df["time_idx"] = np.arange(len(cal_df), dtype=np.int32)
    cal_df["target_ts"] = pd.to_datetime(cal_df["order_date"].astype(str)) + pd.to_timedelta(cal_df["order_hour"], unit="h")

    # Build Cartesian product: len(active_hexes) x len(cal_df)
    grid = pd.MultiIndex.from_product(
        [active_hexes, cal_df["time_idx"].to_numpy()],
        names=["h3_res8", "time_idx"],
    ).to_frame(index=False)

    grid = grid.merge(cal_df, on="time_idx", how="left")
    grid = grid.merge(
        agg_df[["order_date", "order_hour", "h3_res8", "order_count"]],
        on=["order_date", "order_hour", "h3_res8"],
        how="left",
    )
    grid["order_count"] = grid["order_count"].fillna(0).astype(np.int32)
    grid = grid.merge(hex_hub_df, on="h3_res8", how="left")
    grid = grid.sort_values(["h3_res8", "time_idx"]).reset_index(drop=True)

    # Strictly >= 24h lags so any midnight forecast origin predicts hours +1..+24 causally!
    grp = grid.groupby("h3_res8")["order_count"]
    grid["lag_24h"] = grp.shift(24).astype(np.float32)
    grid["lag_48h"] = grp.shift(48).astype(np.float32)
    grid["lag_72h"] = grp.shift(72).astype(np.float32)
    grid["lag_168h"] = grp.shift(168).astype(np.float32)

    # 7-day rolling same-hour average (average of lag 24, 48, 72, 96, 120, 144, 168)
    same_hr_lags = [grp.shift(24 * d) for d in range(1, 8)]
    grid["roll_7d_same_hr_mean"] = (sum(same_hr_lags) / 7.0).astype(np.float32)
    grid["roll_3d_same_hr_mean"] = ((grid["lag_24h"] + grid["lag_48h"] + grid["lag_72h"]) / 3.0).astype(np.float32)

    # Regime transition indicator (did `is_ramadan` change vs 24h ago?)
    ram_int = grid["is_ramadan"].astype(np.int8)
    grid["ramadan_changed_vs_24h"] = (ram_int != grid.groupby("h3_res8")["is_ramadan"].shift(24).fillna(False).astype(np.int8)).astype(np.int8)

    # Spatial 1-ring H3 neighbor mean of `lag_24h` (captures spillover demand from adjacent cells!)
    active_set = set(active_hexes)
    nbr_map: dict[str, list[str]] = {}
    for cell in active_hexes:
        nbrs = [n for n in h3.grid_disk(cell, 1) if n != cell and n in active_set]
        nbr_map[cell] = nbrs

    piv_lag24 = grid.pivot(index="time_idx", columns="h3_res8", values="lag_24h")
    nbr_vals = {}
    for cell, nbrs in nbr_map.items():
        if nbrs:
            nbr_vals[cell] = piv_lag24[nbrs].mean(axis=1).to_numpy(dtype=np.float32)
        else:
            nbr_vals[cell] = piv_lag24[cell].to_numpy(dtype=np.float32)
    nbr_mat = pd.DataFrame(nbr_vals, index=piv_lag24.index)
    nbr_mat.columns.name = "h3_res8"
    nbr_df = nbr_mat.stack().rename("nbr_ring1_lag_24h").reset_index()
    grid = grid.merge(nbr_df, on=["time_idx", "h3_res8"], how="left")

    grid["day_of_week"] = grid["target_ts"].dt.dayofweek.astype(np.int8)  # 0=Mon..6=Sun
    grid["is_weekend"] = grid["day_of_week"].isin([4, 5, 6]).astype(np.int8)
    grid["is_iftar_hour"] = ((grid["is_ramadan"]) & (grid["order_hour"].isin([16, 17, 18]))).astype(np.int8)
    grid["is_sehri_hour"] = ((grid["is_ramadan"]) & (grid["order_hour"].isin([1, 2, 3]))).astype(np.int8)
    grid["hour_sin"] = np.sin(2.0 * np.pi * grid["order_hour"] / 24.0).astype(np.float32)
    grid["hour_cos"] = np.cos(2.0 * np.pi * grid["order_hour"] / 24.0).astype(np.float32)
    grid["day_idx"] = (grid["time_idx"] // 24).astype(np.int16)

    # Drop warm-up first 7 days (days 0..6) where `lag_168h` is NaN
    grid = grid[grid["day_idx"] >= 7].reset_index(drop=True)
    return grid


DEMAND_FEATURES = [
    "order_hour",
    "hour_sin",
    "hour_cos",
    "day_of_week",
    "is_weekend",
    "is_ramadan",
    "is_iftar_hour",
    "is_sehri_hour",
    "ramadan_changed_vs_24h",
    "is_sale_day",
    "is_rain",
    "lag_24h",
    "lag_48h",
    "lag_72h",
    "lag_168h",
    "roll_3d_same_hr_mean",
    "roll_7d_same_hr_mean",
    "nbr_ring1_lag_24h",
    "hex_regime_hour_prior",
    "hex_overall_prior",
    "hub_id",
]


def _attach_causal_hex_priors(full_df: pd.DataFrame, train_cutoff_day: int) -> pd.DataFrame:
    """Compute historical hex-regime-hour averages strictly prior to `train_cutoff_day`."""
    hist = full_df[full_df["day_idx"] < train_cutoff_day]
    overall = hist.groupby("h3_res8")["order_count"].mean().rename("hex_overall_prior")
    reg_hr = (
        hist.groupby(["h3_res8", "is_ramadan", "order_hour"])["order_count"]
        .mean()
        .rename("hex_regime_hour_prior")
        .reset_index()
    )
    out = full_df.drop(columns=["hex_overall_prior", "hex_regime_hour_prior"], errors="ignore")
    out = out.merge(overall, on="h3_res8", how="left")
    out = out.merge(reg_hr, on=["h3_res8", "is_ramadan", "order_hour"], how="left")
    out["hex_overall_prior"] = out["hex_overall_prior"].fillna(1.0).astype(np.float32)
    out["hex_regime_hour_prior"] = out["hex_regime_hour_prior"].fillna(out["hex_overall_prior"]).astype(np.float32)
    return out


def _prep_demand_X(df: pd.DataFrame) -> pd.DataFrame:
    X = df[DEMAND_FEATURES].copy()
    for bcol in ("is_ramadan", "is_sale_day", "is_rain"):
        X[bcol] = X[bcol].astype(np.int8)
    X["hub_id"] = X["hub_id"].astype("category")
    return X


def train_and_evaluate_h3_demand_forecast() -> tuple[pd.DataFrame, dict, Path]:
    """
    Run walk-forward 24-hour H3 Res-8 demand forecasting across Days 42..59 (18 unseen days
    covering Ramadan, Eid transition, Regular days, Sale days, and Rain storms).
    Compare Seasonal Naive (24h & 168h) vs LightGBM Tweedie Forecaster using WAPE.
    """
    print("[Demand] Building dense H3 Res-8 x 1,440h panel from PostGIS...", flush=True)
    panel = _build_dense_h3_hourly_panel()

    # Walk-forward evaluation in three strictly causal blocks so every regime (Rain, Ramadan,
    # Eid transition, Sale, Regular) is evaluated out-of-sample using only past history:
    # Block 0: Train Days 7..29 -> Predict Days 30..34 (Unseen Rain storms during Ramadan)
    # Block 1: Train Days 7..41 -> Predict Days 42..50 (Ramadan + Eid transition + Sale)
    # Block 2: Train Days 7..50 -> Predict Days 51..59 (Post-Ramadan Regular + Sale)
    preds_blocks = []
    final_lgbm = None

    for tr_end_day, te_start_day, te_end_day in [(30, 30, 35), (42, 42, 51), (51, 51, 60)]:
        work = _attach_causal_hex_priors(panel, train_cutoff_day=tr_end_day)
        tr_sub = work[work["day_idx"] < tr_end_day - 3]
        va_sub = work[(work["day_idx"] >= tr_end_day - 3) & (work["day_idx"] < tr_end_day)]
        te_sub = work[(work["day_idx"] >= te_start_day) & (work["day_idx"] < te_end_day)].copy()

        model = lgb.LGBMRegressor(
            objective="tweedie",
            tweedie_variance_power=1.25,
            n_estimators=600,
            learning_rate=0.05,
            num_leaves=95,
            min_child_samples=80,
            subsample_for_bin=150_000,
            colsample_bytree=0.88,
            n_jobs=-1,
            random_state=42,
            verbose=-1,
        )
        model.fit(
            _prep_demand_X(tr_sub),
            tr_sub["order_count"].to_numpy(dtype=np.float32),
            eval_set=[(_prep_demand_X(va_sub), va_sub["order_count"].to_numpy(dtype=np.float32))],
            callbacks=[lgb.early_stopping(35, verbose=False)],
        )
        final_lgbm = model
        te_sub["lgbm_pred"] = np.clip(model.predict(_prep_demand_X(te_sub)), 0.0, None).astype(np.float32)
        te_sub["seasonal_naive_24h"] = te_sub["lag_24h"].to_numpy(dtype=np.float32)
        te_sub["seasonal_naive_168h"] = te_sub["lag_168h"].to_numpy(dtype=np.float32)
        preds_blocks.append(te_sub)

    joblib.dump(final_lgbm, settings.models_day2_dir / "demand_h3_24h_lgbm.joblib")
    eval_df = pd.concat(preds_blocks, ignore_index=True)

    # Evaluate WAPE overall & across Ramadan, Regular, Sale Days, and Rain Hours
    regimes = [
        ("Overall (18 Test Days, 24h Horizon)", np.ones(len(eval_df), dtype=bool)),
        ("Regular Days", (~eval_df["is_ramadan"]).to_numpy()),
        ("Ramadan Days (Sehri & Pre-Iftar)", (eval_df["is_ramadan"]).to_numpy()),
        ("Sale Surge Days", (eval_df["is_sale_day"]).to_numpy()),
        ("Rainy Hours", (eval_df["is_rain"]).to_numpy()),
        ("Ramadan <-> Regular Transition Day", (eval_df["ramadan_changed_vs_24h"] == 1).to_numpy()),
    ]

    y_true_all = eval_df["order_count"].to_numpy(dtype=np.float32)
    p_n24 = eval_df["seasonal_naive_24h"].to_numpy(dtype=np.float32)
    p_n168 = eval_df["seasonal_naive_168h"].to_numpy(dtype=np.float32)
    p_lgb = eval_df["lgbm_pred"].to_numpy(dtype=np.float32)

    rows = []
    for label, mask in regimes:
        if not mask.any():
            continue
        rows.append(
            {
                "regime": label,
                "hex_hours": int(mask.sum()),
                "total_actual_orders": int(y_true_all[mask].sum()),
                "seasonal_naive_24h_wape_pct": round(wape_pct(y_true_all[mask], p_n24[mask]), 2),
                "seasonal_naive_168h_wape_pct": round(wape_pct(y_true_all[mask], p_n168[mask]), 2),
                "lightgbm_wape_pct": round(wape_pct(y_true_all[mask], p_lgb[mask]), 2),
                "lightgbm_mae_orders": round(float(np.mean(np.abs(y_true_all[mask] - p_lgb[mask]))), 3),
            }
        )
    wape_df = pd.DataFrame(rows)
    wape_df["wape_reduction_vs_naive24_pct"] = np.round(
        (1.0 - wape_df["lightgbm_wape_pct"] / wape_df["seasonal_naive_24h_wape_pct"]) * 100.0,
        1,
    )
    wape_df.to_csv(settings.processed_dir / "day2_demand_forecast_wape.csv", index=False)

    # Persist last 48h (two 24-hour forecast origins) into PostGIS `h3_demand_forecasts_24h`
    last_2_days = sorted(eval_df["day_idx"].unique())[-2:]
    persist_sub = eval_df[eval_df["day_idx"].isin(last_2_days)].copy()
    _persist_forecasts_to_postgis(persist_sub)

    metrics = {
        "active_h3_res8_cells": int(eval_df["h3_res8"].nunique()),
        "forecast_horizon_hours": 24,
        "overall_seasonal_naive_24h_wape_pct": float(wape_df.iloc[0]["seasonal_naive_24h_wape_pct"]),
        "overall_seasonal_naive_168h_wape_pct": float(wape_df.iloc[0]["seasonal_naive_168h_wape_pct"]),
        "overall_lightgbm_wape_pct": float(wape_df.iloc[0]["lightgbm_wape_pct"]),
        "wape_improvement_pct": float(wape_df.iloc[0]["wape_reduction_vs_naive24_pct"]),
        "regime_breakdown": wape_df.to_dict(orient="records"),
    }
    register_model_metrics("task3_h3_demand_24h", "Seasonal_Naive_24h", {"wape_pct": metrics["overall_seasonal_naive_24h_wape_pct"]})
    register_model_metrics("task3_h3_demand_24h", "LightGBM_Tweedie_24h", metrics)
    (settings.processed_dir / "day2_demand_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    # Plot Regime WAPE Comparison + Citywide Aggregated 7-Day Hourly Forecast Trajectory
    fig, axes = plt.subplots(1, 2, figsize=(14.0, 5.2), dpi=140)
    ax1, ax2 = axes

    r_plot = wape_df.iloc[:5]
    y_p = np.arange(len(r_plot))
    ax1.barh(y_p - 0.18, r_plot["seasonal_naive_24h_wape_pct"], height=0.35, color="#94a3b8", label="Seasonal Naive (24h Lag)")
    ax1.barh(y_p + 0.18, r_plot["lightgbm_wape_pct"], height=0.35, color="#16a34a", label="LightGBM 24h Forecaster")
    ax1.set_yticks(y_p)
    ax1.set_yticklabels(r_plot["regime"], fontsize=8.5)
    ax1.set_xlabel("WAPE (%) — Lower is Better")
    ax1.set_title("Task 3: H3 Hex-Hour Demand WAPE by Regime")
    ax1.legend()
    ax1.grid(alpha=0.25, axis="x")

    # Panel 2: Citywide sum over 96 hours spanning Sale + Rain + Regular peaks
    city_ts = (
        eval_df.groupby("target_ts", as_index=False)
        .agg(
            actual=("order_count", "sum"),
            naive=("seasonal_naive_24h", "sum"),
            lgbm=("lgbm_pred", "sum"),
        )
        .tail(120)
    )
    ax2.plot(city_ts["target_ts"], city_ts["actual"], color="#111827", lw=2.0, label="Actual Hourly Orders")
    ax2.plot(city_ts["target_ts"], city_ts["naive"], color="#94a3b8", linestyle="--", lw=1.5, label="Seasonal Naive (24h)")
    ax2.plot(city_ts["target_ts"], city_ts["lgbm"], color="#16a34a", lw=1.9, label="LightGBM Sum of 724 Hexes")
    ax2.set_title("24h-Ahead Forecast Tracking Across Last 5 Unseen Days")
    ax2.set_ylabel("Lahore Orders / Hour")
    ax2.tick_params(axis="x", rotation=22)
    ax2.legend(fontsize=8.5)
    ax2.grid(alpha=0.25)

    plt.tight_layout()
    fig_path = settings.figures_day2_dir / "03_h3_demand_forecast_wape.png"
    fig.savefig(fig_path)
    plt.close(fig)

    return wape_df, metrics, fig_path


def _persist_forecasts_to_postgis(sub_df: pd.DataFrame) -> None:
    buf = io.StringIO()
    for r in sub_df.itertuples(index=False):
        origin_ts = (pd.Timestamp(r.target_ts).floor("D")).strftime("%Y-%m-%d %H:%M:%S")
        target_ts = pd.Timestamp(r.target_ts).strftime("%Y-%m-%d %H:%M:%S")
        horizon = int(r.order_hour) + 1
        ram_s = "t" if r.is_ramadan else "f"
        sale_s = "t" if r.is_sale_day else "f"
        rain_s = "t" if r.is_rain else "f"
        buf.write(
            f"{origin_ts}\t{target_ts}\t{r.h3_res8}\t{horizon}\t{int(r.order_count)}\t"
            f"{float(r.seasonal_naive_24h):.3f}\t{float(r.lgbm_pred):.3f}\t{ram_s}\t{sale_s}\t{rain_s}\n"
        )
    buf.seek(0)
    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE TABLE h3_demand_forecasts_24h;")
            with cur.copy(
                """
                COPY h3_demand_forecasts_24h (
                    forecast_origin, target_timestamp, h3_res8, horizon_hr,
                    actual_orders, seasonal_naive_pred, lgbm_pred,
                    is_ramadan, is_sale_day, is_rain
                ) FROM STDIN
                """
            ) as copy:
                copy.write(buf.getvalue())
        conn.commit()
