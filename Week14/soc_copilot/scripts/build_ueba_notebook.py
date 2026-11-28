"""Builds notebooks/02_ueba_demo.ipynb: the Day 2 UEBA demo."""
from pathlib import Path

import nbformat as nbf

md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell
C = [
    md("""# UEBA demo: who is behaving unlike themselves?

UEBA = **User and Entity Behaviour Analytics**. A rule says "alert on X for everyone". UEBA asks
*"is X unusual **for this person**?"*. A finance employee opening `/finance/ledgers` is normal;
an operations employee opening `/hr/salaries` at 22:30 the week they resigned is not.

How it runs (`soc/detection/ueba.py`): events from OpenSearch are replayed **in time order**,
each detector compares an event with that user's own history *before* it, and the first 2 days
only build baselines. Every alert keeps the ids of the events behind it (evidence)."""),
    code('''import json, pandas as pd, matplotlib.pyplot as plt
from datetime import datetime
from opensearchpy import OpenSearch
from soc import config
from soc.detection import ueba
pd.set_option("display.max_colwidth", 120); pd.set_option("display.width", 200)
os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
events = ueba.load_events(os_)
start = datetime.fromisoformat(events[0][0].replace("Z", "+00:00"))
alerts = pd.DataFrame(ueba.UEBA(start).process(events))
alerts["time_pkt"] = pd.to_datetime(alerts["@timestamp"], format="ISO8601").dt.tz_convert("Asia/Karachi")
print(f"{len(events):,} events replayed -> {len(alerts)} UEBA alerts in 7 days")
alerts.groupby([alerts.time_pkt.dt.date, "rule"]).size().unstack(fill_value=0)'''),
    md("""## 1. The detectors and what each one learned per user
| Detector | Baseline it uses | Fires when |
|---|---|---|
| impossible_travel | user's last login country + time | the distance/time needs > 900 km/h |
| new_country | countries this user logged in from | a country never seen for them (after warm-up) |
| brute_force / brute_force_success | failures per source IP, 10-min window | ≥ 20 failures; then a success from that IP |
| login_no_mfa_abroad | – | success from outside PK without MFA |
| off_hours | this user's own active hours | activity ≥ 2 h away from any hour they used before |
| unusual_share | shares this user opened before | a share never opened by them |
| file_volume | this user's busiest hour on earlier days | ≥ max(15, 3×) that in one hour |
| large_upload | this user's largest upload so far | > 50 MB and > 20× their largest |
| data_to_personal_email | – | staff mail with attachments to Gmail/Yahoo/… |
| new_privileged_user | – | `useradd`, or a user added to `sudo` |"""),
    code('''alerts[["time_pkt", "rule", "user", "points", "reason"]].sort_values("time_pkt")'''),
    md("""## 2. Decaying risk score
Each alert adds points to the user's risk, and the points **halve every 12 hours**:

$$risk(t) = \\sum_i points_i \\cdot 0.5^{(t - t_i)/12h}$$

So one odd event fades by the next day, but several in a row stack up quickly. That is the difference between "a typo at 19:00" and "an account takeover"."""),
    code('''risk = ueba.risk_timeline(alerts, freq="15min")
risk.index = risk.index.tz_convert("Asia/Karachi")
top = risk.max().sort_values(ascending=False).head(6).index
fig, ax = plt.subplots(figsize=(14, 5))
risk[top].plot(ax=ax, lw=2)
ax.axhline(60, color="red", ls="--", lw=1); ax.text(risk.index[2], 62, "high-risk line (60)", color="red")
ax.set(title="UEBA risk per user (half-life 12 h), 18-25 Nov 2026 PKT", ylabel="risk score", xlabel="")
plt.tight_layout(); plt.savefig(config.ROOT / "docs/figures/ueba_risk_timeline.png", dpi=110); plt.show()
risk.max().sort_values(ascending=False).head(10).round(0).rename("peak risk").to_frame()'''),
    code('''# zoom into the attack day: the three stories, one per user
day = risk.loc["2026-11-24 00:00":"2026-11-25 06:00", top[:4]]
fig, ax = plt.subplots(figsize=(14, 4.5))
day.plot(ax=ax, lw=2, drawstyle="steps-post")
for _, a in alerts[alerts.time_pkt.dt.date.astype(str) == "2026-11-24"].iterrows():
    u = a.user.split(",")[0]
    if u in day.columns:
        ax.annotate(a.rule, (a.time_pkt, day[u].asof(a.time_pkt)), fontsize=7, rotation=30,
                    xytext=(3, 6), textcoords="offset points")
ax.set(title="Attack day: risk climbs alert by alert", ylabel="risk score", xlabel="")
plt.tight_layout(); plt.savefig(config.ROOT / "docs/figures/ueba_attack_day.png", dpi=110); plt.show()'''),
    md("""## 3. From alerts to an analyst queue (alert scoring)
`soc/detection/scoring.py` turns UEBA + Sigma alerts into one queue. Each alert gets a 0-100 score
(rule weight × asset criticality + user context + the user's decayed risk) and a plain-language
explanation. Only **medium and above** reach the analyst. The rest go to a daily digest."""),
    code('''summary = json.loads((config.PROCESSED / "alert_scoring_summary.json").read_text())
per_day = pd.DataFrame(summary["per_day"]).T
print({k: summary[k] for k in ("alerts_per_day_before", "alerts_per_day_after_queue",
                               "reduction_all_alerts", "reduction_low_value", "attacks_in_queue")})
per_day'''),
    code('''scored = pd.read_json(config.PROCESSED / "scored_alerts.jsonl", lines=True)
q = scored[scored.queue == "analyst"].sort_values("score", ascending=False)
q[["@timestamp", "severity", "score", "rule", "user", "explanation"]].head(20)'''),
    md("""## 4. What the demo shows
* **Every attack is visible as one user's risk climbing**: *kamal.zaahir* (insider, peak ≈ 150), *ikhlaas.lahiah* (phished account, ≈ 115), *svc_backup* / *deploy* (brute force → new admin).
* **Benign oddities stay small**: two off-hours events on 20 Nov score 10 each and fade within a day. They go to the digest, not to an analyst.
* **Context changes the answer**: the same "unusual share" alert is medium for most people but high for someone who has resigned, and an SSH brute force on a crown-jewel database scores 1.5× one on a laptop.
* **Limits (honest):** baselines need history (2-day warm-up; a new joiner has none), the thresholds were set on simulated behaviour, and a patient insider who spreads access over weeks would stay under the per-hour volume rule. Day 5 tests exactly this with a low-and-slow attack."""),
]
nb = nbf.v4.new_notebook()
nb["cells"] = C
nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nbf.write(nb, "notebooks/02_ueba_demo.ipynb")
print("written notebooks/02_ueba_demo.ipynb")
