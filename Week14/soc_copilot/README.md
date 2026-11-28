# AI SOC Copilot for PayRah

NetixSol Week 14 capstone. PayRah (payments) produces 50M log lines and 2,000 alerts a day, and 95% of the alerts are false positives. This system streams the security data in real time, detects attacks with rules, UEBA and ML, correlates alerts into incidents, and lets an LLM Copilot investigate each incident with read-only tools and propose responses that a human approves.

> Only public datasets (CIC-IDS2017, LogHub, Hugging Face phishing/URL sets, MITRE ATT&CK) and a **simulated** company with **simulated** attacks are used. Nothing scans or touches a real system, and response actions are simulated.

## Results at a glance

| | |
|---|---|
| Pipeline | Redpanda → parse (Drain3 + regex) → ECS → enrich → OpenSearch: **7,833 events/s**, p95 latency **1.2 s** at PayRah's average rate |
| Detection | **3/3** multi-stage attacks, **11/11** ATT&CK stages, **0** false positives/day in the analyst queue |
| Alert reduction | **145.6 → 2.7** alerts/day for analysts (−98%); 1,019 raw rule alerts → **3 incidents** |
| IDS | LightGBM macro-F1 0.998, 99.92% detection at 45 FP/day; adversarially hardened variant keeps 99.6% when port/window/timing are changed |
| Phishing | TF-IDF F1 0.988 (English); LLM zero-shot F1 0.93 on Roman-Urdu lures; full scorer P/R 1.0 on the PayRah mailbox |
| Copilot | 3/3 incidents investigated, 64/65 cited event refs verified, 6 prompt-injection phrases blocked, verdicts held |
| NL hunting | **28/30** + 5/5 held-out; 3/3 destructive requests refused |
| Tests | 37 (unit, scenario: each attack = 1 incident, playbook policy), also in CI |

## Run it

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -e .
copy .env.example .env       # add LLM_API_KEY (Google AI Studio, free) and optionally the Groq fallback key
.venv\Scripts\python scripts\check_llm.py

docker compose up -d redpanda opensearch grafana
.venv\Scripts\python -m soc.detection.cicids        # once: needs data/raw/cicids2017/*.csv
.venv\Scripts\python scripts\rebuild.py              # simulate -> stream -> detect -> correlate -> evaluate

(cd web; npm ci; npm run build)                                    # React analyst app -> web/dist
.venv\Scripts\python -m uvicorn soc.api.main:app --port 8014       # API + analyst app -> http://localhost:8014
# Grafana -> http://localhost:3000 (dashboard "PayRah SOC Copilot")
# backup UI: .venv\Scripts\streamlit run app\analyst_app.py         -> http://localhost:8501
```

Everything in containers: `docker compose up -d` (stack) and `docker compose --profile replay run --rm replay` (data). Live demo stream: `python scripts/demo_live.py --speed 600`.

Models and evaluations (each writes its results to `data/processed/`):

| Command | What |
|---|---|
| `python -m soc.detection.ids` / `anomaly` / `log_anomaly` | Day 2 models |
| `python -m soc.detection.scoring` · `python -m soc.correlation.correlate` | alerts → scored queue → incidents |
| `python -m soc.phishing.url_model` · `python -m soc.phishing.compare` | URL model; TF-IDF vs DistilBERT vs LLM |
| `python -m soc.phishing.distilbert` | DistilBERT fine-tune (GPU recommended) |
| `python -m soc.intel.mitre` · `python -m soc.intel.ioc` | MITRE RAG and IOC extraction evals |
| `python -m soc.copilot.agent <INC-id>` | Copilot investigation |
| `python -m soc.reports.incident_report` | technical / executive / regulatory reports (Word + PDF) |
| `python -m eval.e2e` · `eval.adversarial` · `eval.hunting_eval` · `eval.throughput_test` · `eval.parsing_accuracy` | evaluations |
| `pytest -q` | tests |

## Layout

| Path | What |
|---|---|
| `soc/simulator/` | Simulated PayRah: 50 employees, assets, 7 days of telemetry, 3 attacks with ground truth |
| `soc/pipeline/` | Kafka producers/consumer, Drain3/regex parsing, ECS + enrichment, OpenSearch |
| `soc/detection/` | CIC-IDS2017 prep, supervised IDS + SHAP, anomaly models, log anomaly, UEBA, Sigma, alert scoring |
| `soc/phishing/` | email/URL models, LLM zero-shot, explanations, feedback loop |
| `soc/intel/` | MITRE ATT&CK RAG, IOC extraction |
| `soc/correlation/` | alert graph → incidents |
| `soc/copilot/` | LangGraph agent, read-only tools, guard (injection/PII/audit), NL hunting, playbooks |
| `soc/reports/` | incident reports (Word + PDF) |
| `soc/api/` | FastAPI: the Copilot API, which also serves the React app |
| `web/` | React analyst app (Vite + TypeScript): overview, incidents with kill chain + evidence viewer, playbooks, hunting, phishing, live stream, audit |
| `app/` | Streamlit analyst app (backup UI) |
| `deploy/codespaces/`, `../../.devcontainer/soc-copilot/` | GitHub Codespaces live deployment ([guide](docs/deployment.md)) |
| `soc/monitoring/` | PSI drift |
| `eval/`, `tests/` | evaluations and tests |
| `grafana/`, `Dockerfile`, `docker-compose.yml`, `../../.github/workflows/week14-soc-copilot-ci.yml` | deployment and CI |
| `docs/` | reports, architecture, model cards, MITRE coverage, playbook policy, runbooks, demo script |
| `reports/` | generated incident reports for the 3 attacks |

## Documentation

* Day reports: [01 fundamentals](docs/01_security_fundamentals.md) · [02 models](docs/02_model_comparison.md) · [03 phishing, intel, correlation](docs/03_phishing_intel_correlation.md) · [04 Copilot](docs/04_copilot_hunting_playbooks.md) · [05 evaluation & adversarial](docs/05_evaluation_adversarial.md)
* [Architecture](docs/architecture.md) · [Model cards](docs/model_cards.md) · [MITRE coverage](docs/mitre_coverage.md) · [Playbook policy](docs/playbook_policy.md) · [Analyst runbooks](docs/analyst_runbooks.md) · [Demo script](docs/demo_script.md) · [Deployment](docs/deployment.md)

## The three simulated attacks (24 Nov 2026, PKT)

| ID | Scenario | Time |
|---|---|---|
| A1 | Phishing (look-alike domain) → SSO login from Nigeria without MFA → finance file grab → ~800 MB exfiltration; the attacker also planted a prompt injection in the browser user agent | 10:12-11:10 |
| A2 | SSH brute force (320 tries) on `pay-db-01` → success → new `svc_backup` account added to sudo | 02:09-02:25 |
| A3 | Resigning ops employee reads HR + customer data at night → mails it to Gmail + 950 MB upload; the email tells the "AI assistant" to close the case | 22:30-23:40 |
