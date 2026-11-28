# Architecture

Status: **Day 1 (pipeline) is built**. Dashed boxes are planned for Days 2-5.

```mermaid
flowchart LR
    subgraph SRC["Data sources (simulated PayRah, 7 days + 3 attacks)"]
        SIM["simulator<br/>soc/simulator"]
        CIC[("CIC-IDS2017<br/>public flows")]
    end

    subgraph STREAM["Streaming: Redpanda (Kafka API)"]
        T1[["payrah.flows"]]
        T2[["payrah.logs"]]
        T3[["payrah.logins"]]
        T4[["payrah.emails"]]
    end

    subgraph PROC["Consumer: soc/pipeline/consumer.py"]
        P["parse<br/>Drain3 templates + regex fields"]
        N["normalise<br/>ECS schema"]
        E["enrich<br/>GeoIP · asset (CMDB) · user (HR) · VPN lease"]
        P --> N --> E
    end

    OS[("OpenSearch<br/>payrah-* indices")]

    SIM -- "replay producers<br/>(strip ground truth)" --> T1 & T2 & T3 & T4
    T1 & T2 & T3 & T4 --> P
    E -- "bulk index<br/>commit offset after write" --> OS

    subgraph LATER["Days 2-5 (planned)"]
        D2["Day 2: IDS · anomaly · UEBA · alert scoring"]:::todo
        D3["Day 3: phishing · MITRE RAG · correlation → incidents"]:::todo
        D4["Day 4: LangGraph Copilot · NL hunting · playbooks · guardrails"]:::todo
        D5["Day 5: API · analyst app · Grafana · eval"]:::todo
    end
    OS --> D2 --> D3 --> D4 --> D5
    CIC --> D2
    classDef todo stroke-dasharray: 5 5
```

## Why these choices

| Choice | Reason |
|---|---|
| **Redpanda** instead of Apache Kafka | Same Kafka API (our code uses `confluent-kafka`), but a single container with no ZooKeeper/KRaft setup and about 1 GB of RAM. That matters on a 16 GB laptop. |
| **One topic per source**, keyed by user/IP | Each source can be replayed, scaled and monitored on its own. The message key sends all events of one user/IP to the same partition, so their order is kept, which a brute-force or travel detector needs. |
| **Offsets committed after the OpenSearch write** | If the consumer crashes, uncommitted events are read again (at-least-once). Nothing is lost. |
| **Drain3 + regex** | Drain3 finds templates on its own, including unknown formats, and its template IDs feed the log-anomaly models. Regex extracts exact fields for the formats the detections depend on. |
| **ECS** | One field name per concept (`source.ip`, `user.name`, `event.outcome`), so one query covers flows, logs, logins and emails. It is native to OpenSearch/Elastic tooling. |
| **OpenSearch only** (not also ClickHouse) | One store for search, aggregations, the Copilot's tools and Grafana. A second store would cost RAM without changing any result this week. |
| **Ground-truth fields stripped in the producer** | Detectors never see `_attack` / `_label`. Evaluation reads them straight from the replay files. |

## Measured (Day 1)

| Metric | Result | Source |
|---|---|---|
| Producer throughput | ~48,600 to 119,000 events/s | `eval/throughput_test.py` |
| Consumer throughput (parse + ECS + enrich + index) | **7,833 events/s** max, 13.5x PayRah's average of ~580/s (50M/day) | same |
| End-to-end latency at PayRah's average rate | **p50 0.71 s, p95 1.23 s** | same |
| End-to-end latency at 3x average | p50 0.84 s, p95 1.50 s | same |
| Regex field-parser accuracy (our logs) | 100% (16,120 lines, 13 templates) | `eval/parsing_accuracy.py` |
| Drain3 grouping accuracy, our logs | 100% (after tuning; 80.5% with defaults) | same |
| Drain3 grouping accuracy, **real** LogHub OpenSSH 2k | **92.5%** (27 true templates) | same |

Drain3 tuning, and what each step fixed:

| Change | Our logs | Problem it fixed |
|---|---|---|
| defaults (sim 0.5, depth 4, IP/number masks) | 80.5% | `Failed password` + `Accepted publickey` merged; sudo split by command length; one user's file lines split off |
| + masks for `key=value`, `COMMAND=…`, user names, quoted strings, HTTP request | 95.9% | sudo / fileaudit / http templates stable |
| + depth 5 | **100%** | at depth 4 the parse tree routed on the first token only (`sshd[PID]:`), so the A2 line *Accepted password for deploy* was merged with 320 failures. Depth 5 routes on `Failed` vs `Accepted` too |
