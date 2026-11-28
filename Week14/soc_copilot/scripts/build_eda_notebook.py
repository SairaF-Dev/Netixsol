"""Builds notebooks/01_security_eda.ipynb (code cells; insight cells are written after a run)."""
from pathlib import Path

import nbformat as nbf

md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell
C = []
C.append(md("""# PayRah Security EDA (Day 1)

Data comes **from OpenSearch**, i.e. after the streaming pipeline (Kafka → parse → ECS → enrich), so this notebook also proves the pipeline output is usable.
* PayRah telemetry: 7 simulated days (18-24 Nov 2026), 50 employees, 3 attacks on the last day.
* Attack imbalance: the public **CIC-IDS2017** dataset (2.8M labelled flows).

Times are shown in **PKT (UTC+5)**, PayRah's local time."""))
C.append(code('''import json, glob, warnings
import pandas as pd, numpy as np, matplotlib.pyplot as plt, seaborn as sns
from opensearchpy import OpenSearch, helpers
from soc import config
warnings.filterwarnings("ignore")
sns.set_theme(style="whitegrid")
FIG = config.ROOT / "docs" / "figures"
FIG.mkdir(parents=True, exist_ok=True)
os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)

def load(index, query=None):
    hits = helpers.scan(os_, index=index, query={"query": query or {"match_all": {}}})
    df = pd.json_normalize([h["_source"] for h in hits])
    df["ts"] = pd.to_datetime(df["@timestamp"], utc=True, format="ISO8601").dt.tz_convert("Asia/Karachi")
    df["hour"], df["date"] = df.ts.dt.hour, df.ts.dt.date
    return df

logins = load("payrah-logins")
auth_logs = load("payrah-logs", {"term": {"event.category": "authentication"}})
flows = load("payrah-flows")
print(f"logins {len(logins):,} | ssh auth logs {len(auth_logs):,} | flows {len(flows):,}")'''))

C.append(md("## 1. Traffic patterns"))
C.append(code('''internal = lambda s: s.str.startswith("10.")
flows["direction"] = np.select(
    [~internal(flows["source.ip"]), internal(flows["destination.ip"])], ["inbound", "internal"], "outbound")
fig, ax = plt.subplots(1, 3, figsize=(17, 4))
flows.groupby(["hour", "direction"]).size().unstack(fill_value=0).plot(ax=ax[0])
ax[0].set(title="Flows per hour (PKT), 7 days", xlabel="hour", ylabel="flows")
top_ports = flows.groupby("destination.port")["network.bytes"].sum().sort_values(ascending=False).head(6) / 1e9
top_ports.plot.bar(ax=ax[1], color="tab:blue"); ax[1].set(title="GB by destination port", ylabel="GB")
out = flows[flows.direction == "outbound"]
mb = out["source.bytes"] / 1e6
ax[2].hist(np.log10(out["source.bytes"].clip(lower=1)), bins=60, color="tab:gray")
ax[2].set(title="Outbound upload size per flow (log10 bytes)", xlabel="log10(bytes sent)")
plt.tight_layout(); plt.savefig(FIG / "eda_traffic.png", dpi=110); plt.show()
print(flows.direction.value_counts().to_dict())
print("outbound flows > 100 MB upload:", int((mb > 100).sum()), "| p99 upload MB:", round(mb.quantile(.99), 2))
big = out[mb > 100]
pd.DataFrame({"time": big.ts, "src": big["source.ip"], "user": big.get("user.name"),
              "dst": big["destination.ip"], "country": big.get("destination.geo.country_iso_code"),
              "MB": (big["source.bytes"] / 1e6).round()})'''))
C.append(md("""**Insight 1: large uploads are rare, so they are a strong exfiltration signal.** Of 17,419 outbound flows the 99th percentile upload is only **0.05 MB**. Only **7 flows upload more than 100 MB**, and all 7 are attacks: 6 × ~135 MB from the VPN address 10.30.9.66 (user *ikhlaas.lahiah*) to one Nigerian IP between 10:57 and 11:09 (A1), and one 950 MB upload from *kamal.zaahir*'s laptop at 23:09 (A3). Traffic follows office hours (peaks 9:00-18:00 PKT). Because of enrichment, the VPN address is already resolved back to a user, so the alert can name a person and not just an IP.

*Caveat:* this simulated week has no legitimate bulk uploads (backups, cloud sync). Real data needs a per-user/per-host baseline, not a fixed 100 MB threshold, which is what the Day 2 UEBA does."""))

