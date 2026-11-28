"""Unsupervised anomaly detection on CIC-IDS2017: Isolation Forest vs One-Class SVM vs autoencoder.

All three are trained on **Monday only** (100% benign traffic) and never see an attack.
Each one gives an anomaly score. The alert threshold is the 99.5th percentile of the score
on held-out Monday flows (about 0.5% of normal traffic flagged). We then measure:
  * detection rate per attack class, both SEEN and UNSEEN (zero-day stand-ins)
  * the false-positive rate on benign flows from *other* days (Tue-Fri), which is the honest
    number, because normal traffic drifts from day to day
  * ROC-AUC (threshold-free ranking quality)

    python -m soc.detection.anomaly
"""
from __future__ import annotations

import json
import time

import joblib
import matplotlib
import numpy as np
import pandas as pd
import torch
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM
from torch import nn

from soc import config
from soc.detection import cicids

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

FIG = config.ROOT / "docs" / "figures"
PCTL = 99.5
torch.manual_seed(14)


def slog(x: np.ndarray) -> np.ndarray:
    """Signed log: flow features span 0..1e8 and a few are -1; this squashes the range."""
    return np.sign(x) * np.log1p(np.abs(x))


class AE(nn.Module):
    def __init__(self, d: int):
        super().__init__()
        self.enc = nn.Sequential(nn.Linear(d, 64), nn.ReLU(), nn.Linear(64, 16), nn.ReLU(), nn.Linear(16, 8))
        self.dec = nn.Sequential(nn.Linear(8, 16), nn.ReLU(), nn.Linear(16, 64), nn.ReLU(), nn.Linear(64, d))

    def forward(self, x):
        return self.dec(self.enc(x))


def train_ae(X: np.ndarray, epochs: int = 20) -> AE:
    model = AE(X.shape[1])
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    Xt = torch.tensor(X, dtype=torch.float32)
    for ep in range(epochs):
        perm = torch.randperm(len(Xt))
        tot = 0.0
        for i in range(0, len(Xt), 1024):
            b = Xt[perm[i:i + 1024]]
            loss = ((model(b) - b) ** 2).mean()
            opt.zero_grad(); loss.backward(); opt.step()
            tot += loss.item() * len(b)
        if ep % 5 == 4:
            print(f"    AE epoch {ep + 1}: loss {tot / len(Xt):.4f}")
    return model.eval()


def ae_score(model: AE, X: np.ndarray) -> np.ndarray:
    with torch.no_grad():
        Xt = torch.tensor(X, dtype=torch.float32)
        return ((model(Xt) - Xt) ** 2).mean(1).numpy()


