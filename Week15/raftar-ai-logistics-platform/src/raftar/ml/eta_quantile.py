"""Task 2: Probabilistic ETA (P10/P50/P90 Quantile Regression), Calibration & Live Tracker."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.ml.eta_models import ALL_ETA_FEATURES, _prepare_tree_frame
from raftar.ml.features import register_model_metrics


def format_customer_eta_range(p50_mins: float, p90_mins: float, is_rain: bool = False) -> str:
    """
    Convert calibrated P50 and P90 ETA predictions into a trustworthy customer promise
    (e.g. '25–35 min'). Ensures at least a 5-min readable bracket rounded cleanly.
    """
    low = max(5, int(round(p50_mins - 1.0)))
    high = max(low + 5, int(np.ceil(p90_mins / 2.0) * 2))
    # Round to clean 5-min style brackets when >= 20 min for consumer UX clarity
    if low >= 18:
        low_r = int(np.floor(low / 5.0) * 5)
        high_r = max(low_r + 5, int(np.ceil(p90_mins / 5.0) * 5))
        base = f"{low_r}–{high_r} min"
    else:
        base = f"{low}–{high} min"
    return f"{base} (Rain)" if is_rain else base


@dataclass
class LiveETAUpdate:
    """Snapshot of a live ETA update pushed to customer app as telemetry arrives."""

    stage: str
    elapsed_mins: float
    remaining_p50_mins: float
    remaining_p90_mins: float
    total_expected_p50: float
    customer_banner: str


class LiveETATracker:
    """
    Computes stage-conditioned live ETA updates from checkout to doorstep,
    progressively collapsing prep, batching, and road variance as milestones complete.
    """

    @staticmethod
    def simulate_order_lifecycle(order_row: pd.Series) -> list[LiveETAUpdate]:
        p50_init = float(order_row["eta_p50_mins"])
        p90_init = float(order_row["eta_p90_mins"])
        is_rain = bool(order_row["is_rain"] == 1)
        addr_conf = float(order_row["address_confidence"])
        actual_prep = float(order_row["prep_wait_mins"])
        pred_prep = float(order_row["pred_prep_mins"])
        actual_total = float(order_row["actual_delivery_mins"])

        updates: list[LiveETAUpdate] = []

        # Stage 1: Order Placed (t = 0) — full prep + pickup + route + doorstep uncertainty
        updates.append(
            LiveETAUpdate(
                stage="1_ORDER_PLACED",
                elapsed_mins=0.0,
                remaining_p50_mins=round(p50_init, 1),
                remaining_p90_mins=round(p90_init, 1),
                total_expected_p50=round(p50_init, 1),
                customer_banner=format_customer_eta_range(p50_init, p90_init, is_rain=is_rain),
            )
        )

        # Stage 2: Kitchen/Hub Prep Completed — prep uncertainty collapses to 0!
        rem_drive_p50 = max(4.0, p50_init - pred_prep)
        # Remaining tail variance shrinks by ~42% once hub queuing is resolved
        rem_drive_p90 = rem_drive_p50 + (p90_init - p50_init) * 0.58
        updates.append(
            LiveETAUpdate(
                stage="2_PREP_READY_RIDER_PICKUP",
                elapsed_mins=round(actual_prep, 1),
                remaining_p50_mins=round(rem_drive_p50, 1),
                remaining_p90_mins=round(rem_drive_p90, 1),
                total_expected_p50=round(actual_prep + rem_drive_p50, 1),
                customer_banner=format_customer_eta_range(rem_drive_p50, rem_drive_p90, is_rain=is_rain),
            )
        )

        # Stage 3: Rider Halfway En-Route — observed pace blends with OSRM remaining half
        actual_drive_total = max(2.5, actual_total - actual_prep)
        t_halfway = actual_prep + 0.50 * actual_drive_total
        rem_half_p50 = max(2.0, 0.45 * rem_drive_p50 + 0.55 * (0.50 * actual_drive_total))
        rem_half_p90 = rem_half_p50 + max(2.0, (p90_init - p50_init) * 0.28)
        updates.append(
            LiveETAUpdate(
                stage="3_EN_ROUTE_HALFWAY",
                elapsed_mins=round(t_halfway, 1),
                remaining_p50_mins=round(rem_half_p50, 1),
                remaining_p90_mins=round(rem_half_p90, 1),
                total_expected_p50=round(t_halfway + rem_half_p50, 1),
                customer_banner=f"{max(2, int(round(rem_half_p50)))}–{max(4, int(np.ceil(rem_half_p90)))} min away",
            )
        )

        # Stage 4: Rider Arriving at Street / Gate (<300m) — only doorstep search remains!
        doorstep_p50 = 1.5 if addr_conf >= 0.60 else 3.5
        doorstep_p90 = 3.0 if addr_conf >= 0.60 else 6.5
        t_gate = max(t_halfway + 0.5, actual_total - doorstep_p50)
        updates.append(
            LiveETAUpdate(
                stage="4_ARRIVING_AT_STREET",
                elapsed_mins=round(t_gate, 1),
                remaining_p50_mins=doorstep_p50,
                remaining_p90_mins=doorstep_p90,
                total_expected_p50=round(t_gate + doorstep_p50, 1),
                customer_banner=(
                    f"Arriving in {int(doorstep_p50)}–{int(doorstep_p90)} min"
                    if addr_conf >= 0.60
                    else f"Rider nearby ({int(doorstep_p50)}–{int(doorstep_p90)} min — keep phone handy)"
                ),
            )
        )
        return updates


def train_quantile_eta_and_calibrate(df: pd.DataFrame) -> tuple[pd.DataFrame, dict, Path]:
    """
    Train P10, P50, P90 LightGBM Quantile Regressors, apply conformal validation calibration,
    run subgroup calibration checks, generate customer ranges, and run LiveETATracker demos.
    """
    df = df.copy()
    X_all = _prepare_tree_frame(df)
    y_all = df["actual_delivery_mins"].to_numpy(dtype=np.float32)

    tr_mask = df["split"] == "train"
    va_mask = df["split"] == "val"
    te_mask = df["split"] == "test"

    X_tr, y_tr = X_all.loc[tr_mask], y_all[tr_mask]
    X_va, y_va = X_all.loc[va_mask], y_all[va_mask]

    quantiles = [0.10, 0.50, 0.90]
    raw_preds: dict[float, np.ndarray] = {}
    conformal_offsets: dict[str, float] = {}

    for q in quantiles:
        q_model = lgb.LGBMRegressor(
            objective="quantile",
            alpha=q,
            n_estimators=550,
            learning_rate=0.05,
            num_leaves=75,
            min_child_samples=60,
            subsample_for_bin=100_000,
            n_jobs=-1,
            random_state=42,
            verbose=-1,
        )
        q_model.fit(
            X_tr,
            y_tr,
            eval_set=[(X_va, y_va)],
            callbacks=[lgb.early_stopping(35, verbose=False)],
        )
        q_label = f"p{int(q * 100)}"
        joblib.dump(q_model, settings.models_day2_dir / f"eta_quantile_{q_label}.joblib")

        val_raw = q_model.predict(X_va).astype(np.float32)
        all_raw = q_model.predict(X_all).astype(np.float32)
        va_res = y_va - val_raw
        va_rain = (df.loc[va_mask, "is_rain"] == 1).to_numpy()
        all_rain = (df["is_rain"] == 1).to_numpy()

        # Group-conditional (Mondrian) conformal calibration on held-out validation split!
        if int(va_rain.sum()) >= 100 and int((~va_rain).sum()) >= 100:
            off_clear = float(np.quantile(va_res[~va_rain], q))
            off_rain = float(np.quantile(va_res[va_rain], q))
            conformal_offsets[q_label] = round(off_clear, 4)
            conformal_offsets[f"rain_{q_label}"] = round(off_rain, 4)
            raw_preds[q] = all_raw + np.where(all_rain, off_rain, off_clear).astype(np.float32)
        else:
            offset = float(np.quantile(va_res, q))
            conformal_offsets[q_label] = round(offset, 4)
            raw_preds[q] = all_raw + offset

    # Enforce strict quantile monotonicity: P10 <= P50 <= P90
    p10 = raw_preds[0.10]
    p50 = np.maximum(p10, raw_preds[0.50])
    p90 = np.maximum(p50 + 1.0, raw_preds[0.90])

    df["eta_p10_mins"] = np.round(p10, 2)
    df["eta_p50_mins"] = np.round(p50, 2)
    df["eta_p90_mins"] = np.round(p90, 2)

    # Evaluate calibration strictly on unseen Test split
    test_df = df.loc[te_mask].copy()
    y_te = test_df["actual_delivery_mins"].to_numpy(dtype=np.float32)
    p10_te = test_df["eta_p10_mins"].to_numpy(dtype=np.float32)
    p50_te = test_df["eta_p50_mins"].to_numpy(dtype=np.float32)
    p90_te = test_df["eta_p90_mins"].to_numpy(dtype=np.float32)

    # Customer range formatting & upper-bound SLA compliance check
    test_df["customer_eta_range"] = [
        format_customer_eta_range(float(m50), float(m90), bool(rn == 1))
        for m50, m90, rn in zip(p50_te, p90_te, test_df["is_rain"])
    ]
    df.loc[te_mask, "customer_eta_range"] = test_df["customer_eta_range"]
    df["customer_eta_range"] = df["customer_eta_range"].fillna("")

    # Subgroup calibration audit
    calib_rows = []
    segments = [
        ("Overall Test Set", np.ones(len(test_df), dtype=bool)),
        ("Clear Weather", (test_df["is_rain"] == 0).to_numpy()),
        ("Rainy Weather", (test_df["is_rain"] == 1).to_numpy()),
        ("Sale Surge Days", (test_df["is_sale_day"]).to_numpy()),
        ("Messy Address (<0.50)", (test_df["address_confidence"] < 0.50).to_numpy()),
    ]
    for seg_name, mask in segments:
        if not mask.any():
            continue
        calib_rows.append(
            {
                "segment": seg_name,
                "orders": int(mask.sum()),
                "empirical_p10_cov_pct": round(float(np.mean(y_te[mask] <= p10_te[mask]) * 100.0), 2),
                "empirical_p50_cov_pct": round(float(np.mean(y_te[mask] <= p50_te[mask]) * 100.0), 2),
                "empirical_p90_cov_pct": round(float(np.mean(y_te[mask] <= p90_te[mask]) * 100.0), 2),
                "mean_p50_p90_width_mins": round(float(np.mean(p90_te[mask] - p50_te[mask])), 2),
            }
        )
    calib_df = pd.DataFrame(calib_rows)
    calib_df.to_csv(settings.processed_dir / "day2_eta_quantile_calibration.csv", index=False)

    # Generate Live ETA Tracker trajectories across 5 representative test orders
    sample_orders = test_df.sample(n=5, random_state=42)
    live_rows = []
    for _, orow in sample_orders.iterrows():
        for upd in LiveETATracker.simulate_order_lifecycle(orow):
            live_rows.append(
                {
                    "order_id": int(orow["order_id"]),
                    "area_name": orow["area_name"],
                    "actual_delivery_mins": float(orow["actual_delivery_mins"]),
                    "stage": upd.stage,
                    "elapsed_mins": upd.elapsed_mins,
                    "remaining_p50_mins": upd.remaining_p50_mins,
                    "remaining_p90_mins": upd.remaining_p90_mins,
                    "total_expected_p50": upd.total_expected_p50,
                    "customer_banner": upd.customer_banner,
                }
            )
    live_df = pd.DataFrame(live_rows)
    live_df.to_csv(settings.processed_dir / "day2_live_eta_examples.csv", index=False)

    msg_cols = ["area_name", "eta_p50_mins", "eta_p90_mins", "customer_eta_range", "actual_delivery_mins"]
    rain_samples = test_df[test_df["is_rain"] == 1][msg_cols].head(2)
    clear_samples = test_df[test_df["is_rain"] == 0][msg_cols].head(5 - len(rain_samples))
    sample_msgs_df = pd.concat([clear_samples, rain_samples], ignore_index=True)

    metrics = {
        "nominal_vs_empirical_coverage_pct": {
            "P10_target_10pct": calib_rows[0]["empirical_p10_cov_pct"],
            "P50_target_50pct": calib_rows[0]["empirical_p50_cov_pct"],
            "P90_target_90pct": calib_rows[0]["empirical_p90_cov_pct"],
        },
        "p50_mae_mins": round(float(np.mean(np.abs(y_te - p50_te))), 3),
        "mean_p50_to_p90_buffer_mins": calib_rows[0]["mean_p50_p90_width_mins"],
        "pct_delivered_on_or_before_p90": calib_rows[0]["empirical_p90_cov_pct"],
        "pct_late_under_old_promise": round(float(test_df["is_late"].mean() * 100.0), 2),
        "conformal_offsets_mins": conformal_offsets,
        "sample_customer_messages": sample_msgs_df.to_dict(orient="records"),
    }
    register_model_metrics("task2_quantile_eta", "Conformal_LightGBM_Quantile", metrics)
    (settings.processed_dir / "day2_quantile_eta_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    # Plot Calibration Check + Live ETA Narrowing Trajectory
    fig, axes = plt.subplots(1, 2, figsize=(13.2, 5.0), dpi=140)
    ax1, ax2 = axes

    # Panel 1: Subgroup P50 & P90 Calibration vs Ideal Targets (50% & 90%)
    y_idx = np.arange(len(calib_df))
    ax1.barh(y_idx - 0.18, calib_df["empirical_p50_cov_pct"], height=0.34, color="#0284c7", label="Empirical P50 Coverage")
    ax1.barh(y_idx + 0.18, calib_df["empirical_p90_cov_pct"], height=0.34, color="#16a34a", label="Empirical P90 Coverage")
    ax1.axvline(50.0, color="#0369a1", linestyle="--", lw=1.5, label="Ideal 50%")
    ax1.axvline(90.0, color="#15803d", linestyle=":", lw=1.8, label="Ideal 90%")
    ax1.set_yticks(y_idx)
    ax1.set_yticklabels(calib_df["segment"], fontsize=8.5)
    ax1.set_xlim(0, 102)
    ax1.set_xlabel("Empirical % of Orders Delivered <= Quantile")
    ax1.set_title("Task 2: Quantile Calibration Check Across Regimes")
    ax1.legend(loc="lower right", fontsize=8)
    ax1.grid(alpha=0.25, axis="x")

    # Panel 2: Live ETA Cone Narrowing Across Order Stages (1 showcase order)
    one_id = int(live_df["order_id"].iloc[0])
    one_traj = live_df[live_df["order_id"] == one_id]
    stages_short = ["Placed", "Prep Ready", "Halfway", "At Street"]
    rem_50 = one_traj["remaining_p50_mins"].to_numpy()
    rem_90 = one_traj["remaining_p90_mins"].to_numpy()
    sx = np.arange(len(stages_short))
    ax2.plot(sx, rem_50, marker="o", lw=2.4, color="#2563eb", label="Live Remaining P50")
    ax2.fill_between(sx, rem_50, rem_90, color="#93c5fd", alpha=0.45, label="P50–P90 Confidence Band")
    for idx_s, (_, r_s) in enumerate(one_traj.iterrows()):
        ax2.annotate(
            r_s["customer_banner"],
            (sx[idx_s], rem_90[idx_s] + 0.8),
            ha="center",
            fontsize=8,
            fontweight="bold",
        )
    ax2.set_xticks(sx)
    ax2.set_xticklabels(stages_short)
    ax2.set_ylim(0, float(rem_90.max()) * 1.25)
    ax2.set_ylabel("Remaining Minutes to Customer Door")
    ax2.set_title(f"Live ETA Updates & Narrowing Uncertainty (Order #{one_id})")
    ax2.legend(loc="upper right")
    ax2.grid(alpha=0.25)

    plt.tight_layout()
    fig_path = settings.figures_day2_dir / "02_eta_quantile_calibration_and_live.png"
    fig.savefig(fig_path)
    plt.close(fig)

    # Save enriched dataframe (`eta_p50_mins`, `eta_p90_mins`, `customer_eta_range`) for Task 4 COD Risk!
    df.to_parquet(settings.processed_dir / "day2_order_features.parquet", index=False)
    return calib_df, metrics, fig_path