C.append(md("## 2. Attack imbalance"))
C.append(code('''labels = pd.concat(pd.read_csv(f, usecols=lambda c: c.strip() == "Label", encoding="latin-1")
                   for f in sorted(glob.glob(str(config.RAW / "cicids2017" / "*.csv"))))
labels.columns = ["Label"]
labels["Label"] = labels.Label.str.replace(r"^Web Attack.*?(Brute Force|XSS|Sql Injection)$", r"Web Attack - \\1", regex=True)
vc = labels.Label.value_counts()
fig, ax = plt.subplots(1, 2, figsize=(16, 5))
vc.plot.barh(ax=ax[0], logx=True, color=["tab:green"] + ["tab:red"] * (len(vc) - 1))
ax[0].invert_yaxis(); ax[0].set(title="CIC-IDS2017 flows per class (log scale)", xlabel="flows")
sim = {s: pd.read_json(config.REPLAY / f"{s}.jsonl", lines=True) for s in config.SOURCES}
share = pd.Series({s: d["_attack"].notna().mean() * 100 for s, d in sim.items()})
share.plot.bar(ax=ax[1], color="tab:red"); ax[1].set(title="PayRah sim: % of events that are attack", ylabel="%")
plt.tight_layout(); plt.savefig(FIG / "eda_imbalance.png", dpi=110); plt.show()
print("PayRah sim attack share %:", share.round(3).to_dict())
tbl = pd.DataFrame({"flows": vc, "pct": (vc / vc.sum() * 100).round(4)})
print(f"total {vc.sum():,} | benign {tbl.pct.iloc[0]}% | benign : rarest = {vc.iloc[0] // vc.iloc[-1]:,} : 1")
tbl'''))
C.append(md("""**Insight 2: attacks are a tiny minority, so accuracy is a useless metric.** CIC-IDS2017 is 80.3% benign, and the rarest classes are tiny: Heartbleed has 11 flows, SQL injection 21, Infiltration 36. That is a benign-to-rarest ratio of **206,645 : 1**. In PayRah's own week the attack share is even lower: 0.08% of emails, 0.5% of logins, 1.3% of flows. A model that always answers "benign" would score 80-99.9% accuracy and catch nothing.

*Consequence for Day 2:* use class weights or resampling, report **per-class recall and precision** and **false positives per day**, merge or drop classes with fewer than ~50 samples (Heartbleed, Infiltration, SQLi) or judge them only qualitatively, and keep rare and unseen classes out of training to test the anomaly detectors."""))

C.append(md("## 3. Top failed logins (SSO + SSH)"))
C.append(code('''fails = pd.concat([
    logins[logins["event.outcome"] == "failure"].assign(channel="sso"),
    auth_logs[auth_logs["event.outcome"] == "failure"].assign(channel="ssh")])
fails["country"] = fails["source.geo.country_iso_code"].fillna("internal")
by_ip = (fails.groupby(["source.ip", "country", "channel"]).agg(
    failures=("ts", "size"), users=("user.name", "nunique"), first=("ts", "min"), last=("ts", "max"))
    .sort_values("failures", ascending=False).reset_index())
by_ip["minutes"] = ((by_ip["last"] - by_ip["first"]).dt.total_seconds() / 60).round(1)
fig, ax = plt.subplots(1, 2, figsize=(16, 4))
fails.groupby("user.name").size().sort_values(ascending=False).head(10).plot.barh(ax=ax[0], color="tab:orange")
ax[0].invert_yaxis(); ax[0].set(title="Top 10 targeted accounts", xlabel="failed logins")
ax[1].hist(by_ip.failures, bins=50, log=True, color="tab:orange")
ax[1].set(title="Failures per source IP (log y)", xlabel="failures from one IP")
plt.tight_layout(); plt.savefig(FIG / "eda_failed_logins.png", dpi=110); plt.show()
print("source IPs with any failure:", len(by_ip), "| with > 20 failures:", int((by_ip.failures > 20).sum()))
print("failures by channel:", fails.channel.value_counts().to_dict())
by_ip.head(8)[["source.ip", "country", "channel", "failures", "users", "minutes", "first"]]'''))
C.append(md("""**Insight 3: the brute force stands out, and the internet background noise does not need alerts.** 228 source IPs failed a login at least once, but only **2 have more than 20 failures**:
* **91.22.156.216 (DE): 320 SSH failures against 4 accounts in 9.3 minutes** at 02:09 PKT. That is attack A2, and it is followed by a successful login.
* **182.180.44.10 (PK): 31 failures across 25 users over 6 days.** This is PayRah's own **office NAT**: ordinary typos from many people behind one IP.

All other IPs are internet scanners with ≤ 6 attempts each. *Consequence:* a brute-force rule needs a **rate** (e.g. > 20 failures in 10 min from one IP) and must treat known NAT/egress IPs differently. A plain "count failures per IP" rule would flag the office every week. Raising an alert for each scanner would add about 25 low-value alerts a day. They belong in a daily summary, not the alert queue."""))