def main():
    feats = cicids.features()
    normal = cicids.load("monday_normal").sample(frac=1, random_state=14)
    test = pd.concat([cicids.load("test"), cicids.load("unseen")], ignore_index=True)
    n_tr = int(len(normal) * 0.8)
    scaler = StandardScaler().fit(slog(normal[feats].values[:n_tr]))
    tf = lambda df: np.clip(scaler.transform(slog(df[feats].values)), -10, 10).astype("float32")
    Xn_tr, Xn_val, Xte = tf(normal.iloc[:n_tr]), tf(normal.iloc[n_tr:]), tf(test)
    y_att = (test.Label != "BENIGN").values
    benign = ~y_att
    print(f"train(normal Monday) {len(Xn_tr):,}  val {len(Xn_val):,}  test {len(Xte):,} "
          f"(benign {benign.sum():,}, attacks {y_att.sum():,})")

    scorers = {}
    t0 = time.time()
    iso = IsolationForest(n_estimators=300, max_samples=512, random_state=14, n_jobs=-1).fit(Xn_tr)
    scorers["IsolationForest"] = (lambda X: -iso.score_samples(X), time.time() - t0)

    t0 = time.time()
    sub = Xn_tr[np.random.default_rng(14).choice(len(Xn_tr), 15000, replace=False)]
    ocsvm = OneClassSVM(kernel="rbf", nu=0.01, gamma="scale").fit(sub)   # O(n^2): trained on 15k
    scorers["OneClassSVM"] = (lambda X: -ocsvm.decision_function(X), time.time() - t0)

    t0 = time.time()
    ae = train_ae(Xn_tr)
    scorers["Autoencoder"] = (lambda X: ae_score(ae, X), time.time() - t0)

    results = {}
    per_class = {}
    for name, (score, fit_s) in scorers.items():
        thr = float(np.percentile(score(Xn_val), PCTL))
        t0 = time.time()
        s = score(Xte)
        sc_s = time.time() - t0
        flag = s >= thr
        fpr = float(flag[benign].mean())
        per_class[name] = test.assign(f=flag).groupby("Label").f.mean()
        results[name] = {
            "fit_seconds": round(fit_s, 1),
            "flows_per_second": int(len(Xte) / sc_s),
            "roc_auc": round(roc_auc_score(y_att, s), 4),
            "threshold": f"{PCTL}th percentile of held-out Monday scores",
            "benign_fpr_other_days": round(fpr, 5),
            "false_positives_per_day": round(fpr * cicids.BENIGN_PER_DAY),
            "detection_seen": round(float(flag[test.Label.isin(cicids.SEEN).values].mean()), 4),
            "detection_unseen": round(float(flag[test.Label.isin(cicids.UNSEEN).values].mean()), 4),
            "detection_by_class": per_class[name].drop("BENIGN").round(4).to_dict(),
            # descriptive trade-off curve: thresholds set on the benign test scores themselves
            "at_fp_budget": {
                f"{b}_per_day": {
                    "detection_unseen": round(float((s[test.Label.isin(cicids.UNSEEN).values] >= t).mean()), 4),
                    "detection_seen": round(float((s[test.Label.isin(cicids.SEEN).values] >= t).mean()), 4),
                } for b in (100, 1000, 10000)
                for t in [float(np.quantile(s[benign], 1 - b / cicids.BENIGN_PER_DAY))]
            },
        }
        r = results[name]
        print(f"== {name}: AUC {r['roc_auc']}, FP/day {r['false_positives_per_day']:,}, "
              f"seen {r['detection_seen']}, unseen {r['detection_unseen']}")

    # compare with the supervised model on the unseen classes
    ids = json.loads((config.PROCESSED / "ids_results.json").read_text())
    sup = pd.Series(ids["LightGBM"]["unseen_detection_rate_by_class"])
    tab = pd.DataFrame({n: per_class[n].drop("BENIGN") for n in scorers})
    tab["LightGBM (supervised)"] = sup.reindex(tab.index)
    tab.loc[cicids.SEEN, "LightGBM (supervised)"] = [
        ids["LightGBM"]["per_class"][c]["recall"] for c in cicids.SEEN]
    tab = tab.loc[cicids.SEEN + cicids.UNSEEN]
    fig, ax = plt.subplots(figsize=(9, 7))
    im = ax.imshow(tab.values, cmap="RdYlGn", vmin=0, vmax=1, aspect="auto")
    for i in range(tab.shape[0]):
        for j in range(tab.shape[1]):
            ax.text(j, i, f"{tab.values[i, j]:.2f}", ha="center", va="center", fontsize=8)
    ax.set_xticks(range(tab.shape[1]), tab.columns, rotation=20, ha="right", fontsize=8)
    ax.set_yticks(range(tab.shape[0]), [("" if c in cicids.SEEN else "UNSEEN  ") + c for c in tab.index], fontsize=8)
    ax.axhline(len(cicids.SEEN) - .5, color="black", lw=2)
    ax.set_title("Detection rate per attack class (top: seen in supervised training, bottom: unseen)")
    plt.colorbar(im, ax=ax, fraction=.03)
    plt.tight_layout(); plt.savefig(FIG / "anomaly_vs_supervised.png", dpi=110); plt.close()

    results["comparison_table"] = tab.round(4).to_dict()
    (config.PROCESSED / "anomaly_results.json").write_text(json.dumps(results, indent=2))
    joblib.dump({"scaler": scaler, "iforest": iso, "features": feats,
                 "threshold": float(np.percentile(-iso.score_samples(Xn_val), PCTL))},
                config.MODELS / "anomaly_iforest.joblib")
    torch.save(ae.state_dict(), config.MODELS / "anomaly_autoencoder.pt")
    print("\n" + tab.round(3).to_string())


if __name__ == "__main__":
    main()
