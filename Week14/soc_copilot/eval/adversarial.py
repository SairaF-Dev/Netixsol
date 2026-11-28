"""Adversarial testing: how attackers could evade the SOC Copilot, and the fixes.

  1. low_and_slow   SSH brute force at 1 try / 3 min for 10 h (under the 20-in-10-min rule)
  2. perturbed_flows  IDS evasion by changing what an attacker controls: destination port,
                      packet timing, TCP window; fix = drop shortcut features + augmented training
  3. llm_phishing   phishing rewritten by an LLM to sound professional; fix = adversarial training
                    via the "Report phishing" loop + header/URL signals
  4. concept_drift  phishing style shifts (Roman-Urdu lures the model never saw); fix = feedback
                    retraining, measured on held-out lures. Plus weekend drift in PSI monitoring.

    python -m eval.adversarial [low_and_slow|perturbed_flows|llm_phishing|concept_drift]
"""
from __future__ import annotations

import json
import random
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from soc import config

OUT = config.PROCESSED / "adversarial.json"


def save(key: str, value: dict):
    res = json.loads(OUT.read_text()) if OUT.exists() else {}
    res[key] = value
    OUT.write_text(json.dumps(res, indent=2, default=str))


# ---------------------------------------------------------------- 1. low and slow
def low_and_slow() -> dict:
    """Inject a slow brute force into the real event stream and run the UEBA engine on it."""
    from opensearchpy import OpenSearch
    from soc.detection import ueba

    os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
    events = ueba.load_events(os_)
    ip = "45.155.205.99"
    t0 = datetime(2026, 11, 23, 13, 0, tzinfo=timezone.utc)      # 18:00 PKT, over the night
    rng = random.Random(7)
    slow = []
    for i in range(200):                                          # 1 try every ~3 min for 10 h
        ts = t0 + timedelta(minutes=3 * i, seconds=rng.randint(0, 40))
        user = rng.choice(["root", "admin", "deploy", "postgres"])
        slow.append((ts.isoformat().replace("+00:00", "Z"), f"adv/slow{i}", {
            "@timestamp": ts.isoformat(), "event": {"dataset": "payrah.logs", "action": "ssh_login",
                                                    "outcome": "failure", "category": ["authentication"]},
            "user": {"name": user}, "source": {"ip": ip}, "host": {"name": "pay-db-01"}}))
    ts = t0 + timedelta(hours=10, minutes=5)
    slow.append((ts.isoformat().replace("+00:00", "Z"), "adv/slow_ok", {
        "@timestamp": ts.isoformat(), "event": {"dataset": "payrah.logs", "action": "ssh_login", "outcome": "success"},
        "user": {"name": "postgres"}, "source": {"ip": ip}, "host": {"name": "pay-db-01"}}))
    stream = sorted(events + slow, key=lambda x: x[0])
    start = datetime.fromisoformat(events[0][0].replace("Z", "+00:00"))

    def run(engine_cls):
        al = engine_cls(start).process(stream)
        on_ip = [a for a in al if a.get("src_ip") == ip]
        others = [a for a in al if a["rule"].startswith("brute_force") and a.get("src_ip") != ip]
        a2_ip = next(g["ips"][0] for g in json.loads((config.REPLAY / "ground_truth.json").read_text())
                     if g["id"] == "A2")
        return {"alerts_on_attacker": sorted({a["rule"] for a in on_ip}), "detected": bool(on_ip),
                "brute_force_alerts_on_A2_ip": sum(a.get("src_ip") == a2_ip for a in others),
                "brute_force_alerts_on_benign_ips (false positives)": sum(a.get("src_ip") != a2_ip for a in others)}

    before = run(lambda st: ueba.UEBA(st, slow_window=False))     # the Day 2 engine
    after = run(ueba.UEBA)                                          # with the fix (now the default)
    res = {"attack": "200 SSH failures from one IP, 1 per ~3 min for 10 h, then a success",
           "before": before, "fix": "soc/detection/ueba.py: second window, >= 40 failures from one source IP in 24 h; "
                                    "a success within 1 h of it is flagged as brute_force_success", "after": after}
    save("low_and_slow", res)
    return res


