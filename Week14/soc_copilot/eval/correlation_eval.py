"""Alerts -> incidents evaluation against the simulator's ground truth.

For each simulated attack:
  * how many incidents hold its analyst-queue alerts (goal: exactly 1)
  * completeness: share of its queue alerts inside that one incident (goal: 100%)
For each incident:
  * purity: share of its alerts that belong to its majority attack (goal: 100%)
Plus the compression: raw rule alerts -> scored queue alerts -> incidents.

    python -m eval.correlation_eval
"""
from __future__ import annotations

import json
from collections import Counter

import pandas as pd
from opensearchpy import OpenSearch, helpers

from soc import config
from soc.detection.scoring import attack_of


def evaluate(os_: OpenSearch | None = None) -> dict:
    os_ = os_ or OpenSearch(config.OPENSEARCH_URL, timeout=60)
    gt = json.loads((config.REPLAY / "ground_truth.json").read_text())
    alerts = {h["_id"]: h["_source"] for h in helpers.scan(os_, index="payrah-alerts")}
    incidents = [h["_source"] for h in helpers.scan(os_, index="payrah-incidents")]
    truth = {i: attack_of(a, gt) for i, a in alerts.items()}
    queue = {i for i, a in alerts.items() if a.get("queue") == "analyst"}

    per_attack = {}
    for g in gt:
        mine = {i for i in queue if truth[i] == g["id"]}
        holding = [inc for inc in incidents if mine & set(inc["alert_ids"])]
        best = max(holding, key=lambda inc: len(mine & set(inc["alert_ids"])), default=None)
        per_attack[g["id"]] = {
            "name": g["name"], "queue_alerts": len(mine), "incidents": len(holding),
            "incident_id": best["incident_id"] if best else None,
            "completeness": round(len(mine & set(best["alert_ids"])) / len(mine), 3) if best and mine else 0.0,
            "priority": best["priority"] if best else None,
            "became_one_incident": len(holding) == 1 and best is not None
                                   and mine <= set(best["alert_ids"]),
        }
    per_incident = []
    for inc in incidents:
        labels = Counter(truth[i] or "benign" for i in inc["alert_ids"])
        top, n = labels.most_common(1)[0]
        per_incident.append({"incident_id": inc["incident_id"], "priority": inc["priority"],
                             "n_alerts": inc["n_alerts"], "majority": top,
                             "purity": round(n / inc["n_alerts"], 3), "labels": dict(labels)})
    sigma = sum(1 for _ in open(config.PROCESSED / "sigma_alerts.jsonl"))
    res = {
        "compression": {"raw_rule_alerts_7d": sigma, "scored_alerts_7d": len(alerts),
                        "analyst_queue_alerts_7d": len(queue), "incidents_7d": len(incidents),
                        "queue_alerts_per_incident": round(len(queue) / max(len(incidents), 1), 1),
                        "raw_alerts_per_incident": round(sigma / max(len(incidents), 1), 1)},
        "per_attack": per_attack,
        "per_incident": per_incident,
        "all_attacks_one_incident": all(v["became_one_incident"] for v in per_attack.values()),
        "all_incidents_pure": all(p["purity"] == 1.0 for p in per_incident),
    }
    return res


def main():
    res = evaluate()
    (config.PROCESSED / "correlation_eval.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res["compression"], indent=2))
    print(pd.DataFrame(res["per_attack"]).T.to_string())
    print(pd.DataFrame(res["per_incident"]).to_string(index=False))
    print("all attacks -> 1 incident:", res["all_attacks_one_incident"], "| all incidents pure:",
          res["all_incidents_pure"])


if __name__ == "__main__":
    main()
