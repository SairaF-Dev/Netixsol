"""Drift monitoring with the Population Stability Index (PSI).

For each day, compare the distribution of key features with a reference window (the first
REF_DAYS days) and write one PSI per (day, feature) to the `payrah-drift` index (Grafana panel).

    PSI = sum_i (p_i - q_i) * ln(p_i / q_i)      p = current day, q = reference
    < 0.1 stable, 0.1-0.2 watch, > 0.2 drift (re-check baselines / thresholds / models)

Features (all from the ECS data in OpenSearch):
  login_hour        hour (PKT) of successful SSO logins           -> UEBA off-hours baselines
  login_country     country of SSO logins                         -> new-country / travel rules
  outbound_bytes    log10 bytes of outbound flows                 -> large-upload rule
  log_template      Drain3 template id of log lines               -> log anomaly model
  email_spf         SPF result of inbound mail                    -> phishing scorer
  ids_input         IDS feature drift on CIC-IDS2017 (Monday vs each later day, top SHAP feature)

    python -m soc.monitoring.drift
"""
from __future__ import annotations

import json
from datetime import timedelta, timezone

import numpy as np
import pandas as pd
from opensearchpy import OpenSearch, helpers

from soc import config

REF_DAYS = 3
PKT = timezone(timedelta(hours=5))
INDEX = "payrah-drift"


def psi(cur: pd.Series, ref: pd.Series, eps: float = 1e-4) -> float:
    cats = sorted(set(cur.index) | set(ref.index), key=str)
    p = cur.reindex(cats, fill_value=0).astype(float); q = ref.reindex(cats, fill_value=0).astype(float)
    p = (p / max(p.sum(), 1)).clip(lower=eps); q = (q / max(q.sum(), 1)).clip(lower=eps)
    return float(((p - q) * np.log(p / q)).sum())


def status(v: float) -> str:
    return "drift" if v > 0.2 else "watch" if v > 0.1 else "stable"


def load(os_, index, fields, query=None) -> pd.DataFrame:
    rows = [h["_source"] for h in helpers.scan(os_, index=index, query={"query": query or {"match_all": {}}},
                                               _source=["@timestamp", *fields])]
    df = pd.json_normalize(rows)
    df["day"] = pd.to_datetime(df["@timestamp"], format="ISO8601", utc=True).dt.tz_convert("Asia/Karachi").dt.date
    df["hour"] = pd.to_datetime(df["@timestamp"], format="ISO8601", utc=True).dt.tz_convert("Asia/Karachi").dt.hour
    return df


def features(os_) -> dict[str, pd.DataFrame]:
    logins = load(os_, "payrah-logins", ["event.outcome", "source.geo.country_iso_code"])
    flows = load(os_, "payrah-flows", ["source.bytes", "destination.ip"],
                 {"bool": {"must_not": {"term": {"destination.ip": "10.0.0.0/8"}}}})
    logs = load(os_, "payrah-logs", ["log.template_id"])
    mails = load(os_, "payrah-emails", ["payrah.spf"])
    ok = logins[logins["event.outcome"] == "success"]
    return {
        "login_hour": ok.assign(v=ok.hour)[["day", "v"]],
        "login_country": logins.assign(v=logins["source.geo.country_iso_code"].fillna("?"))[["day", "v"]],
        "outbound_bytes": flows.assign(v=np.floor(np.log10(flows["source.bytes"].clip(lower=1))))[["day", "v"]],
        "log_template": logs.assign(v=logs["log.template_id"])[["day", "v"]],
        "email_spf": mails.assign(v=mails["payrah.spf"])[["day", "v"]],
    }


def ids_input_drift() -> list[dict]:
    """IDS input drift on CIC-IDS2017: the top SHAP feature, Monday (training-like) vs each other day."""
    try:
        from soc.detection import cicids
        ids = json.loads((config.PROCESSED / "ids_results.json").read_text())
        feat = next(iter(ids["shap"]["top15_global"]))
        df = pd.concat([cicids.load("monday_normal"), cicids.load("test"), cicids.load("unseen")])
    except Exception:
        return []
    bins = np.unique(np.quantile(df[df.day == "Monday"][feat], np.linspace(0, 1, 11)))
    cut = lambda s: pd.cut(s, bins=np.r_[-np.inf, bins[1:-1], np.inf]).value_counts()
    ref = cut(df[df.day == "Monday"][feat])
    return [{"cic_day": d, "feature": feat, "psi": round(psi(cut(g[feat]), ref), 4)}
            for d, g in df[df.day != "Monday"].groupby("day")]


def main():
    os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
    feats = features(os_)
    days = sorted(set().union(*(set(f.day) for f in feats.values())))
    ref_days, rows = days[:REF_DAYS], []
    for name, f in feats.items():
        ref = f[f.day.isin(ref_days)].v.value_counts()
        for d in days[REF_DAYS:]:
            v = psi(f[f.day == d].v.value_counts(), ref)
            rows.append({"@timestamp": pd.Timestamp(d).tz_localize(PKT).replace(hour=12).isoformat(),
                         "day": str(d), "feature": name, "psi": round(v, 4), "status": status(v),
                         "reference": f"{ref_days[0]}..{ref_days[-1]}"})
    os_.indices.delete(index=INDEX, ignore_unavailable=True)
    helpers.bulk(os_, ({"_index": INDEX, "_source": r} for r in rows), refresh=True)
    table = pd.DataFrame(rows).pivot(index="feature", columns="day", values="psi")
    ids = ids_input_drift()
    out = {"psi": table.round(3).to_dict(), "ids_input_drift_cic": ids,
           "drifted": [r for r in rows if r["status"] == "drift"]}
    (config.PROCESSED / "drift.json").write_text(json.dumps(out, indent=2, default=str))
    print(table.round(3).to_string())
    print("IDS input drift (CIC, top SHAP feature vs Monday):", ids)


if __name__ == "__main__":
    main()