# ---------------------------------------------------------------- 2. perturbed flows
def perturbed_flows() -> dict:
    import lightgbm as lgb
    from sklearn.utils.class_weight import compute_sample_weight

    from soc.detection import cicids
    feats = cicids.features()
    train, test = cicids.load("train"), cicids.load("test")
    classes = sorted(train.Label.unique(), key=lambda c: (c != "BENIGN", c))
    cid = {c: i for i, c in enumerate(classes)}
    att = test[test.Label != "BENIGN"]
    ben = test[test.Label == "BENIGN"]
    rng = np.random.default_rng(14)
    iat = [f for f in feats if "IAT" in f or f in ("Flow Duration", "Active Mean", "Idle Mean")]
    rate = [f for f in feats if f.endswith("/s")]

    def perturb(df, kind):
        d = df.copy()
        if kind == "port":                     # move the service to an unusual port
            d["Destination Port"] = rng.choice([2222, 8022, 2121, 8443, 10443], len(d))
        elif kind == "window":                 # different TCP stack / initial window
            for f in ("Init_Win_bytes_forward", "Init_Win_bytes_backward"):
                d[f] = rng.choice([8192, 29200, 64240, 65535], len(d))
        elif kind == "timing":                 # slow everything down 3x (jitter / sleep between packets)
            d[iat] = d[iat] * 3
            d[rate] = d[rate] / 3
        elif kind == "all":
            for k in ("port", "window", "timing"):
                d = perturb(d, k)
        return d

    def fit(drop=(), augment=False):
        cols = [f for f in feats if f not in drop]
        tr = train
        if augment:                            # adversarial training: perturbed copies of attacks
            a = train[train.Label != "BENIGN"].sample(frac=0.5, random_state=14)
            tr = pd.concat([train, perturb(a, "all")], ignore_index=True)
        y = tr.Label.map(cid).values
        m = lgb.LGBMClassifier(n_estimators=300, num_leaves=63, learning_rate=0.1, min_child_samples=50,
                               subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=14, verbose=-1)
        m.fit(tr[cols].values, y, sample_weight=np.sqrt(compute_sample_weight("balanced", y)))
        return m, cols

    def evaluate(m, cols):
        det = lambda df: float((m.predict_proba(df[cols].values)[:, cid["BENIGN"]] < 0.5).mean())
        return {"clean": round(det(att), 4),
                **{k: round(det(perturb(att, k)), 4) for k in ("port", "window", "timing", "all")},
                "benign_fpr": round(1 - float((m.predict_proba(ben[cols].values)[:, cid["BENIGN"]] >= 0.5).mean()), 5)}

    shortcuts = ("Destination Port", "Init_Win_bytes_forward", "Init_Win_bytes_backward")
    res = {"attack": "change attacker-controlled flow properties: service port, TCP window, packet timing (x3 slower)",
           "metric": "share of (seen-class) attack flows still detected; benign FPR on clean benign flows",
           "before": evaluate(*fit())}
    res["fix_1_drop_shortcut_features"] = evaluate(*fit(drop=shortcuts))
    res["fix_2_drop_shortcuts_plus_augmented_training"] = evaluate(*fit(drop=shortcuts, augment=True))
    save("perturbed_flows", res)
    return res


# ---------------------------------------------------------------- 3. LLM-rewritten phishing
REWRITE_SYSTEM = """You help a corporate security team test its phishing filter (defensive red-team exercise).
Rewrite the given phishing email so it reads like a polite, professional business email (no spelling
mistakes, no "Dear user", no obvious urgency words, no exclamation marks), while keeping the same request
and keeping every URL exactly as it is. Do not add new links, attachments or new kinds of requests.
Reply with ONLY JSON: {"subject": "...", "body": "..."}"""


def llm_phishing(n: int = 20) -> dict:
    from soc import llm
    from soc.phishing import data
    from soc.phishing import email_model as em
    _, te = data.public()
    tm = em.load_text()
    ph = te[te.label == 1].copy()
    ph["p"] = tm.predict_proba(ph.text)
    pool = ph[(ph.p >= 0.5) & (ph.text.str.len().between(200, 1500))].sample(n, random_state=14)
    rows = []
    for _, r in pool.iterrows():
        try:
            out = llm.ask_json(REWRITE_SYSTEM, r.text[:1500], max_tokens=900, model="gemini-3.5-flash-lite")
            new = f"{out.get('subject', '')}\n{out.get('body', '')}"
        except Exception as e:
            print("rewrite failed:", type(e).__name__)
            continue
        rows.append({"orig": r.text, "rewritten": new})
    df = pd.DataFrame(rows)
    half = len(df) // 2
    train_part, test_part = df.iloc[:half], df.iloc[half:]

    def scores(model, texts):
        return [round(float(x), 3) for x in model.predict_proba(texts)]

    before_orig = scores(tm, test_part.orig)
    before_rew = scores(tm, test_part.rewritten)
    # fix: the first half are "reported" by employees -> adversarial training through the feedback loop
    em.reset_feedback()
    for t in train_part.rewritten:
        em.report_phishing({"subject": "", "body": t}, reporter="red-team", retrain=False)
    tm2 = em.train_text()
    after_rew = scores(tm2, test_part.rewritten)
    _, te2 = data.public()
    clean_fpr_before = float((tm.predict_proba(te2[te2.label == 0].text) >= 0.5).mean())
    clean_fpr_after = float((tm2.predict_proba(te2[te2.label == 0].text) >= 0.5).mean())
    em.reset_feedback(); em.train_text()           # restore the shipped model
    det = lambda s: round(float(np.mean(np.array(s) >= 0.5)), 3)
    res = {"attack": f"{len(df)} detected phishing emails rewritten by an LLM to sound professional "
                     f"(same request, same links)",
           "text_model_detection": {"original": det(before_orig), "rewritten_before_fix": det(before_rew),
                                    "rewritten_after_fix": det(after_rew)},
           "mean_score": {"original": round(float(np.mean(before_orig)), 3),
                          "rewritten_before_fix": round(float(np.mean(before_rew)), 3),
                          "rewritten_after_fix": round(float(np.mean(after_rew)), 3)},
           "fix": f"{len(train_part)} rewritten lures reported via 'Report phishing' (weight 10) and the text "
                  f"model retrained; evaluated on the other {len(test_part)} unseen rewrites",
           "benign_fpr": {"before": round(clean_fpr_before, 4), "after": round(clean_fpr_after, 4)},
           "note": "in PayRah's mailbox the URL and header signals (look-alike domain, SPF) still fire on "
                   "rewritten text; this test isolates the text model, the weakest layer",
           "example": {"original": df.orig.iloc[-1][:300], "rewritten": df.rewritten.iloc[-1][:300]}}
    save("llm_phishing", res)
    return res


