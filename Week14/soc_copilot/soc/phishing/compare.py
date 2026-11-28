"""Day 3 task 1-2: compare TF-IDF+LR vs DistilBERT vs LLM zero-shot, on English and UrduLish;
evaluate the full PayRah scorer (text + headers + URLs); show the feedback loop.

    python -m soc.phishing.compare
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

from soc import config
from soc.phishing import data
from soc.phishing import email_model as em

# LLM zero-shot runs on a free tier (about 10 requests/min), so it is scored on a stratified 100-email
# sample of the public test set (plus all 40 UrduLish); TF-IDF and DistilBERT are ALSO scored on that
# same sample, so the three are compared on identical emails. Answers are cached.
LLM_SAMPLE = 100
ZS_MODEL = "gemini-3.5-flash-lite"   # one model for the whole zero-shot run (its own free quota)
ZS_THREADS = 2


def m(y, p, thr=0.5) -> dict:
    y, p = np.asarray(y), np.asarray(p)
    yhat = p >= thr
    out = {"precision": round(precision_score(y, yhat, zero_division=0), 4),
           "recall": round(recall_score(y, yhat, zero_division=0), 4),
           "f1": round(f1_score(y, yhat, zero_division=0), 4),
           "false_positive_rate": round(float(yhat[y == 0].mean()), 4)}
    if len(set(y)) > 1:
        out["roc_auc"] = round(roc_auc_score(y, p), 4)
    return out


def _zs(text: str) -> dict | None:
    try:
        return em.llm_zero_shot(text, ZS_MODEL)
    except Exception as e:                    # quota / outage: count it, do not crash the comparison
        print(f"  zero-shot failed: {type(e).__name__}")
        return None


def llm_batch(texts: list[str]) -> list[dict | None]:
    with ThreadPoolExecutor(ZS_THREADS) as ex:
        return list(ex.map(_zs, texts))


def main():
    res = {}
    _, te = data.public()
    u = data.urdulish()
    em.reset_feedback()
    tm = em.train_text()

    # ---- the three text classifiers ----
    sample = te.groupby("label", group_keys=False).sample(LLM_SAMPLE // 2, random_state=14)
    t0 = time.time(); p_tfidf_all = tm.predict_proba(te.text); t_tfidf = time.time() - t0
    res["tfidf_lr"] = {"public_test_full": m(te.label, p_tfidf_all),
                       "public_test_llm_sample": m(sample.label, tm.predict_proba(sample.text)),
                       "urdulish": m(u.label, tm.predict_proba(u.text)),
                       "emails_per_second": round(len(te) / t_tfidf)}
    dpath = config.PROCESSED / "phish_distilbert_test.parquet"
    if dpath.exists():
        dt = pd.read_parquet(dpath); du = pd.read_parquet(config.PROCESSED / "phish_distilbert_urdulish.parquet")
        dt.index = te.index
        meta = json.loads((config.PROCESSED / "phish_distilbert_meta.json").read_text())
        res["distilbert"] = {"public_test_full": m(dt.label, dt.p),
                             "public_test_llm_sample": m(sample.label, dt.loc[sample.index, "p"]),
                             "urdulish": m(du.label, du.p), **meta}
    t0 = time.time()
    z_s = llm_batch(sample.text.tolist())
    z_u = llm_batch(u.text.tolist())
    ok_s = [i for i, z in enumerate(z_s) if z]
    ok_u = [i for i, z in enumerate(z_u) if z]
    res["llm_zero_shot"] = {"model": ZS_MODEL or em.llm.MODEL,
                            "answered": f"{len(ok_s)}/{len(z_s)} public, {len(ok_u)}/{len(z_u)} urdulish",
                            "public_test_llm_sample": m(sample.label.values[ok_s], [z_s[i]["p_phishing"] for i in ok_s]),
                            "urdulish": m(u.label.values[ok_u], [z_u[i]["p_phishing"] for i in ok_u]),
                            "seconds_for_340_emails_8_threads_cached_or_not": round(time.time() - t0)}
    per_u = u[["id", "label"]].assign(tfidf=tm.predict_proba(u.text).round(2),
                                      llm=[round(z["p_phishing"], 2) if z else None for z in z_u])
    if dpath.exists():
        per_u["distilbert"] = du.p.round(2).values
    res["urdulish_per_email"] = per_u.to_dict("records")

    # ---- full PayRah scorer: text + headers + URLs on the simulated mailbox ----
    pr = data.payrah()
    scored = [em.score_email(e, tm) for e in pr.to_dict("records")]
    pr["score"] = [s["score"] for s in scored]
    text_only = tm.predict_proba(pr.text)
    res["payrah_mailbox"] = {"emails": len(pr), "phishing": int(pr.label.sum()),
                             "text_only": m(pr.label, text_only), "text_headers_urls": m(pr.label, pr.score, 0.7),
                             "a1_attack_email": next(s for s, e in zip(scored, pr.to_dict("records"))
                                                     if e["_attack"] == "A1")}

    # ---- employee explanations ----
    a1 = pr[pr._attack == "A1"].iloc[0].to_dict()
    u02 = {"subject": "", "body": u[u.id == "u02"].text.iloc[0], "sender": "lucky-draw@prize-pk.com"}
    res["explanations"] = {"A1_email": em.explain_for_employee(a1, em.score_email(a1, tm)),
                           "urdulish_u02": em.explain_for_employee(u02, em.score_email(u02, tm))}

    # ---- feedback loop demo: a missed UrduLish phish is reported, then a NEW variant is caught ----
    missed = u[(u.label == 1)].assign(p=tm.predict_proba(u[u.label == 1].text)).sort_values("p").iloc[0]
    variant = {"subject": "Payroll update zaroori",
               "body": "Dear team member, aap ki December salary ka letter tayyar hai. Apna PayRah SSO password daal "
                       "kar letter download karein warna payment ruk jayegi: https://payrah-payroll.portal-docs.top/login",
               "sender": "hr@payrah-docs.com", "spf": "fail", "dkim": "none"}
    before_v = em.score_email(variant, tm)
    p_before = float(tm.predict_proba([missed.text])[0])
    fb = em.report_phishing({"subject": "", "body": missed.text}, reporter="ikhlaas.lahiah")
    tm2 = em.load_text()
    after_v = em.score_email(variant, tm2)
    res["feedback_loop"] = {
        "reported_email": missed.id, "its_text_score_before": round(p_before, 3),
        "its_text_score_after_retrain": round(float(tm2.predict_proba([missed.text])[0]), 3),
        "report_result": fb,
        "unseen_variant_before": {"score": before_v["score"], "text": before_v["signals"]["text"],
                                  "url": before_v["signals"]["url"], "blocked": before_v["blocked_urls"]},
        "unseen_variant_after": {"score": after_v["score"], "text": after_v["signals"]["text"],
                                 "url": after_v["signals"]["url"], "blocked": after_v["blocked_urls"]},
    }
    em.reset_feedback(); em.train_text()          # leave the shipped model without demo feedback

    (config.PROCESSED / "phishing_results.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    for k in ("tfidf_lr", "distilbert", "llm_zero_shot"):
        if k in res:
            print(k, {kk: vv for kk, vv in res[k].items() if isinstance(vv, dict)})
    print("payrah:", res["payrah_mailbox"]["text_only"], res["payrah_mailbox"]["text_headers_urls"])
    print(pd.DataFrame(res["urdulish_per_email"]).to_string(index=False))
    print(json.dumps(res["feedback_loop"], indent=2))
    print(json.dumps(res["explanations"], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
