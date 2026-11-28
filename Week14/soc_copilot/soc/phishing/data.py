"""Phishing email datasets.

* public: zefang-liu/phishing-email-dataset (Hugging Face, LGPL-3.0), 18,650 emails
  (Enron + other public corpora), body text only, labels "Safe Email" / "Phishing Email".
* urdulish: 40 hand-written Roman-Urdu/English emails (eval/data/urdulish_emails.jsonl),
  20 phishing in local scam styles (JazzCash, CNIC, OTP, FBR, CEO gift cards), 20 benign,
  including hard negatives (a bank's real "never share your OTP" warning). Test only.
* payrah: the simulated PayRah mailbox with headers (SPF/DKIM/Reply-To) and URLs.
"""
from __future__ import annotations

import json

import pandas as pd
from sklearn.model_selection import train_test_split

from soc import config

SEED = 14


def public() -> tuple[pd.DataFrame, pd.DataFrame]:
    df = pd.read_csv(config.RAW / "phishing" / "Phishing_Email.csv")
    df = df.rename(columns={"Email Text": "text", "Email Type": "type"})[["text", "type"]]
    df["text"] = df.text.fillna("").astype(str).str.strip()
    df = df[(df.text.str.len() > 20) & (df.text.str.lower() != "empty")]
    df = df.drop_duplicates("text")
    df["label"] = (df.type == "Phishing Email").astype(int)
    tr, te = train_test_split(df[["text", "label"]], test_size=0.2, stratify=df.label, random_state=SEED)
    return tr.reset_index(drop=True), te.reset_index(drop=True)


def urdulish() -> pd.DataFrame:
    rows = [json.loads(l) for l in open(config.ROOT / "eval" / "data" / "urdulish_emails.jsonl", encoding="utf-8")]
    df = pd.DataFrame(rows)
    df["text"] = df.subject + "\n" + df.text
    return df[["id", "text", "label"]]


def payrah() -> pd.DataFrame:
    rows = [json.loads(l) for l in open(config.REPLAY / "emails.jsonl", encoding="utf-8")]
    df = pd.DataFrame(rows)
    df["text"] = df.subject + "\n" + df.body
    df["label"] = df._label
    return df
