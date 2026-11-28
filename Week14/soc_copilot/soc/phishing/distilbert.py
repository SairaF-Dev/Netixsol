"""Fine-tune DistilBERT (distilbert-base-uncased) for phishing email classification.

CPU budget: a 4,000-email stratified sample of the public train split, max 192 tokens,
2 epochs. Bigger runs (all 14k, 512 tokens) are better done on a GPU; pass --n-train /
--max-len to change. Predictions for the public test set and the UrduLish set are saved
for the comparison in soc.phishing.compare.

    python -m soc.phishing.distilbert
"""
from __future__ import annotations

import argparse
import json
import os
import time

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader, TensorDataset
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from soc import config
from soc.phishing import data

NAME = "distilbert-base-uncased"
OUT = config.MODELS / "distilbert_phish"
torch.manual_seed(14)
torch.set_num_threads(os.cpu_count() or 4)


def encode(tok, texts, max_len):
    enc = tok(list(texts), truncation=True, max_length=max_len, padding="max_length", return_tensors="pt")
    return enc["input_ids"], enc["attention_mask"]


@torch.no_grad()
def predict(model, tok, texts, max_len, bs=64) -> np.ndarray:
    model.eval()
    probs = []
    for i in range(0, len(texts), bs):
        ids, mask = encode(tok, texts[i:i + bs], max_len)
        probs.append(torch.softmax(model(input_ids=ids, attention_mask=mask).logits, -1)[:, 1].numpy())
    return np.concatenate(probs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-train", type=int, default=4000)
    ap.add_argument("--max-len", type=int, default=192)
    ap.add_argument("--epochs", type=int, default=2)
    a = ap.parse_args()

    tr, te = data.public()
    if a.n_train < len(tr):            # stratified sample, keeps the 37% phishing share
        from sklearn.model_selection import train_test_split
        tr, _ = train_test_split(tr, train_size=a.n_train, stratify=tr.label, random_state=14)
    tok = AutoTokenizer.from_pretrained(NAME)
    model = AutoModelForSequenceClassification.from_pretrained(NAME, num_labels=2)
    ids, mask = encode(tok, tr.text, a.max_len)
    dl = DataLoader(TensorDataset(ids, mask, torch.tensor(tr.label.values)), batch_size=16, shuffle=True)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-5, weight_decay=0.01)
    steps = len(dl) * a.epochs
    sched = get_linear_schedule_with_warmup(opt, int(0.1 * steps), steps)
    t0 = time.time()
    model.train()
    for ep in range(a.epochs):
        for step, (x, m, y) in enumerate(dl):
            loss = model(input_ids=x, attention_mask=m, labels=y).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad()
            if step % 50 == 0:
                print(f"epoch {ep + 1} step {step}/{len(dl)} loss {loss.item():.3f} ({time.time() - t0:.0f}s)", flush=True)
    train_s = time.time() - t0
    model.save_pretrained(OUT); tok.save_pretrained(OUT)

    t0 = time.time()
    p_test = predict(model, tok, te.text.tolist(), a.max_len)
    infer_s = time.time() - t0
    u = data.urdulish()
    p_u = predict(model, tok, u.text.tolist(), a.max_len)
    pd.DataFrame({"p": p_test, "label": te.label}).to_parquet(config.PROCESSED / "phish_distilbert_test.parquet")
    pd.DataFrame({"id": u.id, "p": p_u, "label": u.label}).to_parquet(config.PROCESSED / "phish_distilbert_urdulish.parquet")
    meta = {"n_train": len(tr), "max_len": a.max_len, "epochs": a.epochs, "train_seconds": round(train_s),
            "test_emails_per_second": round(len(te) / infer_s, 1)}
    (config.PROCESSED / "phish_distilbert_meta.json").write_text(json.dumps(meta, indent=2))
    print(meta)


if __name__ == "__main__":
    main()
