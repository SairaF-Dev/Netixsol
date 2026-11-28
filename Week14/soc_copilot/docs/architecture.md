# Architecture

```mermaid
flowchart LR
    subgraph SRC["Sources (simulated PayRah week + public data)"]
        SIM["simulator<br/>50 staff · 7 days · 3 attacks"]
        CIC[("CIC-IDS2017")]
        PHD[("phishing emails + URLs<br/>HF datasets")]
        ATT[("MITRE ATT&CK<br/>STIX bundle")]
    end

    subgraph STREAM["Redpanda (Kafka API)"]
        T[["payrah.flows · logs · logins · emails"]]
    end

    subgraph PIPE["Consumer"]
        P["Drain3 + regex parse"] --> N["ECS normalise"] --> E["enrich: GeoIP · CMDB · HR · VPN lease"]
    end

    OS[("OpenSearch<br/>payrah-* events · alerts · incidents · drift")]

    subgraph DET["Detection (Day 2-3)"]
        S["Sigma rules (pySigma)"]
        U["UEBA + decaying risk"]
        L["log z-score / DeepLog"]
        IDS["IDS: LightGBM · RF · XGB<br/>anomaly: AE · IF · OCSVM"]
        PH["phishing: text + URL + headers"]
        SC["alert scoring<br/>severity + reason"]
        CO["correlation graph<br/>→ incidents (kill chain)"]
    end

    subgraph COP["SOC Copilot (Day 4)"]
        AG["LangGraph agent<br/>collect → investigate → report → verify"]
        TL["read-only tools"]
        GD["guard: injection · PII · audit"]
        HU["NL hunting<br/>spec → validated DSL"]
        PB["playbooks<br/>propose → approve → rollback"]
        RP["reports: technical · executive · regulatory<br/>(Word + PDF)"]
        RAG["MITRE RAG · IOC extraction"]
    end

    subgraph SERVE["Serving (Day 5)"]
        API["FastAPI"]
        APP["Streamlit analyst app"]
        GF["Grafana"]
        DR["PSI drift monitor"]
    end
    LLM{{"LLM: Gemini chain<br/>→ Groq fallback"}}

    SIM -- producers --> T --> P
    E -- bulk, commit after write --> OS
    OS --> S & U & L --> SC --> CO --> OS
    CIC --> IDS
    PHD --> PH
    ATT --> RAG
    OS --> TL --> GD --> AG
    AG --> RP
    AG --> PB
    HU --> OS
    AG & HU & RAG & PH -.-> LLM
    API --> AG & HU & PB & PH & RP
    APP --> API
    GF --> OS
    DR --> OS
```

## Components and why

| Layer | Choice | Reason |
|---|---|---|
| Streaming | **Redpanda** (Kafka API) | One container, about 1 GB of RAM, same client code as Kafka. One topic per source, keyed by user/IP to keep per-entity order. |
| Parsing | **Drain3 + regex** | Drain3 finds templates on its own (it feeds the log-anomaly models). Regex extracts exact fields for detections. |
| Schema | **ECS** | One name per concept, so one query or rule spans all sources. |
| Store | **OpenSearch only** | Search + aggregations for the Copilot, hunting and Grafana. A second store (ClickHouse) would cost RAM without changing a result. |
| Detection | Sigma + UEBA + ML | Sigma for exact known steps, UEBA for "unusual for this person", ML for flows, phishing and logs. |
| Triage | scoring + correlation | Turn 1,019 raw rule hits/week into 19 queue alerts and 3 incidents. |
| Copilot | **LangGraph** + read-only tools | Explicit graph: deterministic evidence collection, bounded tool loop, separate report step, a verifier that enforces "every claim backed by an event". |
| LLM | any OpenAI-compatible API, **model chain** | Free tiers give each model its own quota: Gemini 3.5 Flash → Flash-Lite → 3.1 Flash-Lite → Groq gpt-oss-120b. Every call is cached, so evaluations are reproducible. |
| Actions | simulated SOAR in SQLite | Human approval, four-eyes for crown jewels, audit, rollback. Nothing touches a real system. |
| Serving | FastAPI + Streamlit + Grafana | API key + server-side roles; a demo-ready analyst UI; operational dashboards over OpenSearch. |
| Ops | Docker Compose, CI, PSI drift | One `docker compose up`; CI replays the week and asserts 3 attacks = 3 incidents. |

## Data flow of one attack (A2, SSH brute force)

1. 320 `sshd Failed password` lines → Redpanda → parsed (template *Failed password for <USER>*), ECS, GeoIP DE, host `pay-db-01` (criticality 4).
2. UEBA: ≥ 20 failures in 10 min → `brute_force`; the next `Accepted password` from that IP → `brute_force_success`; `useradd` and `usermod -aG sudo` → `new_privileged_user` ×2. Sigma matches the same events (merged).
3. Scoring: crown-jewel ×1.5 + rising user risk → scores 30 → 77 → 60 → 80 (medium → critical).
4. Correlation: shared IP / host / user within 8 h → **1 incident**, P1, kill chain credential access → initial access → persistence → privilege escalation.
5. Copilot: collect + 5 tool steps → verified report (24 refs) → proposals: block IP, disable `deploy` and `svc_backup`, isolate `pay-db-01` (needs 2 approvals).

## Measured

| | |
|---|---|
| Pipeline | 7,833 events/s max; p50 0.71 s / p95 1.23 s latency at PayRah's average rate |
| Detection | 3/3 attacks, 11/11 ATT&CK stages, 0 false positives/day in the analyst queue |
| Triage | 145.6 → 2.7 alerts/day for analysts; 1,019 raw alerts → 3 incidents |
| Copilot | 62-131 s per investigation; 64/65 cited refs valid; 6 injection phrases blocked |

See the day reports: [01](01_security_fundamentals.md) · [02](02_model_comparison.md) · [03](03_phishing_intel_correlation.md) · [04](04_copilot_hunting_playbooks.md) · [05](05_evaluation_adversarial.md).
