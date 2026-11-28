"""Alert scoring: severity + plain-language reason, and the "70% fewer low-value alerts" test.

BEFORE = what a rule-only SIEM shows the analyst: every Sigma match is one alert
         (soc.detection.sigma_rules). That is PayRah's situation today, scaled down.
AFTER  = the scored queue:
  1. Per-event noise is replaced by behavioural alerts: 300 "SSH failed password" alerts
     become 1 brute-force alert, and 60 "sensitive share" reads become the UEBA
     unusual-share / volume alerts of the one person for whom they are unusual.
  2. High-fidelity Sigma rules stay, merged with the UEBA alert on the same event.
  3. SPF-failing mail is split: impersonating PayRah -> scored; generic spam -> digest.
  4. Every alert gets a 0-100 score:
         base (rule weight)
       x asset factor   (crown-jewel host x1.5, critical x1.25)
       + user context   (resigning +15, admin +5, foreign source +5)
       + 0.5 x the user's decayed UEBA risk just before the alert
     and a severity: critical >= 70, high >= 45, medium >= 25, else low.
  5. The analyst queue holds medium and above. Low goes to a daily digest (still stored
     and searchable, but not paged).

"Low-value" = not linked to any of the 3 attacks (ground_truth.json: time window +
users/IPs/hosts). Target: >= 70% fewer low-value alerts per day, with every attack
still in the queue.

    python -m soc.detection.scoring
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import matplotlib
import pandas as pd
from opensearchpy import OpenSearch, helpers

from soc import config
from soc.detection import sigma_rules, ueba

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

LEVEL_BASE = {"informational": 2, "low": 5, "medium": 15, "high": 35, "critical": 50}
SEV = [(70, "critical"), (45, "high"), (25, "medium"), (0, "low")]
# Sigma rules that the UEBA replaces with an aggregated / per-user alert
SUPERSEDED = {"SSH failed password", "Access to a sensitive file share"}


def load_world():
    w = json.loads((config.REPLAY / "world.json").read_text())
    users = {e["username"]: e for e in w["employees"]}
    hosts = {a["hostname"]: a for a in w["assets"]}
    return users, hosts


def severity(score: float) -> str:
    return next(name for lim, name in SEV if score >= lim)


def is_impersonation(os_: OpenSearch, ref: str) -> tuple[bool, str]:
    idx, _id = ref.split("/")
    s = os_.get(index=idx, id=_id)["_source"]
    dom = s["payrah"]["sender_domain"]
    return ("payrah" in dom and dom != "payrah.pk"), dom


def score_all(os_: OpenSearch) -> pd.DataFrame:
    users, hosts = load_world()
    events = ueba.load_events(os_)
    start = datetime.fromisoformat(events[0][0].replace("Z", "+00:00"))
    ua = pd.DataFrame(ueba.UEBA(start).process(events))
    sg = pd.DataFrame(sigma_rules.run(os_))

    # Sigma alerts whose event is already covered by a UEBA alert -> merged (keep UEBA's richer reason)
    ueba_refs = {r: i for i, ev in enumerate(ua.evidence) for r in ev}
    keep = []
    for _, a in sg.iterrows():
        ref = a.evidence[0]
        if a.rule in SUPERSEDED:
            continue
        if ref in ueba_refs:
            j = ueba_refs[ref]
            ua.at[j, "sigma_match"] = a.rule
            continue
        keep.append(a)
    sg = pd.DataFrame(keep)

    rows = []
    for _, a in ua.iterrows():
        rows.append({**a.to_dict(), "base": float(a.points)})
    for _, a in sg.iterrows():
        d = a.to_dict()
        base = LEVEL_BASE[a.level]
        if a.rule == "Email failing SPF":
            imp, dom = is_impersonation(os_, a.evidence[0])
            if imp:
                base = 35
                d["reason"] = f"Email from look-alike domain '{dom}' impersonating PayRah, SPF failed"
            else:
                base = 5
                d["reason"] = f"Generic spam/phishing from '{dom}' (SPF failed, not targeted)"
        rows.append({**d, "base": float(base)})
    al = pd.DataFrame(rows)
    al["ts"] = pd.to_datetime(al["@timestamp"], format="ISO8601", utc=True)
    al = al.sort_values("ts").reset_index(drop=True)

    # running decayed risk per user, using only alerts BEFORE the current one
    risk_before = []
    hist: dict[str, list[tuple[pd.Timestamp, float]]] = {}
    for _, a in al.iterrows():
        names = [u for u in str(a.user).split(",") if u and u != "None"]
        r = 0.0
        for u in names:
            for t, p in hist.get(u, []):
                r = max(r, 0) + p * 0.5 ** ((a.ts - t).total_seconds() / 3600 / ueba.HALF_LIFE_H)
        risk_before.append(r)
        for u in names:
            pts = a.get("points")
            hist.setdefault(u, []).append((a.ts, float(a.base if pd.isna(pts) else pts)))  # Sigma rows have no points
    al["user_risk_before"] = risk_before

    scores, reasons = [], []
    for _, a in al.iterrows():
        ctx = []
        host = a.get("host") if isinstance(a.get("host"), str) else None
        crit = hosts.get(host, {}).get("criticality", 1) if host else 1
        factor = {4: 1.5, 3: 1.25}.get(crit, 1.0)
        if factor > 1:
            ctx.append(f"{host} is a {'crown-jewel' if crit == 4 else 'critical'} "
                       f"{hosts[host]['role']} (x{factor})")
        s = a.base * factor
        u = users.get(str(a.user))
        if u and u.get("leaving"):
            s += 15; ctx.append(f"{a.user} has resigned (+15)")
        if u and u.get("is_admin"):
            s += 5; ctx.append(f"{a.user} is an admin (+5)")
        if isinstance(a.get("country"), str) and a.country not in ("PK", None):
            s += 5; ctx.append(f"source is in {a.country} (+5)")
        if a.user_risk_before >= 1 and a.base >= 10:     # risk lifts real signals, never generic noise
            s += 0.5 * a.user_risk_before
            ctx.append(f"user risk was already {a.user_risk_before:.0f} (+{0.5 * a.user_risk_before:.0f})")
        s = min(round(s), 100)
        scores.append(s)
        reasons.append(a.reason + (". Context: " + "; ".join(ctx) if ctx else ""))
    al["score"] = scores
    al["severity"] = [severity(s) for s in scores]
    al["explanation"] = reasons
    al["queue"] = ["analyst" if s >= 25 else "digest" for s in scores]
    return al.drop(columns=["ts"])


def attack_of(row, gt) -> str | None:
    t = pd.Timestamp(row["@timestamp"])
    ents = {str(row.get(k)) for k in ("user", "src_ip", "host") if row.get(k) is not None}
    ents |= set(str(row.get("user", "")).split(","))
    for g in gt:
        # 8 h after the end: the real owner logging back in (A1's impossible travel) is still part of the story
        lo, hi = pd.Timestamp(g["start"]) - timedelta(minutes=30), pd.Timestamp(g["end"]) + timedelta(hours=8)
        if lo <= t <= hi and ents & set(g["users"] + g["ips"] + g["hosts"]):
            return g["id"]
    return None


def main():
    os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
    gt = json.loads((config.REPLAY / "ground_truth.json").read_text())
    before = pd.DataFrame(sigma_rules.run(os_))
    after = score_all(os_)
    for df in (before, after):
        df["attack"] = [attack_of(r, gt) for _, r in df.iterrows()]
        df["day"] = pd.to_datetime(df["@timestamp"], format="ISO8601", utc=True).dt.tz_convert("Asia/Karachi").dt.date
    queue = after[after.queue == "analyst"]

    days = sorted(before.day.unique())
    per_day = pd.DataFrame({
        "before_all": before.groupby("day").size(),
        "before_low_value": before[before.attack.isna()].groupby("day").size(),
        "after_queue": queue.groupby("day").size(),
        "after_low_value": queue[queue.attack.isna()].groupby("day").size(),
        "after_digest": after[after.queue == "digest"].groupby("day").size(),
    }).reindex(days).fillna(0).astype(int)
    tot = per_day.sum()
    red_all = 1 - tot.after_queue / tot.before_all
    red_low = 1 - tot.after_low_value / tot.before_low_value
    coverage = {g["id"]: sorted(queue[queue.attack == g["id"]].rule.unique().tolist()) for g in gt}
    summary = {
        "days": len(days),
        "alerts_per_day_before": round(tot.before_all / len(days), 1),
        "alerts_per_day_after_queue": round(tot.after_queue / len(days), 1),
        "reduction_all_alerts": round(red_all, 4),
        "low_value_per_day_before": round(tot.before_low_value / len(days), 1),
        "low_value_per_day_after": round(tot.after_low_value / len(days), 1),
        "reduction_low_value": round(red_low, 4),
        "target_met_70pct": bool(red_low >= 0.70),
        "attacks_in_queue": {k: bool(v) for k, v in coverage.items()},
        "queue_rules_per_attack": coverage,
        "per_day": {str(k): v for k, v in per_day.to_dict("index").items()},
    }
    (config.PROCESSED / "alert_scoring_summary.json").write_text(json.dumps(summary, indent=2))
    after.to_json(config.PROCESSED / "scored_alerts.jsonl", orient="records", lines=True, date_format="iso")

    # store the scored alerts for correlation (Day 3) and the Copilot (Day 4)
    os_.indices.delete(index="payrah-alerts", ignore_unavailable=True)
    # "attack" is ground truth for evaluation only: it must never reach the index the Copilot reads
    docs = after.drop(columns=["day", "attack"])
    # deterministic ids (content hash): re-running the scoring gives the same alert ids, so incident
    # ids, Copilot investigations, reports and playbook actions stay linked across rebuilds
    import hashlib

    def alert_id(r: dict) -> str:
        key = f"{r.get('rule')}|{r.get('@timestamp')}|{r.get('user')}|{(r.get('evidence') or [''])[0]}"
        return "AL-" + hashlib.sha1(key.encode()).hexdigest()[:16]

    helpers.bulk(os_, ({"_index": "payrah-alerts", "_id": alert_id(r),
                        "_source": {k: v for k, v in r.items() if not (isinstance(v, float) and pd.isna(v))}}
                       for r in json.loads(docs.to_json(orient="records", date_format="iso"))), refresh=True)

    fig, ax = plt.subplots(figsize=(10, 4))
    per_day[["before_low_value", "after_low_value"]].plot.bar(ax=ax, color=["tab:gray", "tab:green"])
    ax.set(title=f"Low-value alerts per day shown to analysts: {red_low:.0%} fewer", ylabel="alerts", xlabel="")
    ax.legend(["before (rule per event)", "after (scored queue)"])
    plt.xticks(rotation=0); plt.tight_layout()
    plt.savefig(config.ROOT / "docs" / "figures" / "alert_reduction.png", dpi=110); plt.close()

    print(per_day.to_string())
    print(json.dumps({k: v for k, v in summary.items() if k != "per_day"}, indent=2))
    pd.set_option("display.max_colwidth", 140); pd.set_option("display.width", 250)
    print(queue[["@timestamp", "severity", "score", "rule", "attack", "explanation"]].to_string(index=False))


if __name__ == "__main__":
    main()