C.append(md("## 4. Login patterns by hour and country"))
C.append(code('''ok = logins[logins["event.outcome"] == "success"].copy()
ok["country"] = ok["source.geo.country_iso_code"].fillna("?")
fig, ax = plt.subplots(1, 2, figsize=(17, 4.5))
heat = ok.pivot_table(index="country", columns="hour", values="ts", aggfunc="size", fill_value=0)
heat = heat.reindex(columns=range(24), fill_value=0)
# log colour scale + numbers: the 1 login from NG must be as visible as the 70 from PK
from matplotlib.colors import LogNorm
sns.heatmap(heat.replace(0, np.nan), ax=ax[0], cmap="Blues", norm=LogNorm(), annot=True, fmt=".0f",
            annot_kws={"size": 7}, cbar_kws={"label": "successful logins (log)"}, linewidths=.3)
ax[0].set(title="Successful SSO logins: country x hour (PKT), blank = 0")
fl = logins[logins["event.outcome"] == "failure"].copy()
fl["country"] = fl["source.geo.country_iso_code"].fillna("?")
pd.crosstab(fl.country, fl["payrah.mfa"]).plot.bar(stacked=True, ax=ax[1])
ax[1].set(title="Failed SSO logins by country (MFA used?)", ylabel="failures")
plt.tight_layout(); plt.savefig(FIG / "eda_login_hour_country.png", dpi=110); plt.show()
print("successful logins by country:", ok.country.value_counts().to_dict())
first_seen = ok.sort_values("ts").groupby(["user.name", "country"]).ts.first().reset_index()
first_seen = first_seen[first_seen.ts.dt.date > ok.ts.dt.date.min()]
print("\\n(user, country) pairs first seen after day 1:")
print(first_seen.sort_values("ts").to_string(index=False))
night = ok[(ok.hour >= 22) | (ok.hour < 6)]
print("\\nsuccessful logins 22:00-06:00 PKT:", len(night), "by", night["user.name"].nunique(), "users")
night.groupby(["user.name", "payrah.user.department"]).size().sort_values(ascending=False).head(8)'''))
C.append(md("""**Insight 4: "new country" alone is a coin flip, but context decides it.** 641 of 646 successful logins come from Pakistan, inside each person's working hours. Only **2 (user, country) pairs appear for the first time** during the week:
* *qani.gohar* from **AE**: a travelling employee, with MFA and their usual browser. **Benign.**
* *ikhlaas.lahiah* from **NG** at 10:26 on the 24th: **without MFA**, a new Linux/Firefox user agent, 2 failures first, and 13 minutes after a phishing email. **Attack A1.**

A "first-seen country" rule would be 50% precise here. Adding MFA, user agent and the preceding phishing email separates the two cleanly. That is why the alerts are scored with context (Day 2) and correlated (Day 3). Night logins (22:00-06:00) are rare: just **1** in the week, by *kamal.zaahir* (operations, resigning), the start of the insider scenario A3. Failed SSO logins from CN, RU, NG and US are all non-MFA scripted attempts (password spraying), never followed by a success."""))
C.append(md("""## Summary: what this EDA means for detection (Day 2)
1. **Imbalance is extreme** (up to 206,645 : 1), so we use class weights, per-class metrics and false positives per day, never plain accuracy.
2. **Rates beat counts:** brute force is "many failures *in a short window*". The office NAT has more failures in total but spreads them over days.
3. **Per-user baselines beat global thresholds:** the new country, night login and large upload signals each catch an attack, but only become precise with context (MFA, user agent, department, the user's own history). That is the job of UEBA.
4. **Enrichment pays off:** the VPN-lease and laptop-owner lookups turn IPs into named users, which correlation (Day 3) needs in order to join email → login → file access → upload into a single incident.
5. **Most "alerts" are background noise** (scanners, spraying): summarise them rather than paging an analyst. This is where the 70% reduction target will come from."""))

nb = nbf.v4.new_notebook()
nb["cells"] = C
nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
Path("notebooks").mkdir(exist_ok=True)
nbf.write(nb, "notebooks/01_security_eda.ipynb")
print("written notebooks/01_security_eda.ipynb")
