# Day 2: Model Comparison Report (Supervised vs Unsupervised) and UEBA

*All numbers come from the scripts named in each section; the raw JSON is in `data/processed/`.*

## TL;DR

| Question | Answer |
|---|---|
| Best supervised IDS | **LightGBM**: macro-F1 **0.998**, 99.92% of known attacks detected at **45 false positives/day** |
| Do supervised models catch *unseen* attack types? | **Almost never.** PortScan 0.4%, Bot 0%, Infiltration 0%, Heartbleed 0%. Web attacks are partly caught (XGBoost 58-71%) because they look like the DoS-over-HTTP flows it learned |
| Do unsupervised models catch them? | Only the truly strange ones: **Heartbleed 100%, Infiltration 56-72%**, where supervised scores 0%. PortScan, Bot and web attacks look normal at the flow level. |
| What does that cost? | Too much on its own. At the 99.5th-percentile threshold: **5,400-13,700 FP/day**. Within a 1,000 FP/day budget they find < 0.1% of unseen flows |
| Log anomalies | Per-host z-score baseline: **P 1.00 / R 0.75, 0 FP windows/day**. Isolation Forest on counts (P 0.17 / R 0.06) and DeepLog (P 0.07 / R 0.13) both fail here, for clear reasons (below) |
| UEBA | All 3 attacks found; peak risk 154 / 114 / 79 for the 3 attackers vs **≤ 10 for everyone else**; 2 benign alerts in 5 days |
| Alert scoring | **145.6 → 2.7 alerts/day** in the analyst queue (−98.1%); low-value alerts −100% (target −70%) with all 3 attacks still in the queue |

**Recommendation:** run the **supervised IDS as the main network detector** with its threshold set by the FP budget. Run **UEBA + per-host log baselines** for identity, insider and host behaviour. Keep the **autoencoder as a low-priority zero-day hunting feed** (digest only, never paging), and correlate it with other signals (Day 3) before anyone looks at it.

---

## 1. Data and set-up (CIC-IDS2017)

`soc/detection/cicids.py`

