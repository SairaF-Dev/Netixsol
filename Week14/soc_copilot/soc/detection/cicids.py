"""CIC-IDS2017 loading, cleaning and splitting, shared by the supervised and unsupervised models.

Design decision: some attack families are held out as "unseen" (zero-day stand-ins).
  * SEEN   classes: the supervised models train on them (DoS, DDoS, FTP/SSH brute force).
  * UNSEEN classes: never in any training set (PortScan, Bot, Web attacks, Infiltration,
    Heartbleed). Both families of models are tested on them: a supervised model can only
    recognise what it was taught, while an anomaly model trained on normal traffic only
    has a chance on anything that looks abnormal. That is the Day 2 comparison.
  * The unsupervised models train on **Monday** (a day with 100% benign traffic) only.

    python -m soc.detection.cicids      # builds data/processed/cic/*.parquet once
"""
from __future__ import annotations

import glob

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from soc import config

CIC_DIR = config.RAW / "cicids2017"
OUT = config.PROCESSED / "cic"
SEED = 14

SEEN = ["DoS Hulk", "DDoS", "DoS GoldenEye", "DoS slowloris", "DoS Slowhttptest", "FTP-Patator", "SSH-Patator"]
UNSEEN = ["PortScan", "Bot", "Web Attack - Brute Force", "Web Attack - XSS", "Web Attack - Sql Injection",
          "Infiltration", "Heartbleed"]
BENIGN_SAMPLE = 300_000      # benign flows from Tue-Fri for the supervised set
ATTACK_CAP = 40_000          # per class, keeps DoS Hulk from drowning the others
MONDAY_SAMPLE = 200_000      # benign-only training data for the anomaly models
# Benign flows per day in CIC-IDS2017 (2,273,097 benign over 5 days). FP/day = FPR x this.
BENIGN_PER_DAY = 2_273_097 / 5


def load_raw() -> pd.DataFrame:
    frames = []
    for f in sorted(glob.glob(str(CIC_DIR / "*.csv"))):
        df = pd.read_csv(f, encoding="latin-1", low_memory=False)
        df.columns = [c.strip() for c in df.columns]
        df["day"] = f.split("\\")[-1].split("/")[-1].split("-")[0]
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    df["Label"] = df["Label"].str.replace(r"^Web Attack.*?(Brute Force|XSS|Sql Injection)$",
                                          r"Web Attack - \1", regex=True)
    return df


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    df = df.drop(columns=["Fwd Header Length.1"], errors="ignore")
    feats = [c for c in df.columns if c not in ("Label", "day")]
    df[feats] = df[feats].apply(pd.to_numeric, errors="coerce").astype("float32")
    df[feats] = df[feats].replace([np.inf, -np.inf], np.nan)
    before = len(df)
    df = df.dropna(subset=feats)
    df = df.drop_duplicates(subset=feats + ["Label"])
    const = [c for c in feats if df[c].nunique() <= 1]
    feats = [c for c in feats if c not in const]
    print(f"clean: {before:,} -> {len(df):,} rows (NaN/inf + duplicates); dropped constant cols: {const}")
    return df[feats + ["Label", "day"]], feats


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    df, feats = clean(load_raw())
    monday = df[df.day == "Monday"]
    rest = df[df.day != "Monday"]

    benign = rest[rest.Label == "BENIGN"].sample(BENIGN_SAMPLE, random_state=SEED)
    seen = pd.concat([g.sample(min(len(g), ATTACK_CAP), random_state=SEED)
                      for _, g in rest[rest.Label.isin(SEEN)].groupby("Label")])
    unseen = pd.concat([g.sample(min(len(g), ATTACK_CAP), random_state=SEED)
                        for _, g in rest[rest.Label.isin(UNSEEN)].groupby("Label")])
    sup = pd.concat([benign, seen])
    train, test = train_test_split(sup, test_size=0.3, stratify=sup.Label, random_state=SEED)
    normal = monday.sample(min(len(monday), MONDAY_SAMPLE), random_state=SEED)

    for name, part in {"train": train, "test": test, "unseen": unseen, "monday_normal": normal}.items():
        part.reset_index(drop=True).to_parquet(OUT / f"{name}.parquet")
        print(f"{name:14s} {len(part):>8,}  {part.Label.value_counts().to_dict()}")
    pd.Series(feats).to_csv(OUT / "features.csv", index=False, header=False)


def load(name: str) -> pd.DataFrame:
    return pd.read_parquet(OUT / f"{name}.parquet")


def features() -> list[str]:
    return pd.read_csv(OUT / "features.csv", header=None)[0].tolist()


if __name__ == "__main__":
    build()
