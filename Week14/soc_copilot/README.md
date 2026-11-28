# AI SOC Copilot for PayRah

NetixSol Week 14 capstone. PayRah (payments) produces 50M log lines and 2,000 alerts a day, and 95% of the alerts are false positives. This project collects the security data in real time, detects attacks with ML, correlates alerts into incidents, and lets an LLM Copilot investigate and propose (human-approved) responses.

> Only public datasets (CIC-IDS2017, LogHub) and **simulated** attacks are used. Nothing scans or touches real systems.

## Quick start (Day 1 pipeline)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -e .
copy .env.example .env                 # then add your OPENROUTER_API_KEY
docker compose up -d                   # Redpanda + OpenSearch

.venv\Scripts\python -m soc.simulator.generate                       # 7 days + 3 attacks -> data/replay
.venv\Scripts\python -m soc.pipeline.consumer --reset --idle-exit 15  # terminal 1
.venv\Scripts\python -m soc.pipeline.producer --speed 0              # terminal 2 (or --speed 600 for a live-looking stream)

.venv\Scripts\python -m eval.parsing_accuracy     # Drain3 / regex accuracy
.venv\Scripts\python -m eval.throughput_test      # throughput + latency
```

Public data (git-ignored): put the CIC-IDS2017 *MachineLearningCVE* CSVs in `data/raw/cicids2017/`. `eval.parsing_accuracy` reads `data/raw/loghub/OpenSSH_2k.log_structured.csv` from the LogHub repo.

## Layout

| Path | What |
|---|---|
| `soc/simulator/` | Simulated PayRah: 50 employees, assets, 7 days of telemetry, 3 multi-stage attacks with ground truth |
| `soc/pipeline/` | Kafka producers, consumer, Drain3/regex parsing, ECS normalisation + enrichment, OpenSearch storage |
| `eval/` | Parsing accuracy, throughput/latency tests (later: end-to-end and adversarial evaluation) |
| `notebooks/01_security_eda.ipynb` | Security EDA with insights (rebuilt by `scripts/build_eda_notebook.py`) |
| `docs/` | Security fundamentals report, architecture, figures |

## The three simulated attacks (last day, 24 Nov 2026)

| ID | Scenario | Time (PKT) |
|---|---|---|
| A1 | Phishing email → login from Nigeria without MFA → finance file grab → ~800 MB exfiltration | 10:12-11:10 |
| A2 | SSH brute force (320 attempts) on `pay-db-01` → success → new `svc_backup` user added to sudo | 02:09-02:25 |
| A3 | Resigning ops employee pulls HR + customer files at night → mails them to a personal Gmail + 950 MB upload | 22:30-23:40 |

See [docs/architecture.md](docs/architecture.md) for the design and the measured numbers.
