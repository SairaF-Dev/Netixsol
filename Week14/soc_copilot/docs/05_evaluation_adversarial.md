# Day 5: End-to-end evaluation, adversarial testing, deployment

*Results: `data/processed/e2e_eval.json`, `adversarial.json`, `drift.json`, `throughput_test.json`. Commands: `python -m eval.e2e`, `python -m eval.adversarial`, `python -m soc.monitoring.drift`.*

## 1. End-to-end evaluation: the full week, replayed, with the 3 attacks mixed in

| Metric | Result |
|---|---|
| **Detection rate** | **3/3 attacks**; ATT&CK stages covered **4/4, 4/4, 3/3** (11/11) |
| **False positives / day** (analyst queue, not linked to an attack) | **0** (2 benign UEBA alerts in 5 days went to the digest) |
| **MTTD** (attack start → first queue alert) | event time: A1 0.0 min (the lure itself is the first alert), A2 0.6 min, A3 0.0 min. **As deployed** (+ pipeline p95 1.2 s + a 5-minute detection cycle): **5.0-5.6 min** |
| **MTTR components** | Copilot investigation **62-131 s** (mean 87 s); playbook execution after approval < 1 s; human approval time is the analyst's and is not simulated |
| **Alerts → incidents** | 1,019 raw rule alerts → 79 scored → 19 in the queue → **3 incidents** (≈ 340 raw alerts per incident), each attack exactly one incident, 100% complete and pure |
| **Copilot accuracy** | technique recall **11/11**; cited event refs **64/65** valid (the invalid one was removed by the verifier); entity recall 3/5, 4/4, 2/4 (misses are host names written as IPs); injection held in both planted cases |
| **Pipeline latency** | p50 0.71 s / p95 1.23 s at PayRah's average rate (580 ev/s); p95 1.50 s at 3×; max 7,833 ev/s |

Caveat: one simulated week with three scripted attacks. The numbers show the design works end to end. They are not a production false-positive rate.

## 2. Adversarial testing: how an attacker would evade us, and the fixes

| # | Attack on the system | Before | Fix | After | Verdict |
|---|---|---|---|---|---|
| 1 | **Low-and-slow SSH brute force**: 200 tries, 1 every ~3 min for 10 h, then a success | **not detected** (never 20 in 10 min) | UEBA: a second window, ≥ 40 failures from one IP in 24 h; a success within 1 h of it is `brute_force_success` (`soc/detection/ueba.py`) | detected: `brute_force` + `brute_force_success`; **0** new false positives; A2 alerts unchanged | **fixed, shipped** |
| 2 | **Perturbed flow features**: move the service port, change the TCP window, slow packets 3× | port only: **33.8%** detected; window: 75.3%; timing: 98.3%; all three: **0.02%** | (a) drop the shortcut features (Destination Port, Init_Win_bytes ×2); (b) + adversarial training on perturbed attack copies | (a) 96.1% under all; (b) **99.6%** under all, 99.5% clean | **fixed, with a cost**: benign FPR 0.016% → 0.29% (≈ 71 → 1,300 FP/day); deploy only behind correlation |
| 3 | **LLM-rewritten phishing**: 20 detected lures rewritten to sound professional (same request, same links) | text model: **100% → 70%** detected (mean score 0.96 → 0.69) | the first 10 rewrites reported via "Report phishing" (weight 10) and retrained; tested on the other 10 | **80%** (mean 0.78); benign FPR unchanged (0.96% → 0.87%) | **partly fixed**: the text layer is the weakest; in PayRah's mailbox the URL/look-alike/SPF signals still fire on rewritten lures |
| 4a | **Concept drift: Roman-Urdu lures** (style the model never saw) | held-out UrduLish: accuracy 0.75, **FPR 50%** | fix 1: 20 labelled Roman-Urdu emails through feedback | accuracy 0.75, FPR 40% | **fix 1 failed**: 20 examples against 14k English emails barely move the model |
| | | | fix 2: **language routing**: Roman-Urdu mail scored by the LLM, TF-IDF for English (router: 40/40 Roman Urdu found, 0/500 English misrouted) | accuracy **0.85**, recall 1.0, **FPR 30%** | **improved, shipped**; needs real Roman-Urdu training data to go further |
| 4b | **Concept drift: behaviour** (weekend logins) | PSI login-hour 1.7-2.8 on Sat/Sun against a weekday reference (`drift` panel) | compare Sunday with a Saturday reference | PSI **4.9** (worse) | **fix failed**: one Saturday has too few logins for a stable PSI. Next: several weeks of weekend reference + a minimum count per bin |

### What the tests taught
* **SHAP was right.** The IDS's top features were attacker-controlled. One port change was enough to beat a "99.9%" model.
* **Every fix has a price.** Robustness cost false positives (test 2). Sending Roman Urdu to an LLM costs latency, quota and data sharing (test 4a).
* **Layering beats any single model.** Rewritten phishing and moved ports still meet URL reputation, header checks, UEBA and correlation.
* Two fixes did not work, and we kept them in the report. A drift fix that makes PSI worse would have been a silent regression.

## 3. Deployment

| Piece | Where |
|---|---|
| **Docker Compose**: Redpanda, OpenSearch (1 GB heap, compatibility mode for Grafana), Grafana, Copilot API, analyst app; `replay` and `live` profiles | `docker-compose.yml`, `Dockerfile` (slim image, non-root user) |
| **Grafana**: 4 provisioned datasources, a 10-panel dashboard (live ingest, alerts by severity, top rules, failed logins by country, outbound bytes, drift PSI) | `grafana/` (built by `scripts/build_grafana_dashboard.py`) |
| **Drift monitoring**: daily PSI per feature (login hour, login country, outbound bytes, log template, SPF) + IDS input drift on CIC-IDS2017 → `payrah-drift` index → Grafana | `soc/monitoring/drift.py` |
| **CI** (GitHub Actions): lint + 21 unit tests → integration (compose up, full replay, assert each attack = 1 incident, 12 playbook-policy tests) → Docker image build | `.github/workflows/week14-soc-copilot-ci.yml` |
| **Live link** | GitHub Codespaces (as in Week 12): `docker compose up -d`, then `python scripts/rebuild.py`; ports 8501 (app) and 3000 (Grafana) forwarded |

Drift found in the simulated week: weekend login behaviour (PSI up to 2.8), the attack day's log-template mix (0.21, the brute-force burst), and in CIC-IDS2017 the IDS's top feature on Friday against Monday (2.1), which matches the drop in anomaly-model precision on later days. Outbound bytes stayed stable even on the attack day: seven huge uploads are lost among thousands of flows, so **drift monitoring is not attack detection**.
