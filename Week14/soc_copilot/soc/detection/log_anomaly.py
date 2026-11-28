"""Log anomaly detection on PayRah's own logs: template counts + Isolation Forest vs DeepLog LSTM.

Input is the Drain3 template id of every log line (soc.pipeline.parse), so the models never
read raw text and never see the ground truth.

* Count model: for each (host, 5-minute window) count how often each template appears, then
  Isolation Forest on log1p(counts) + hour of day. It catches "too many / unusual mix".
* DeepLog (Du et al., CCS 2017): an LSTM reads the last 10 templates of a host and predicts
  the next one. If the real next template is not in its top-3 guesses, that line is anomalous.
  It catches "unusual order / never-seen step".

Train on days 1-6 (no attacks), test on day 7 (24 Nov, PKT), which holds the 3 attacks.
Both are scored per (host, 5-min window) so they can be compared. A window is truly
anomalous if any of its lines belongs to an attack.

    python -m soc.detection.log_anomaly
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import torch
from sklearn.ensemble import IsolationForest
from sklearn.metrics import precision_recall_fscore_support
from torch import nn

from soc import config
from soc.pipeline.parse import LogParser

WIN = "5min"
H, TOPK = 10, 3
torch.manual_seed(14)


def load_logs() -> pd.DataFrame:
    df = pd.read_json(config.REPLAY / "logs.jsonl", lines=True)
    parser = LogParser()
    df["tpl"] = [parser.parse(m).template_id for m in df.message]
    df["ts"] = pd.to_datetime(df.ts, utc=True, format="ISO8601").dt.tz_convert("Asia/Karachi")
    df["attack"] = df._attack.notna()
    df["win"] = df.ts.dt.floor(WIN)
    test_day = df.ts.dt.date.max()
    df["split"] = np.where(df.ts.dt.date == test_day, "test", "train")
    return df.sort_values("ts").reset_index(drop=True)


# ---------- count model ----------
def count_matrix(df: pd.DataFrame, vocab: list[int]) -> pd.DataFrame:
    c = df.groupby(["host", "win", "tpl"]).size().unstack(fill_value=0)
    c = c.reindex(columns=vocab, fill_value=0)
    c["other"] = df[~df.tpl.isin(vocab)].groupby(["host", "win"]).size().reindex(c.index, fill_value=0)
    return c


def count_models(df: pd.DataFrame, vocab: list[int]) -> dict[str, pd.Series]:
    """Three count-based detectors, from the one the task names to the one that works.

    1. raw counts + IsolationForest (as specified). 80 SSH failures on pay-db-01 look like
       the scanner noise jump-01 gets every day, so the attack does not stand out.
    2. per-host z-scores + IsolationForest: each count becomes "how unusual for THIS host at
       THIS 4-hour block". The z-scores separate attacks well (attack windows z 7-173,
       training max 6), but Isolation Forest **saturates**: a point beyond the training range
       lands in the same leaf as the most extreme training point, so z=173 scores like z=6.
    3. per-host z-scores + a threshold at the largest max-z seen in training. The simplest
       one, and the best.
    """
    cm = count_matrix(df, vocab)
    split = df.groupby(["host", "win"]).split.first().reindex(cm.index)
    tr = (split == "train").values
    host = cm.index.get_level_values("host")
    block = cm.index.get_level_values("win").hour // 4                    # six 4-hour blocks
    key = pd.MultiIndex.from_arrays([host, block])
    # baseline per (host, block) over all train windows, counting empty windows as zero
    n_days = df[df.split == "train"].ts.dt.date.nunique()
    windows_per_block = n_days * 4 * 12
    sums = cm[tr].groupby(key[tr]).sum()
    sq = (cm[tr] ** 2).groupby(key[tr]).sum()
    mean = sums / windows_per_block
    std = np.sqrt((sq / windows_per_block - mean ** 2).clip(lower=0))
    mu = mean.reindex(key).fillna(0).values
    sd = np.maximum(std.reindex(key).fillna(0).values, 1.0)
    Z = (cm.values - mu) / sd

    def iso_flags(X):
        iso = IsolationForest(n_estimators=300, random_state=14).fit(X[tr])
        s = -iso.score_samples(X)
        return pd.Series(s >= np.percentile(s[tr], 99.5), index=cm.index)[~tr]

    hours = cm.index.get_level_values("win").hour.values
    raw = np.c_[np.log1p(cm.values), np.sin(2 * np.pi * hours / 24), np.cos(2 * np.pi * hours / 24)]
    maxz = Z.max(1)
    return {
        "RawCounts+IsolationForest": iso_flags(raw),
        "HostZ+IsolationForest": iso_flags(np.c_[Z, np.log1p(cm.values.sum(1))]),
        "HostZ-threshold(max z > train max)": pd.Series(maxz > maxz[tr].max(), index=cm.index)[~tr],
    }


# ---------- DeepLog ----------
class DeepLog(nn.Module):
    def __init__(self, n_keys: int, hidden: int = 64):
        super().__init__()
        self.emb = nn.Embedding(n_keys, 16)
        self.lstm = nn.LSTM(16, hidden, num_layers=2, batch_first=True)
        self.out = nn.Linear(hidden, n_keys)

    def forward(self, x):
        h, _ = self.lstm(self.emb(x))
        return self.out(h[:, -1])


def sequences(keys: np.ndarray):
    if len(keys) <= H:
        return np.empty((0, H), int), np.empty(0, int), np.empty(0, int)
    idx = np.arange(H, len(keys))
    X = np.stack([keys[i - H:i] for i in idx])
    return X, keys[idx], idx


def deeplog(df: pd.DataFrame, vocab: list[int]) -> pd.Series:
    kmap = {t: i + 1 for i, t in enumerate(vocab)}           # 0 = unknown template
    df = df.assign(key=df.tpl.map(kmap).fillna(0).astype(int))
    Xs, ys = [], []
    for _, g in df[df.split == "train"].groupby("host"):
        X, y, _ = sequences(g.key.values)
        Xs.append(X); ys.append(y)
    X, y = torch.tensor(np.concatenate(Xs)), torch.tensor(np.concatenate(ys))
    model = DeepLog(len(vocab) + 1)
    opt = torch.optim.Adam(model.parameters(), lr=2e-3)
    for ep in range(6):
        perm = torch.randperm(len(X))
        for i in range(0, len(X), 512):
            b = perm[i:i + 512]
            loss = nn.functional.cross_entropy(model(X[b]), y[b])
            opt.zero_grad(); loss.backward(); opt.step()
        print(f"    DeepLog epoch {ep + 1}: loss {loss.item():.3f}")
    model.eval()

    # test: each host's day-7 lines, with the previous H lines as context
    flags = []
    for host, g in df.groupby("host"):
        keys = g.key.values
        X, y, idx = sequences(keys)
        test_rows = (g.split.values[idx] == "test")
        if not test_rows.any():
            continue
        with torch.no_grad():
            top = model(torch.tensor(X[test_rows])).topk(TOPK, dim=1).indices.numpy()
        anomalous = ~(top == y[test_rows][:, None]).any(1) | (y[test_rows] == 0)
        # .iloc keeps the timezone; .values would drop it and no window would match the truth
        flags.append(pd.DataFrame({"host": host, "win": g.win.iloc[idx[test_rows]].reset_index(drop=True),
                                   "a": anomalous}))
    f = pd.concat(flags)
    return f.groupby(["host", "win"]).a.any()


def main():
    df = load_logs()
    vocab = sorted(df[df.split == "train"].tpl.unique())
    truth = df[df.split == "test"].groupby(["host", "win"]).attack.any()
    print(f"lines {len(df):,}  templates(train) {len(vocab)}  test windows {len(truth):,} "
          f"(attack windows {int(truth.sum())})")

    out = {}
    for name, pred in {**count_models(df, vocab), "DeepLog-LSTM": deeplog(df, vocab)}.items():
        pred = pred.reindex(truth.index, fill_value=False)
        p, r, f1, _ = precision_recall_fscore_support(truth, pred, average="binary", zero_division=0)
        fp = int((pred & ~truth).sum())
        caught = {}
        for aid in ("A1", "A2", "A3"):
            w = df[(df._attack == aid)].groupby(["host", "win"]).size().index
            caught[aid] = f"{int(pred.reindex(w, fill_value=False).sum())}/{len(w)} windows"
        out[name] = {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f1, 3),
                     "false_positive_windows_per_day": fp, "attack_windows_caught": caught}
        print(f"== {name}: P {p:.3f} R {r:.3f} F1 {f1:.3f}  FP windows/day {fp}  {caught}")
    (config.PROCESSED / "log_anomaly_results.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