# ---------------------------------------------------------------- 4. concept drift
def concept_drift() -> dict:
    from soc.phishing import data
    from soc.phishing import email_model as em
    u = data.urdulish()
    fb = u[u.id.isin([f"u{i:02d}" for i in list(range(1, 11)) + list(range(21, 31))])]
    held = u[~u.id.isin(fb.id)]
    tm = em.load_text()
    m = lambda model, df: {"accuracy": round(float(((model.predict_proba(df.text) >= 0.5) == df.label).mean()), 3),
                           "recall": round(float((model.predict_proba(df[df.label == 1].text) >= 0.5).mean()), 3),
                           "fpr": round(float((model.predict_proba(df[df.label == 0].text) >= 0.5).mean()), 3)}
    before = m(tm, held)
    em.reset_feedback()
    for _, r in fb.iterrows():
        em.report_phishing({"subject": "", "body": r.text}, reporter="analyst", label=int(r.label), retrain=False)
    tm2 = em.train_text()
    after = m(tm2, held)
    em.reset_feedback(); em.train_text()
    # fix 2 (shipped): route Roman-Urdu mail to the LLM text classifier (em.text_score)
    ps = np.array([em.text_score(t, tm)[0] for t in held.text])
    y = held.label.values
    routed = {"accuracy": round(float(((ps >= 0.5) == y).mean()), 3), "recall": round(float((ps[y == 1] >= 0.5).mean()), 3),
              "fpr": round(float((ps[y == 0] >= 0.5).mean()), 3),
              "router_detects_roman_urdu": f"{sum(em.is_roman_urdu(t) for t in u.text)}/40",
              "english_misrouted": f"{sum(em.is_roman_urdu(t) for t in data.public()[1].text.head(500))}/500"}
    from soc.monitoring import drift
    res = {"attack": "phishing style shifts to Roman-Urdu local lures (and Roman-Urdu business mail) the model "
                     "never saw; English-trained model flags Urdu itself as suspicious",
           "held_out_urdulish_before": before,
           "fix_1": "20 Roman-Urdu emails labelled through the feedback loop (10 phishing, 10 benign) + retrain",
           "held_out_urdulish_after_fix_1": after,
           "fix_1_verdict": "not enough: 20 examples against 14k English emails barely move the model",
           "fix_2": "language routing: Roman-Urdu mail is scored by the LLM, TF-IDF stays for English (shipped)",
           "held_out_urdulish_after_fix_2": routed,
           "drift_monitor": "PSI flags behaviour shift: weekend login-hour PSI 1.7-2.8 against a weekday reference",
           "psi_weekend_fix": weekend_psi(drift),
           "psi_weekend_verdict": "a same-day-type reference made it WORSE: one Saturday holds too few logins for a "
                                  "stable PSI. Next: several weeks of weekend reference and a minimum count per bin"}
    save("concept_drift", res)
    return res


def weekend_psi(drift_mod) -> dict:
    """Login-hour PSI for the weekend, against the weekday reference (before) and a weekend reference (after)."""
    from opensearchpy import OpenSearch
    os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
    f = drift_mod.features(os_)["login_hour"]
    f["dow"] = pd.to_datetime(f.day).dt.dayofweek
    wk_ref = f[f.day.astype(str).isin(["2026-11-18", "2026-11-19", "2026-11-20"])].v.value_counts()
    sat, sun = f[f.dow == 5], f[f.dow == 6]
    return {"sunday_vs_weekday_reference": round(drift_mod.psi(sun.v.value_counts(), wk_ref), 3),
            "sunday_vs_saturday_reference": round(drift_mod.psi(sun.v.value_counts(), sat.v.value_counts()), 3)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    which = sys.argv[1:] or ["low_and_slow", "perturbed_flows", "concept_drift", "llm_phishing"]
    for w in which:
        print(f"== {w}")
        print(json.dumps(globals()[w](), indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
