"""Demo: a zero-day the supervised IDS misses and the anomaly detector catches.

Heartbleed and Infiltration were never in any training set (soc.detection.cicids UNSEEN).
For a few such flows, print the supervised LightGBM verdict next to the autoencoder /
Isolation Forest anomaly verdict.

    python scripts/demo_zero_day.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import joblib  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402

from soc import config  # noqa: E402
from soc.detection import anomaly, cicids  # noqa: E402

ids = joblib.load(config.MODELS / "ids_lightgbm.joblib")
an = joblib.load(config.MODELS / "anomaly_iforest.joblib")
feats = an["features"]
ae = anomaly.AE(len(feats))
ae.load_state_dict(torch.load(config.MODELS / "anomaly_autoencoder.pt"))
ae.eval()

normal = cicids.load("monday_normal").sample(5000, random_state=1)
unseen = cicids.load("unseen")
prep = lambda df: np.clip(an["scaler"].transform(anomaly.slog(df[feats].values)), -10, 10).astype("float32")
ae_thr = float(np.percentile(anomaly.ae_score(ae, prep(normal)), anomaly.PCTL))

print(f"{'flow':28s} {'supervised IDS (LightGBM)':34s} {'autoencoder':22s} {'isolation forest'}")
for label in ("Heartbleed", "Infiltration", "PortScan"):
    rows = unseen[unseen.Label == label].head(3)
    proba = ids["model"].predict_proba(rows[ids["features"]].values)
    benign = ids["classes"].index("BENIGN")
    ae_s = anomaly.ae_score(ae, prep(rows))
    if_s = -an["iforest"].score_samples(prep(rows))
    for i in range(len(rows)):
        sup = "BENIGN (missed)" if proba[i].argmax() == benign else f"attack: {ids['classes'][proba[i].argmax()]}"
        print(f"{label + ' #' + str(i + 1):28s} {sup:34s} "
              f"{('ANOMALY' if ae_s[i] >= ae_thr else 'normal') + f' ({ae_s[i]:.2f})':22s} "
              f"{'ANOMALY' if if_s[i] >= an['threshold'] else 'normal'} ({if_s[i]:.2f})")
print(f"\nautoencoder threshold {ae_thr:.2f} (99.5th pct of normal Monday traffic); "
      f"isolation forest threshold {an['threshold']:.2f}")
