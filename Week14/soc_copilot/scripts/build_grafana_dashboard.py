"""Builds grafana/dashboards/payrah-soc.json (provisioned into Grafana by docker compose)."""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "grafana" / "dashboards" / "payrah-soc.json"


def ds(uid):
    return {"type": "elasticsearch", "uid": uid}


def target(uid, query="*", metric=None, terms=None, size=10, hist=None):
    bucket = []
    if terms:
        bucket.append({"id": "3", "type": "terms", "field": terms,
                       "settings": {"size": str(size), "order": "desc", "orderBy": "_count", "min_doc_count": "1"}})
    if hist:
        bucket.append({"id": "2", "type": "date_histogram", "field": hist,
                       "settings": {"interval": "auto", "min_doc_count": "0"}})
    return {"refId": "A", "datasource": ds(uid), "query": query, "alias": "",
            "metrics": [metric or {"id": "1", "type": "count"}], "bucketAggs": bucket,
            "timeField": hist or "@timestamp"}


def panel(pid, title, ptype, x, y, w, h, targets, desc="", extra=None):
    p = {"id": pid, "title": title, "type": ptype, "description": desc,
         "gridPos": {"x": x, "y": y, "w": w, "h": h}, "datasource": targets[0]["datasource"], "targets": targets,
         "options": {}, "fieldConfig": {"defaults": {}, "overrides": []}}
    if extra:
        p.update(extra)
    return p


panels = [
    panel(1, "Live ingest: events per minute (by ingest time)", "timeseries", 0, 0, 12, 8,
          [target("payrah-ingest", terms="event.dataset", size=4, hist="event.ingested")],
          "Kafka -> consumer -> OpenSearch throughput. Moves while a replay is streaming."),
    panel(2, "Analyst-queue alerts", "stat", 12, 0, 4, 4, [target("payrah-alerts", "queue:analyst")]),
    panel(3, "Critical alerts", "stat", 16, 0, 4, 4, [target("payrah-alerts", "severity:critical")],
          extra={"fieldConfig": {"defaults": {"color": {"mode": "fixed", "fixedColor": "red"}}, "overrides": []}}),
    panel(4, "Digest (low) alerts", "stat", 20, 0, 4, 4, [target("payrah-alerts", "queue:digest")]),
    panel(5, "Top alert rules", "bargauge", 12, 4, 12, 4, [target("payrah-alerts", terms="rule", size=8)],
          extra={"options": {"orientation": "horizontal", "displayMode": "basic"}}),
    panel(6, "Security events per hour (event time)", "timeseries", 0, 8, 12, 8,
          [target("payrah-events", terms="event.dataset", size=4, hist="@timestamp")]),
    panel(7, "Alerts by severity", "timeseries", 12, 8, 12, 8,
          [target("payrah-alerts", terms="severity", size=4, hist="@timestamp")],
          extra={"fieldConfig": {"defaults": {"custom": {"drawStyle": "bars", "stacking": {"mode": "normal"}}},
                                 "overrides": []}}),
    panel(8, "Failed logins by source country", "bargauge", 0, 16, 8, 8,
          [target("payrah-events", "event.outcome:failure AND event.category:authentication",
                  terms="source.geo.country_iso_code", size=8)],
          extra={"options": {"orientation": "horizontal", "displayMode": "gradient"}}),
    panel(9, "Outbound bytes per hour", "timeseries", 8, 16, 8, 8,
          [target("payrah-events", "event.dataset:payrah.flows AND NOT destination.ip:\"10.0.0.0/8\"",
                  metric={"id": "1", "type": "sum", "field": "source.bytes"}, hist="@timestamp")],
          "Exfiltration shows up as spikes."),
    panel(10, "Drift: PSI per feature (> 0.2 = drift)", "timeseries", 16, 16, 8, 8,
          [target("payrah-drift", metric={"id": "1", "type": "max", "field": "psi"}, terms="feature", size=10,
                  hist="@timestamp")],
          "soc.monitoring.drift writes one PSI per feature per day.",
          extra={"fieldConfig": {"defaults": {"thresholds": {"mode": "absolute", "steps": [
              {"color": "green", "value": None}, {"color": "orange", "value": 0.1}, {"color": "red", "value": 0.2}]},
              "custom": {"thresholdsStyle": {"mode": "line"}}}, "overrides": []}}),
]
dash = {"uid": "payrah-soc", "title": "PayRah SOC Copilot", "tags": ["payrah", "soc"], "timezone": "Asia/Karachi",
        "schemaVersion": 39, "version": 1, "refresh": "10s",
        "time": {"from": "2026-11-18T00:00:00.000Z", "to": "now"}, "panels": panels}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(dash, indent=2))
print("written", OUT)
