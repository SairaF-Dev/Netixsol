"""Supervised network IDS on CIC-IDS2017: Random Forest vs XGBoost vs LightGBM.

* Class imbalance: balanced class weights (each class counts equally in the loss),
  plus capping big classes when sampling (soc.detection.cicids).
* Metrics: per-class precision / recall / F1, macro-F1, and the SOC numbers that matter:
  attack detection rate, false-positive rate on benign flows, and **false positives per day**
  (FPR x ~455k benign flows/day in CIC-IDS2017).
* Operating point: the default argmax threshold is not what a SOC runs. We also pick the
  threshold on P(attack) that keeps FP/day <= 50 and report the recall there.
* Unseen attacks: what each model says about attack families it never saw.
* SHAP on the chosen model: global feature importance + a per-alert plain-language reason.

    python -m soc.detection.ids
"""
from __future__ import annotations

import json
import time

import joblib
import lightgbm as lgb
import matplotlib
import numpy as np
import pandas as pd
import shap
import xgboost as xgb
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.utils.class_weight import compute_sample_weight

from soc import config
from soc.detection import cicids

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

FIG = config.ROOT / "docs" / "figures"
FP_BUDGET_PER_DAY = 50


def models(n_classes: int) -> dict:
    return {
        "RandomForest": RandomForestClassifier(n_estimators=120, min_samples_leaf=2, n_jobs=-1,
                                               class_weight="balanced_subsample", random_state=14),
        "XGBoost": xgb.XGBClassifier(n_estimators=300, max_depth=8, learning_rate=0.15, tree_method="hist",
                                     subsample=0.8, colsample_bytree=0.8, n_jobs=-1, random_state=14,
                                     objective="multi:softprob", num_class=n_classes),
        # with full "balanced" weights (SSH-Patator x16) multiclass LightGBM diverged at lr 0.1:
        # macro-F1 0.18, 164k FP/day. sqrt-balanced weights (passed in fit) fixed it: macro-F1 0.998.
        "LightGBM": lgb.LGBMClassifier(n_estimators=300, num_leaves=63, learning_rate=0.1,
                                       min_child_samples=50, subsample=0.8, subsample_freq=1,
                                       colsample_bytree=0.8, n_jobs=-1, random_state=14, verbose=-1),
    }


def threshold_for_budget(p_attack_benign: np.ndarray, budget_per_day: float) -> float:
    """Smallest P(attack) threshold whose benign false-positive rate fits the daily budget."""
    max_fpr = budget_per_day / cicids.BENIGN_PER_DAY
    k = int(np.floor(max_fpr * len(p_attack_benign)))          # benign flows allowed above threshold
    s = np.sort(p_attack_benign)[::-1]
    return float(s[k]) + 1e-9 if k < len(s) else 0.0


