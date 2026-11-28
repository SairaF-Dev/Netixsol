"""Malicious URL classifier, using only the URL string (what we have in real time).

Data: pirocheto/phishing-url (Hugging Face, CC-BY-4.0), 11,430 URLs, balanced, with its
own train/test split. The dataset also ships page-content and third-party features
(page rank, Google index, traffic). We deliberately ignore them: they need a lookup the
mail gateway cannot wait for, and some are known leakage.

Two models:
  * char n-gram (2-5) TF-IDF + logistic regression: learns "-verify", ".top", "login.php" ...
  * lexical features + LightGBM: length, dots, digits, IP host, @, https, suspicious words,
    TLD, brand-in-subdomain, entropy. Explainable: every feature means something to a human.

    python -m soc.phishing.url_model
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from urllib.parse import urlparse

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import tldextract
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import make_pipeline

from soc import config

_EXTRACT = tldextract.TLDExtract(suffix_list_urls=())        # offline: bundled suffix list
SUSPICIOUS_WORDS = ["login", "verify", "secure", "account", "update", "bank", "confirm", "signin", "password",
                    "webscr", "ebayisapi", "wallet", "bonus", "free", "claim", "refund", "billing", "support"]
RISKY_TLDS = {"top", "xyz", "click", "help", "info", "online", "site", "tk", "ml", "ga", "cf", "gq", "buzz", "live"}
BRANDS = ["paypal", "apple", "microsoft", "office365", "outlook", "google", "amazon", "netflix", "facebook",
          "jazzcash", "easypaisa", "hbl", "payrah", "fbr", "tcs", "meezan"]
SHORTENERS = {"bit.ly", "tinyurl.com", "goo.gl", "t.co", "ow.ly", "is.gd", "cutt.ly"}
# Reputation layer: PayRah's own domain + vendors it already trusts. Real gateways do the same
# (own domains + a top-sites list). Without it, short vendor links like aws.amazon.com/n/1234
# scored 0.68-0.79 because the public training data's benign URLs are long article paths.
KNOWN_GOOD = {"payrah.pk", "github.com", "atlassian.net", "linkedin.com", "amazon.com", "daraz.pk",
              "microsoft.com", "google.com", "office.com", "slack.com"}


def entropy(s: str) -> float:
    c = Counter(s)
    return -sum(n / len(s) * math.log2(n / len(s)) for n in c.values()) if s else 0.0


def lexical(url: str) -> dict:
    p = urlparse(url if "://" in url else "http://" + url)
    host = p.hostname or ""
    ext = _EXTRACT(host)
    low = url.lower()
    sub = ext.subdomain.lower()
    return {
        "len_url": len(url), "len_host": len(host), "len_path": len(p.path), "n_dots_host": host.count("."),
        "n_hyphens": url.count("-"), "n_digits": sum(ch.isdigit() for ch in url), "n_params": url.count("&") + ("?" in url),
        "n_slash": url.count("/"), "has_at": int("@" in url), "is_https": int(p.scheme == "https"),
        "ip_host": int(bool(re.fullmatch(r"[\d.]+", host))), "n_subdomains": len([x for x in sub.split(".") if x]),
        "susp_words": sum(w in low for w in SUSPICIOUS_WORDS), "risky_tld": int(ext.suffix in RISKY_TLDS),
        # a brand in the HOST that is not the registered domain (paypal.evil.top); a brand only in
        # the path (github.com/payrah/api) is normal
        "brand_not_domain": int(any(b in host.lower() for b in BRANDS) and not any(b == ext.domain.lower() for b in BRANDS)),
        "shortener": int(host in SHORTENERS), "host_entropy": entropy(host), "has_port": int(p.port is not None),
        "double_slash_path": int("//" in p.path), "punycode": int("xn--" in host),
    }


def explain_url(url: str) -> list[str]:
    """Plain-language red flags for one URL (used by the employee explanation)."""
    f = lexical(url)
    ext = _EXTRACT(urlparse(url if "://" in url else "http://" + url).hostname or "")
    flags = []
    if f["brand_not_domain"]:
        host = (urlparse(url if "://" in url else "http://" + url).hostname or "").lower()
        brand = next(b for b in BRANDS if b in host)
        flags.append(f"mentions '{brand}' but the real website is '{ext.top_domain_under_public_suffix}'")
    if f["risky_tld"]:
        flags.append(f"uses the '.{ext.suffix}' ending, popular with throw-away scam sites")
    if f["ip_host"]:
        flags.append("points to a bare IP address instead of a company website")
    if f["shortener"]:
        flags.append("is a shortened link that hides where it really goes")
    if f["susp_words"] >= 2:
        flags.append("contains words like 'login' / 'verify' that scammers use to steal passwords")
    if not f["is_https"]:
        flags.append("is not encrypted (http, not https)")
    if f["has_at"]:
        flags.append("contains '@', which can hide the real destination")
    return flags


def load():
    tr = pd.read_parquet(config.RAW / "phishing" / "url_train.parquet")[["url", "status"]]
    te = pd.read_parquet(config.RAW / "phishing" / "url_test.parquet")[["url", "status"]]
    for d in (tr, te):
        d["label"] = (d.status == "phishing").astype(int)
    return tr, te


def metrics(y, p, thr=0.5) -> dict:
    yhat = p >= thr
    return {"precision": round(precision_score(y, yhat), 4), "recall": round(recall_score(y, yhat), 4),
            "f1": round(f1_score(y, yhat), 4), "roc_auc": round(roc_auc_score(y, p), 4),
            "pr_auc": round(average_precision_score(y, p), 4)}


def main():
    tr, te = load()
    char = make_pipeline(TfidfVectorizer(analyzer="char", ngram_range=(2, 5), min_df=2, sublinear_tf=True,
                                         max_features=200_000),
                         LogisticRegression(C=4, max_iter=2000))
    char.fit(tr.url, tr.label)
    p_char = char.predict_proba(te.url)[:, 1]

    Xtr = pd.DataFrame([lexical(u) for u in tr.url]); Xte = pd.DataFrame([lexical(u) for u in te.url])
    gbm = lgb.LGBMClassifier(n_estimators=400, learning_rate=0.05, num_leaves=31, random_state=14, verbose=-1)
    gbm.fit(Xtr, tr.label)
    p_lex = gbm.predict_proba(Xte)[:, 1]
    p_ens = (p_char + p_lex) / 2

    res = {"char_tfidf_lr": metrics(te.label, p_char), "lexical_lightgbm": metrics(te.label, p_lex),
           "ensemble_mean": metrics(te.label, p_ens),
           "lexical_importance": pd.Series(gbm.feature_importances_, Xtr.columns).sort_values(ascending=False)
           .head(10).to_dict(), "n_train": len(tr), "n_test": len(te)}
    # our own simulated PayRah URLs (attack + commodity spam + benign vendor/wiki links)
    from soc.phishing import data
    pr = data.payrah().explode("urls").dropna(subset=["urls"])
    bundle = {"char": char, "lexical": gbm, "columns": list(Xtr.columns)}
    joblib.dump(bundle, config.MODELS / "url_model.joblib")
    res["payrah_sim_urls_model_only"] = metrics(pr.label.values, char.predict_proba(pr.urls)[:, 1])
    res["payrah_sim_urls_with_reputation"] = metrics(pr.label.values, score_urls(pr.urls.tolist(), bundle))
    (config.PROCESSED / "url_model_results.json").write_text(json.dumps(res, indent=2))
    print(json.dumps({k: v for k, v in res.items() if k != "lexical_importance"}, indent=2))
    print("A1 phishing URL:", explain_url("http://payrah-sso.account-verify.top/login?u=ikhlaas.lahiah"))


def registered_domain(url: str) -> str:
    return _EXTRACT(urlparse(url if "://" in url else "http://" + url).hostname or "").top_domain_under_public_suffix.lower()


_BUNDLE = None


def _bundle():
    global _BUNDLE
    if _BUNDLE is None:                      # load once per process, not once per URL
        _BUNDLE = joblib.load(config.MODELS / "url_model.joblib")
    return _BUNDLE


def score_urls(urls: list[str], bundle=None) -> np.ndarray:
    """P(phishing) per URL: char n-gram model (best on the test set), capped for known-good domains."""
    bundle = bundle or _bundle()
    if not len(urls):
        return np.zeros(0)
    p = bundle["char"].predict_proba(list(urls))[:, 1]
    good = np.array([registered_domain(u) in KNOWN_GOOD for u in urls])
    return np.where(good, np.minimum(p, 0.05), p)


if __name__ == "__main__":
    main()
