"""Task 4: COD Failed-Delivery Risk Classifier (Imbalance + PR-AUC + Recall@10% + SHAP + Actions)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import joblib
import lightgbm as lgb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, f1_score, precision_recall_curve, roc_auc_score

from raftar.config import settings
from raftar.db import get_psycopg_conn
from raftar.ml.features import register_model_metrics
from raftar.simulation.lahore_hubs import HUB_SPECS

COD_RISK_FEATURES = [
    "order_value_pkr",
    "is_high_value_cod",
    "address_confidence",
    "is_messy_address",
    "eta_p50_mins",
    "eta_p90_mins",
    "eta_uncertainty_mins",
    "promised_eta_mins",
    "pred_delay_p50_mins",
    "pred_delay_p90_mins",
    "road_distance_km",
    "circuity_ratio",
    "order_hour",
    "is_late_night",
    "is_rain",
    "is_ramadan",
    "is_iftar_window",
    "is_sale_day",
    "hub_load_ratio",
    "hex_hist_cod_refusal_rate",
    "area_name",
]


def _enrich_cod_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df[df["payment_method"] == "COD"].copy()
    out["is_high_value_cod"] = (out["order_value_pkr"] > 4500).astype(np.int8)
    out["is_messy_address"] = (out["address_confidence"] < 0.50).astype(np.int8)
    out["eta_uncertainty_mins"] = (out["eta_p90_mins"] - out["eta_p50_mins"]).astype(np.float32)
    out["pred_delay_p50_mins"] = (out["eta_p50_mins"] - out["promised_eta_mins"]).astype(np.float32)
    out["pred_delay_p90_mins"] = (out["eta_p90_mins"] - out["promised_eta_mins"]).astype(np.float32)
    for bcol in ("is_ramadan", "is_sale_day"):
        out[bcol] = out[bcol].astype(np.int8)
    out["area_name"] = out["area_name"].astype("category")
    return out


def assign_risk_tier_and_action(prob: float) -> tuple[str, str]:
    """Map calibrated COD refusal probability into operational action tiers."""
    if prob >= 0.17:
        return (
            "CRITICAL",
            "Require Partial/Full Prepayment (JazzCash/Card) or Call-Center Verification",
        )
    if prob >= 0.11:
        return (
            "HIGH",
            "Offer PKR 100 Instant Prepayment Discount or Better Off-Peak Time Slot",
        )
    if prob >= 0.06:
        return (
            "MEDIUM",
            "Send Automated WhatsApp OTP Confirmation + Live GPS Pin Check",
        )
    return ("LOW", "Standard Frictionless COD Dispatch")


def train_and_evaluate_cod_risk(df: pd.DataFrame) -> tuple[pd.DataFrame, dict, Path, Path]:
    """
    Train imbalance-aware COD Failed-Delivery Classifier, calibrate probabilities via
    IsotonicRegression on Val, compute PR-AUC & Recall@Top10%, run SHAP TreeExplainer,
    and evaluate the 4-tier business intervention policy.
    """
    cod_df = _enrich_cod_features(df)

    tr_df = cod_df[cod_df["split"] == "train"]
    va_df = cod_df[cod_df["split"] == "val"]
    te_df = cod_df[cod_df["split"] == "test"].copy()

    X_tr = tr_df[COD_RISK_FEATURES]
    y_tr = tr_df["is_cod_refused"].astype(np.int32).to_numpy()
    X_va = va_df[COD_RISK_FEATURES]
    y_va = va_df["is_cod_refused"].astype(np.int32).to_numpy()
    X_te = te_df[COD_RISK_FEATURES]
    y_te = te_df["is_cod_refused"].astype(np.int32).to_numpy()

    neg_cnt = int((y_tr == 0).sum())
    pos_cnt = max(1, int((y_tr == 1).sum()))
    scale_pos_weight = float(neg_cnt / pos_cnt)

    # 1. Baseline Unweighted LightGBM (same architecture & PR-AUC early stopping, no class weighting)
    base_params = dict(
        n_estimators=500,
        learning_rate=0.03,
        num_leaves=31,
        min_child_samples=200,
        reg_lambda=10.0,
        metric="average_precision",
        colsample_bytree=0.85,
        subsample=0.85,
        subsample_freq=1,
        n_jobs=-1,
        random_state=42,
        verbose=-1,
    )
    unweighted_clf = lgb.LGBMClassifier(**base_params)
    unweighted_clf.fit(
        X_tr,
        y_tr,
        eval_set=[(X_va, y_va)],
        callbacks=[lgb.early_stopping(40, first_metric_only=True, verbose=False)],
    )
    unw_probs = unweighted_clf.predict_proba(X_te)[:, 1]
    unw_f1_05 = float(f1_score(y_te, (unw_probs >= 0.50).astype(np.int32)))

    # 2. Imbalance-Weighted LightGBM (`scale_pos_weight` + PR-AUC early stopping) + Isotonic Calibration
    # Note: `metric="average_precision"` + `first_metric_only=True` is critical so early-stopping
    # tracks validation PR-AUC rather than stopping at tree #1 on unweighted validation log-loss!
    imb_clf = lgb.LGBMClassifier(**base_params, scale_pos_weight=scale_pos_weight)
    imb_clf.fit(
        X_tr,
        y_tr,
        eval_set=[(X_va, y_va)],
        callbacks=[lgb.early_stopping(40, first_metric_only=True, verbose=False)],
    )

    val_raw_scores = imb_clf.predict_proba(X_va)[:, 1]
    calibrator = IsotonicRegression(y_min=0.001, y_max=0.95, out_of_bounds="clip")
    calibrator.fit(val_raw_scores, y_va)

    joblib.dump({"model": imb_clf, "calibrator": calibrator}, settings.models_day2_dir / "cod_risk_lgbm_calibrated.joblib")

    test_raw_scores = imb_clf.predict_proba(X_te)[:, 1]
    imb_f1_05 = float(f1_score(y_te, (test_raw_scores >= 0.50).astype(np.int32)))
    cal_probs = calibrator.transform(test_raw_scores).astype(np.float32)

    # Compute Pre-Dispatch Bayes-Optimal Ceiling PR-AUC from known synthetic DGP
    hub_base_ref = {h[0]: h[7] for h in HUB_SPECS}
    base_r_te = te_df["hub_id"].map(hub_base_ref).fillna(base_rate := float(y_te.mean())).to_numpy(dtype=np.float64)
    logit_bayes = (
        np.log(base_r_te / (1.0 - base_r_te))
        + 0.058 * np.maximum(0.0, te_df["pred_delay_p50_mins"].to_numpy(dtype=np.float64) - 8.0)
        + 0.55 * (te_df["order_value_pkr"].to_numpy() > 4500)
        + 0.85 * (te_df["address_confidence"].to_numpy() < 0.50)
        + 0.38 * (te_df["is_rain"].to_numpy() == 1)
        + 0.32 * (te_df["is_late_night"].to_numpy() == 1)
    )
    bayes_probs = 1.0 / (1.0 + np.exp(-logit_bayes))
    bayes_ceiling_pr_auc = float(average_precision_score(y_te, bayes_probs))

    # Compute PR-AUC, ROC-AUC, and Recall @ Top 10% (using raw monotonic score to avoid ties)
    pr_auc_unw = float(average_precision_score(y_te, unw_probs))
    pr_auc_imb = float(average_precision_score(y_te, test_raw_scores))
    roc_auc_imb = float(roc_auc_score(y_te, test_raw_scores))
    pct_of_bayes_lift = float((pr_auc_imb - base_rate) / max(bayes_ceiling_pr_auc - base_rate, 1e-6) * 100.0)

    top10_k = max(1, int(round(len(y_te) * 0.10)))
    top10_idx = np.argsort(-test_raw_scores)[:top10_k]
    recall_at_10pct = float(y_te[top10_idx].sum() / max(y_te.sum(), 1) * 100.0)
    precision_at_10pct = float(y_te[top10_idx].mean() * 100.0)
    lift_at_10pct = precision_at_10pct / (base_rate * 100.0)

    # Assign 4 Actionable Risk Tiers
    tiers_actions = [assign_risk_tier_and_action(float(p)) for p in cal_probs]
    te_df["refusal_probability"] = np.round(cal_probs, 4)
    te_df["risk_tier"] = [t for t, _ in tiers_actions]
    te_df["recommended_action"] = [a for _, a in tiers_actions]

    # Persist test COD risk predictions into PostGIS `cod_risk_predictions`
    _persist_cod_predictions_to_postgis(te_df)

    # Summarize Tier Economics & Action Effectiveness
    tier_order = ["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    tier_summary_rows = []
    # Assumed operational refusal mitigation rates per intervention
    mitigation_rates = {"CRITICAL": 0.65, "HIGH": 0.42, "MEDIUM": 0.22, "LOW": 0.0}
    for t_name in tier_order:
        sub = te_df[te_df["risk_tier"] == t_name]
        if len(sub) == 0:
            continue
        actual_refs = int(sub["is_cod_refused"].sum())
        ref_gmv = int(sub.loc[sub["is_cod_refused"], "order_value_pkr"].sum())
        saved_gmv = int(round(ref_gmv * mitigation_rates[t_name]))
        tier_summary_rows.append(
            {
                "risk_tier": t_name,
                "recommended_action": sub["recommended_action"].iloc[0],
                "orders_count": int(len(sub)),
                "share_of_cod_pct": round(len(sub) / len(te_df) * 100.0, 2),
                "mean_pred_prob_pct": round(float(sub["refusal_probability"].mean() * 100.0), 2),
                "empirical_refusal_rate_pct": round(float(sub["is_cod_refused"].mean() * 100.0), 2),
                "refused_orders_captured": actual_refs,
                "share_of_all_refusals_pct": round(actual_refs / max(int(y_te.sum()), 1) * 100.0, 2),
                "est_protected_gmv_pkr_per_week": saved_gmv,
            }
        )
    tier_df = pd.DataFrame(tier_summary_rows)
    tier_df.to_csv(settings.processed_dir / "day2_cod_risk_tiers.csv", index=False)

    # =========================================================================
    # SHAP Feature Attribution (`shap.TreeExplainer`)
    # =========================================================================
    shap_sample = X_te.sample(n=min(5000, len(X_te)), random_state=42)
    explainer = shap.TreeExplainer(imb_clf)
    shap_vals = explainer.shap_values(shap_sample)
    if isinstance(shap_vals, list):
        shap_matrix = shap_vals[1]
    else:
        shap_matrix = shap_vals

    mean_abs_shap = np.abs(shap_matrix).mean(axis=0)
    shap_imp_df = pd.DataFrame(
        {"feature": COD_RISK_FEATURES, "mean_abs_shap": np.round(mean_abs_shap, 4)}
    ).sort_values("mean_abs_shap", ascending=False)
    shap_imp_df.to_csv(settings.processed_dir / "day2_cod_shap_importance.csv", index=False)

    # Save SHAP Summary Beeswarm Figure
    plt.figure(figsize=(10.5, 6.2), dpi=140)
    shap.summary_plot(shap_matrix, shap_sample, max_display=12, show=False)
    plt.title("Task 4: SHAP Feature Impact on COD Failed-Delivery Log-Odds", fontsize=11.5)
    plt.tight_layout()
    shap_fig_path = settings.figures_day2_dir / "05_cod_risk_shap_summary.png"
    plt.savefig(shap_fig_path, bbox_inches="tight")
    plt.close()

    # Save PR Curve & Risk Tier Action Chart
    fig, axes = plt.subplots(1, 2, figsize=(13.4, 5.0), dpi=140)
    ax1, ax2 = axes

    prec_arr, rec_arr, _ = precision_recall_curve(y_te, test_raw_scores)
    prec_unw, rec_unw, _ = precision_recall_curve(y_te, unw_probs)
    ax1.plot(rec_arr * 100.0, prec_arr * 100.0, color="#dc2626", lw=2.3, label=f"Imbalance LightGBM (PR-AUC = {pr_auc_imb:.4f})")
    ax1.plot(rec_unw * 100.0, prec_unw * 100.0, color="#f59e0b", linestyle="-.", lw=1.6, label=f"Unweighted LightGBM (PR-AUC = {pr_auc_unw:.4f})")
    ax1.axhline(base_rate * 100.0, color="#64748b", linestyle="--", lw=1.5, label=f"Random Baseline ({base_rate*100:.1f}% · Bayes Max={bayes_ceiling_pr_auc:.4f})")
    ax1.scatter([recall_at_10pct], [precision_at_10pct], color="#111827", s=55, zorder=5, label=f"Top 10% Cutoff (Recall={recall_at_10pct:.1f}%)")
    ax1.set_xlabel("Recall (% of Refused COD Orders Caught)")
    ax1.set_ylabel("Precision (% Actually Refused)")
    ax1.set_title("Precision–Recall Curve (Imbalanced COD Refusal)")
    ax1.legend(loc="upper right", fontsize=8.5)
    ax1.grid(alpha=0.25)

    tx = np.arange(len(tier_df))
    ax2.bar(tx - 0.18, tier_df["mean_pred_prob_pct"], width=0.35, color="#0284c7", label="Mean Predicted Risk (%)")
    ax2.bar(tx + 0.18, tier_df["empirical_refusal_rate_pct"], width=0.35, color="#ef4444", label="Actual Refusal Rate (%)")
    ax2.set_xticks(tx)
    ax2.set_xticklabels(tier_df["risk_tier"])
    ax2.set_ylabel("COD Refusal Rate (%)")
    ax2.set_title("Calibrated Probability vs. Empirical Refusal Rate by Action Tier")
    ax2.legend()
    ax2.grid(alpha=0.25, axis="y")

    plt.tight_layout()
    pr_fig_path = settings.figures_day2_dir / "04_cod_risk_pr_curve_and_tiers.png"
    fig.savefig(pr_fig_path)
    plt.close(fig)

    metrics = {
        "test_cod_orders": int(len(y_te)),
        "base_refusal_rate_pct": round(base_rate * 100.0, 2),
        "scale_pos_weight_used": round(scale_pos_weight, 2),
        "best_iteration_trees": int(imb_clf.best_iteration_ or imb_clf.n_estimators),
        "pre_dispatch_bayes_ceiling_pr_auc": round(bayes_ceiling_pr_auc, 4),
        "unweighted_pr_auc": round(pr_auc_unw, 4),
        "imbalance_lgbm_pr_auc": round(pr_auc_imb, 4),
        "pct_of_bayes_achievable_lift": round(pct_of_bayes_lift, 1),
        "unweighted_f1_at_05": round(unw_f1_05, 4),
        "imbalance_lgbm_f1_at_05": round(imb_f1_05, 4),
        "roc_auc": round(roc_auc_imb, 4),
        "recall_at_top_10pct": round(recall_at_10pct, 2),
        "precision_at_top_10pct": round(precision_at_10pct, 2),
        "lift_at_top_10pct": round(lift_at_10pct, 2),
        "mean_calibrated_prob_pct": round(float(cal_probs.mean() * 100.0), 2),
        "weekly_protected_gmv_pkr": int(tier_df["est_protected_gmv_pkr_per_week"].sum()),
        "top_5_shap_features": shap_imp_df.head(5).to_dict(orient="records"),
        "action_tiers": tier_summary_rows,
    }
    register_model_metrics("task4_cod_risk", "Imbalance_LightGBM_Calibrated", metrics)
    (settings.processed_dir / "day2_cod_risk_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    return tier_df, metrics, pr_fig_path, shap_fig_path


def _persist_cod_predictions_to_postgis(te_df: pd.DataFrame) -> None:
    buf = io.StringIO()
    for r in te_df.itertuples(index=False):
        act_flag = "t" if r.is_cod_refused else "f"
        eta_rng = str(r.customer_eta_range or "25-35 min").replace("\t", " ")
        buf.write(
            f"{int(r.order_id)}\t{r.order_date_str}\t{r.hub_id}\t{r.area_name}\t"
            f"{int(r.order_value_pkr)}\t{float(r.address_confidence):.3f}\t"
            f"{float(r.eta_p50_mins):.1f}\t{float(r.eta_p90_mins):.1f}\t{eta_rng}\t"
            f"{float(r.refusal_probability):.4f}\t{r.risk_tier}\t{r.recommended_action}\t{act_flag}\n"
        )
    buf.seek(0)
    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE TABLE cod_risk_predictions;")
            with cur.copy(
                """
                COPY cod_risk_predictions (
                    order_id, order_date, hub_id, area_name,
                    order_value_pkr, address_confidence, eta_p50_mins, eta_p90_mins,
                    customer_eta_range, refusal_probability, risk_tier,
                    recommended_action, actual_is_cod_refused
                ) FROM STDIN
                """
            ) as copy:
                copy.write(buf.getvalue())
        conn.commit()