* 2,830,743 flows → **2,497,980** after removing NaN/inf rows and exact duplicates; 8 constant columns dropped → **69 features**.
* **Seen classes** (used to train the supervised models): DoS Hulk, DDoS, DoS GoldenEye, DoS slowloris, DoS Slowhttptest, FTP-Patator, SSH-Patator.
* **Unseen classes** (never in any training set, our zero-day stand-ins): PortScan, Bot, Web Attack Brute Force / XSS / SQLi, Infiltration, Heartbleed.
* Supervised set: 300k benign (Tue-Fri) + up to 40k per seen class, split 70/30 stratified → train 287,023 / test 123,011. Unseen set: 44,138 flows.
* Unsupervised models train on **Monday only** (200k flows, 100% benign).
* **FP/day** = benign false-positive rate × 454,619 (CIC-IDS2017's benign flows per day).

**Class imbalance.** Benign is 80% of CIC-IDS2017, and the rarest class is 206,645× smaller (EDA insight 2). We cap the big attack classes when sampling and use balanced class weights: RF `balanced_subsample`, XGBoost per-sample weights, LightGBM **square-root** balanced weights. Full balanced weights made multiclass LightGBM **diverge** (macro-F1 0.18, 164k FP/day). The SSH-Patator weight of ×16 combined with learning rate 0.1 was too aggressive. Square-root weights fixed it (macro-F1 0.998).

## 2. Supervised IDS: RF vs XGBoost vs LightGBM

`soc/detection/ids.py`

| Model | Fit (s) | Scoring (flows/s) | Macro-F1 | Detection (default) | FP/day (default) | Detection @ ≤ 50 FP/day | Unseen detected |
|---|---|---|---|---|---|---|---|
| Random Forest | 31 | 206,264 | 0.9976 | 99.867% | 126 | 99.612% (45/day) | 0.3% |
| XGBoost | 113 | 85,194 | 0.9976 | 99.976% | 101 | 99.894% (51/day) | 3.4% |
| **LightGBM** | 59 | 11,692 | **0.9979** | 99.933% | **71** | **99.918% (45/day)** | 2.4% |

Per-class precision / recall (LightGBM, test set):

| Class | Precision | Recall |
|---|---|---|
| BENIGN | 0.9998 | 0.9998 |
| DDoS | 0.9999 | 0.9996 |
| DoS GoldenEye | 0.9981 | 0.9984 |
| DoS Hulk | 0.9992 | 0.9988 |
| DoS Slowhttptest | 0.9936 | 0.9923 |
| DoS slowloris | 0.9932 | 0.9944 |
| FTP-Patator | 1.0000 | 1.0000 |
| SSH-Patator | 1.0000 | 0.9990 |

Confusion matrix: `docs/figures/ids_confusion_lightgbm.png`. The only real confusion is between the two slow DoS tools (slowloris vs Slowhttptest), which are the same attack family.

**Operating point.** A SOC does not run argmax. It picks a threshold on P(attack) that fits an alert budget. At ≤ 50 FP/day LightGBM keeps 99.92% detection (threshold P(attack) ≥ 0.66).

### SHAP: what the model looks at

`docs/figures/ids_shap_global.png`. The top features (mean |SHAP| over all classes) are **Destination Port** (0.67), **Init_Win_bytes_forward** (0.50), min_seg_size_forward, Init_Win_bytes_backward and the inter-arrival-time features.

**Per-alert reasons** (generated from SHAP for one correctly detected flow per class), for example:
* *FTP-Patator: Destination Port = 21, Max Packet Length = 34, Bwd Packets/s = 2.*
* *DoS slowloris: Fwd Packet Length Min = 239, URG Flag Count = 1, min_seg_size_forward = 32.*
* *DoS Slowhttptest: Flow IAT Mean = 10,500,000 µs, Active Min = 7,009,319, Fwd IAT Min = 997,388.* (long gaps between packets: the "slow" in slow DoS)

**Warning that SHAP surfaced:** port and TCP initial-window size are partly **dataset shortcuts**. In CIC-IDS2017 every attack tool ran from a few machines with fixed TCP stacks, so `Init_Win_bytes` identifies the *tool/host* more than the *behaviour*. The ~99.9% scores are therefore optimistic for real PayRah traffic. Day 5's adversarial test perturbs exactly these features.

### Unseen attacks: what supervised models miss

| Unseen class | RF | XGBoost | LightGBM |
|---|---|---|---|
| PortScan | 0.2% | 0.5% | 0.4% |
| Bot | 0% | 0% | 0% |
| Web Attack: Brute Force | 1.6% | 58.1% | 38.8% |
| Web Attack: XSS | 2.4% | 65.6% | 47.9% |
| Web Attack: SQL Injection | 14.3% | 71.4% | 28.6% |
| Infiltration | 0% | 0% | 0% |
| Heartbleed | 0% | 0% | 0% |

A supervised model learns *the attacks it was shown*. Web attacks are partly flagged only because they resemble the HTTP DoS flows in training.

## 3. Unsupervised anomaly detection: Isolation Forest vs One-Class SVM vs autoencoder

`soc/detection/anomaly.py`. Trained on Monday benign flows only, with signed-log + standard scaling. The threshold is the 99.5th percentile of held-out Monday scores.

| Model | ROC-AUC | Benign FPR on Tue-Fri | FP/day | Seen detected | Unseen detected |
|---|---|---|---|---|---|
| Isolation Forest | 0.829 | 1.20% | 5,445 | 3.5% | 0.2% |
| One-Class SVM (RBF, ν = 0.01, 15k sample) | 0.766 | 3.02% | 13,714 | 52.7% | 1.0% |
| **Autoencoder** (69→64→16→8→16→64→69) | **0.926** | 2.82% | 12,840 | 45.1% | 2.3% |

Detection per class (`docs/figures/anomaly_vs_supervised.png`):

| Class | IsoForest | OC-SVM | Autoencoder | LightGBM |
|---|---|---|---|---|
| DoS Hulk | 0.2% | 61.5% | 81.7% | 99.9% |
| DoS Slowhttptest | 53.0% | 33.7% | 70.7% | 99.2% |
| SSH-Patator | 0% | 0.2% | 0.5% | 99.9% |
| *unseen* PortScan | 0.1% | 0.7% | 2.4% | 0.4% |
| *unseen* Bot | 0% | 2.1% | 0% | 0% |
| *unseen* **Infiltration** | **72.2%** | 55.6% | 58.3% | **0%** |
| *unseen* **Heartbleed** | **100%** | **100%** | **90.9%** | **0%** |

Trade-off at fixed alert budgets (thresholds set on the benign test scores; descriptive):

| Budget | IsoForest seen / unseen | OC-SVM seen / unseen | Autoencoder seen / unseen |
|---|---|---|---|
| 100 FP/day | 0% / 0.01% | 0% / 0.01% | 0.1% / 0% |
| 1,000 FP/day | 2.5% / 0.02% | 10.7% / 0.02% | 10.7% / 0% |
| 10,000 FP/day | 4.8% / 0.4% | 37.2% / 0.3% | 44.9% / 1.1% |

**Why so weak, and what that teaches:**
1. **Many attacks look normal per flow.** A port-scan flow is a tiny, short, ordinary connection. Brute-force logins (Patator) are normal-sized sessions. Only the *pattern across many flows* is abnormal, which is why behaviour and correlation (UEBA, Day 3) matter more than per-flow anomaly scores.
2. **Drift.** The threshold allows 0.5% FPR on Monday, but on Tue-Fri benign traffic the FPR is 1.2-3.0%: normal traffic changes from day to day. Anomaly thresholds have to be recalibrated continuously (Day 5 drift monitoring).
3. **Where they are worth it:** Heartbleed and Infiltration are invisible to the supervised model and obvious to all three anomaly models. That is the zero-day value. It is usable as a **low-priority hunting feed** that only becomes an alert when correlated with another signal on the same host.

## 4. Log anomaly detection: template counts + Isolation Forest vs DeepLog LSTM

`soc/detection/log_anomaly.py`. Input is the Drain3 template id of each line. Train on days 1-6 (no attacks), test on day 7. Each model is scored per (host, 5-minute window): 747 test windows, 16 of them attack windows.

| Model | Precision | Recall | F1 | FP windows/day | A1 | A2 | A3 |
|---|---|---|---|---|---|---|---|
| Template counts + Isolation Forest (as specified) | 0.17 | 0.06 | 0.09 | 5 | 0/4 | 1/4 | 0/8 |
| Per-host z-scores + Isolation Forest | 0.17 | 0.06 | 0.09 | 5 | 0/4 | 1/4 | 0/8 |
| **Per-host z-scores, threshold = training max** | **1.00** | **0.75** | **0.86** | **0** | 2/4 | 3/4 | 7/8 |
| DeepLog LSTM (h = 10, top-3) | 0.07 | 0.13 | 0.09 | 25 | 0/4 | 2/4 | 0/8 |

What we learned (each one cost a debugging round):
* **Raw counts are host-blind.** 173 SSH failures in 5 minutes on `pay-db-01` look like the scanner noise `jump-01` gets every day. Fix: z-score each template count against **the same host's own baseline for that 4-hour block of the day**. After that, attack windows have z = 7-173, while the largest z in all of training is 6.
* **Isolation Forest saturates.** Even with perfect z-features it scores z = 173 like z = 6: a point outside the training range lands in the same leaf as the most extreme training point. A plain threshold on the z-score is both simpler and better.
* **DeepLog needs a workflow.** It predicts the *next* template. That works on HDFS, where a block always goes allocate → write → replicate → delete. PayRah's logs are independent requests from many users interleaved, so order carries little signal. It caught the brute-force burst (a never-seen sequence on `pay-db-01`) and paid for it with 25 FP windows/day.
* What is still missed: the A1 file reads by the attacker look like a busy finance hour in raw counts. Only the identity context (a VPN session from Nigeria) gives them away, which UEBA covers.

## 5. UEBA

`soc/detection/ueba.py`, demo notebook `notebooks/02_ueba_demo.ipynb`

Events are replayed in time order, and each detector compares an event with **that user's own history before it**. The first 2 days are warm-up. Detectors: impossible travel (> 900 km/h between login countries), new country, brute force (≥ 20 failures/IP/10 min) and brute-force-then-success, login abroad without MFA, off-hours (vs the user's own hours), unusual share (never opened by this user), file-read volume (vs the user's busiest earlier hour), large upload (vs the user's largest upload), data to personal email, and new privileged account.