def main():
    feats = cicids.features()
    train, test, unseen = cicids.load("train"), cicids.load("test"), cicids.load("unseen")
    classes = sorted(train.Label.unique(), key=lambda c: (c != "BENIGN", c))
    cid = {c: i for i, c in enumerate(classes)}
    Xtr, ytr = train[feats].values, train.Label.map(cid).values
    Xte, yte = test[feats].values, test.Label.map(cid).values
    Xun = unseen[feats].values
    benign_te = yte == cid["BENIGN"]
    w = compute_sample_weight("balanced", ytr)
    print(f"train {len(Xtr):,}  test {len(Xte):,}  unseen {len(Xun):,}  features {len(feats)}  classes {classes}")

    results, fitted = {}, {}
    for name, m in models(len(classes)).items():
        t0 = time.time()
        if name == "XGBoost":
            m.fit(Xtr, ytr, sample_weight=w)
        elif name == "LightGBM":
            m.fit(Xtr, ytr, sample_weight=np.sqrt(w))
        else:
            m.fit(Xtr, ytr)          # RF: class_weight="balanced_subsample" set in the model
        fit_s = time.time() - t0
        t0 = time.time()
        proba = m.predict_proba(Xte)
        pred_s = time.time() - t0
        pred = proba.argmax(1)
        p_att = 1 - proba[:, cid["BENIGN"]]

        is_att_pred, is_att_true = pred != cid["BENIGN"], ~benign_te
        fpr = float(is_att_pred[benign_te].mean())
        thr = threshold_for_budget(p_att[benign_te], FP_BUDGET_PER_DAY)
        op_fpr = float((p_att[benign_te] >= thr).mean())
        un_proba = m.predict_proba(Xun)
        un_flag = (1 - un_proba[:, cid["BENIGN"]]) >= 0.5
        rep = classification_report(yte, pred, target_names=classes, output_dict=True, zero_division=0)
        results[name] = {
            "fit_seconds": round(fit_s, 1),
            "flows_per_second": int(len(Xte) / pred_s),
            "macro_f1": round(f1_score(yte, pred, average="macro"), 4),
            "per_class": {c: {k: round(rep[c][k], 4) for k in ("precision", "recall", "f1-score", "support")}
                          for c in classes},
            "default_threshold": {
                "attack_detection_rate": round(float(is_att_pred[is_att_true].mean()), 5),
                "benign_fpr": round(fpr, 6),
                "false_positives_per_day": round(fpr * cicids.BENIGN_PER_DAY),
            },
            f"operating_point_fp_budget_{FP_BUDGET_PER_DAY}_per_day": {
                "threshold_p_attack": round(thr, 6),
                "attack_detection_rate": round(float((p_att[~benign_te] >= thr).mean()), 5),
                "false_positives_per_day": round(op_fpr * cicids.BENIGN_PER_DAY),
            },
            "unseen_detection_rate_by_class": {
                c: round(float(un_flag[(unseen.Label == c).values].mean()), 4) for c in cicids.UNSEEN
            },
            "unseen_detection_rate_overall": round(float(un_flag.mean()), 4),
        }
        fitted[name] = m
        r = results[name]
        print(f"\n== {name}: fit {fit_s:.0f}s, macro-F1 {r['macro_f1']}, "
              f"detect {r['default_threshold']['attack_detection_rate']:.4f}, "
              f"FP/day {r['default_threshold']['false_positives_per_day']}, "
              f"unseen {r['unseen_detection_rate_overall']}")
        if name == "LightGBM":
            cm = confusion_matrix(yte, pred)
            fig, ax = plt.subplots(figsize=(8, 6.5))
            cmn = cm / cm.sum(1, keepdims=True)
            ax.imshow(cmn, cmap="Blues")
            for i in range(len(classes)):
                for j in range(len(classes)):
                    if cm[i, j]:
                        ax.text(j, i, f"{cm[i, j]}", ha="center", va="center", fontsize=7,
                                color="white" if cmn[i, j] > .5 else "black")
            ax.set_xticks(range(len(classes)), classes, rotation=45, ha="right", fontsize=8)
            ax.set_yticks(range(len(classes)), classes, fontsize=8)
            ax.set(xlabel="predicted", ylabel="true", title="LightGBM confusion matrix (test, counts)")
            plt.tight_layout(); plt.savefig(FIG / "ids_confusion_lightgbm.png", dpi=110); plt.close()

    # ---------- SHAP on LightGBM (fast exact TreeSHAP) ----------
    best = fitted["LightGBM"]
    rng = np.random.default_rng(14)
    idx = rng.choice(len(Xte), 3000, replace=False)
    explainer = shap.TreeExplainer(best)
    sv = explainer.shap_values(Xte[idx])
    sv = np.stack(sv, -1) if isinstance(sv, list) else sv            # (n, features, classes)
    global_imp = pd.Series(np.abs(sv).mean((0, 2)), index=feats).sort_values(ascending=False)
    fig, ax = plt.subplots(figsize=(8, 6))
    global_imp.head(15)[::-1].plot.barh(ax=ax, color="tab:purple")
    ax.set(title="LightGBM: mean |SHAP| over all classes (top 15)", xlabel="mean |SHAP value|")
    plt.tight_layout(); plt.savefig(FIG / "ids_shap_global.png", dpi=110); plt.close()

    # one example alert per seen attack class, explained in plain language
    examples = {}
    for c in cicids.SEEN:
        pos = np.where((yte[idx] == cid[c]) & (best.predict(Xte[idx]) == cid[c]))[0]
        if not len(pos):
            continue
        i = pos[0]
        contrib = pd.Series(sv[i, :, cid[c]], index=feats).sort_values(ascending=False).head(3)
        row = test.iloc[idx[i]]
        examples[c] = {
            "top_features": {f: {"value": float(row[f]), "shap": round(float(v), 3)} for f, v in contrib.items()},
            "reason": f"Flagged as {c} mainly because of " + ", ".join(
                f"{f} = {row[f]:,.0f}" for f in contrib.index) + ".",
        }

    results["shap"] = {"model": "LightGBM", "top15_global": global_imp.head(15).round(4).to_dict(),
                       "examples": examples}
    results["setup"] = {"seen_classes": cicids.SEEN, "unseen_classes": cicids.UNSEEN,
                        "train_rows": len(Xtr), "test_rows": len(Xte), "unseen_rows": len(Xun),
                        "features": len(feats), "benign_flows_per_day": round(cicids.BENIGN_PER_DAY)}
    (config.PROCESSED / "ids_results.json").write_text(json.dumps(results, indent=2))
    joblib.dump({"model": best, "features": feats, "classes": classes}, config.MODELS / "ids_lightgbm.joblib")

    # model comparison figure
    rows = []
    for n in ("RandomForest", "XGBoost", "LightGBM"):
        r = results[n]
        rows.append({"model": n, "macro-F1": r["macro_f1"],
                     "detection": r["default_threshold"]["attack_detection_rate"],
                     "FP/day": r["default_threshold"]["false_positives_per_day"],
                     "unseen detected": r["unseen_detection_rate_overall"]})
    print("\n" + pd.DataFrame(rows).to_string(index=False))
    print("\nSHAP top 5:", list(global_imp.head(5).index))
    for c, e in examples.items():
        print(" ", e["reason"])


if __name__ == "__main__":
    main()