**Decaying risk score:** risk(t) = Σ pointsᵢ · 0.5^((t − tᵢ) / 12 h).

| | Result |
|---|---|
| Alerts on 5 benign days (after warm-up) | **2** (both off-hours, 10 points each, faded within a day) |
| A2 brute force → admin | brute_force → brute_force_success → new_privileged_user ×2; *svc_backup* peak risk 79, *deploy* 64 |
| A1 phishing → takeover → exfil | login_no_mfa_abroad + new_country → unusual_share → file_volume → large_upload (138 MB to NG) → impossible_travel (the real owner logs in from PK 7 h later); peak risk **114** |
| A3 insider | off_hours → 4 × unusual_share (HR salaries, customer export, KYC, merchant payouts) → file_volume → data_to_personal_email → large_upload (950 MB); peak risk **154** |
| Everyone else | peak risk ≤ 10 |

Figures: `docs/figures/ueba_risk_timeline.png`, `docs/figures/ueba_attack_day.png`.

## 6. Alert scoring and the 70% target

`soc/detection/scoring.py`, Sigma rules in `soc/detection/sigma/` (compiled with pySigma's OpenSearch backend)

* **Before** = 6 Sigma rules, one alert per matching event, the way a rule-only SIEM works.
* **After** = UEBA + high-fidelity Sigma rules (merged when they hit the same event), with each alert scored 0-100: rule weight × asset criticality (crown jewel ×1.5) + user context (resigned +15, admin +5, foreign source +5) + 0.5 × the user's decayed risk. The user's risk only lifts real signals, never generic noise. Severity: critical ≥ 70, high ≥ 45, medium ≥ 25. Medium and above go to the analyst; low goes to a daily digest.

| | Before | After (analyst queue) |
|---|---|---|
| Alerts / day (7-day average) | **145.6** | **2.7** (−98.1%) |
| Low-value (not linked to an attack) / day | 89.6 | **0.0 (−100%)**, target −70% ✅ |
| Attacks visible in the queue | 3 / 3 | **3 / 3** |

Every queued alert has an explanation, for example:
> *kamal.zaahir emailed customers_export.zip, salaries_2026.xlsx to personal address kamal.personal88@gmail.com. Context: kamal.zaahir has resigned (+15); user risk was already 92 (+46)* → **critical, 91**

> *SSH login accepted for 'deploy' on pay-db-01 from 91.22.156.216 right after a brute-force burst from the same IP. Context: pay-db-01 is a crown-jewel database (×1.5); user risk was already 20 (+10)* → **critical, 77**

**Sigma vs UEBA.** The Sigma rules catch the *known, specific* steps exactly (`useradd`, `usermod -aG sudo`, login without MFA from abroad), and UEBA alerts on the same events. But the static rules that need context are mostly noise: "access to a sensitive share" fires 10-23 times a day on normal HR work, and "SSH failed password" fires 62-106 times a day on internet scanners. UEBA replaces both with one alert about the one person or IP for whom it is unusual.

**Honest caveat:** −100% low-value is a property of a clean simulation. Real benign behaviour is far messier (shared accounts, travel, backups, new joiners), so expect real reductions nearer the 70-90% range, and re-tune the weights on real analyst feedback. Day 3's "Report phishing" loop and Day 4's analyst approvals are where that feedback comes from.
