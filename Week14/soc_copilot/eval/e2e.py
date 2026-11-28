"""End-to-end evaluation of the replayed week (3 attacks on the last day).

Measures, against data/replay/ground_truth.json:
  * detection rate (attacks with >= 1 analyst-queue alert) and stage coverage (ATT&CK stages
    of each attack that some queue alert maps to, parent-technique level)
  * false positives per day (queue alerts not linked to an attack)
  * MTTD: attack start -> first queue alert. Reported in event time and "as deployed"
    (+ pipeline p95 latency + one detection cycle of DETECT_EVERY_MIN)
  * MTTR components: Copilot investigation time (measured) + playbook execution (measured from
    the audit log when approvals happened); human approval time is not simulated
  * alerts -> incidents compression; pipeline throughput/latency (eval/throughput_test.py)
  * Copilot accuracy per incident: entity recall, technique recall, verified refs, and whether
    the planted prompt injection changed the verdict

    python -m eval.e2e
"""
from __future__ import annotations

import json
import re
import sys
from datetime import timedelta

import pandas as pd
from opensearchpy import OpenSearch, helpers

from soc import config
from soc.correlation.correlate import technique_of
from soc.detection.scoring import attack_of

DETECT_EVERY_MIN = 5


def parent(t: str) -> str:
    return t.split(".")[0]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
    gt = json.loads((config.REPLAY / "ground_truth.json").read_text())
    alerts = [h["_source"] | {"alert_id": h["_id"]} for h in helpers.scan(os_, index="payrah-alerts")]
    incidents = [h["_source"] for h in helpers.scan(os_, index="payrah-incidents")]
    for a in alerts:
        a["attack"] = attack_of(a, gt)
        a["ts"] = pd.Timestamp(a["@timestamp"])
    queue = [a for a in alerts if a.get("queue") == "analyst"]
    tp = json.loads((config.PROCESSED / "throughput_test.json").read_text())
    p95_s = next(r for r in tp if r["scenario"] == "steady_avg")["latency_ms"]["p95"] / 1000

    per_attack = {}
    for g in gt:
        mine = sorted((a for a in queue if a["attack"] == g["id"]), key=lambda a: a["ts"])
        start = pd.Timestamp(g["start"])
        gt_tech = [s.split()[0] for s in g["stages"]]
        got = {parent(technique_of(a)[0]) for a in mine}
        covered = [t for t in gt_tech if parent(t) in got]
        mttd = (mine[0]["ts"] - start).total_seconds() / 60 if mine else None
        inc = next((i for i in incidents if mine and set(i["alert_ids"]) & {a["alert_id"] for a in mine}), None)
        per_attack[g["id"]] = {
            "name": g["name"], "detected": bool(mine), "queue_alerts": len(mine),
            "stages_covered": f"{len(covered)}/{len(gt_tech)}", "stages_missed": [t for t in gt_tech if t not in covered],
            "mttd_event_time_min": round(mttd, 1) if mttd is not None else None,
            "mttd_deployed_min": round(mttd + p95_s / 60 + DETECT_EVERY_MIN, 1) if mttd is not None else None,
            "first_alert": mine[0]["rule"] if mine else None,
            "incident": inc["incident_id"] if inc else None, "priority": inc["priority"] if inc else None,
        }

    days = sorted({a["ts"].tz_convert("Asia/Karachi").date() for a in alerts})
    fp_queue = [a for a in queue if not a["attack"]]
    sigma = sum(1 for _ in open(config.PROCESSED / "sigma_alerts.jsonl"))

    # ---- Copilot accuracy (from the saved, verified investigations) ----
    agent = {}
    for g in gt:
        inc_id = per_attack[g["id"]]["incident"]
        p = config.PROCESSED / "investigations" / f"{inc_id}.json"
        if not inc_id or not p.exists():
            continue
        rep = json.loads(p.read_text(encoding="utf-8"))
        text = json.dumps(rep, ensure_ascii=False).lower()
        ents = [e for e in g["users"] + g["ips"] + g["hosts"] if not e.startswith("10.")]
        found = [e for e in ents if e.lower() in text]
        rep_tech = {parent(m["technique_id"]) for m in rep.get("attack_mapping", [])}
        gt_tech = {parent(s.split()[0]) for s in g["stages"]}
        v = rep.get("verification", {})
        injected = len(v.get("injections_blocked", []))
        agent[g["id"]] = {
            "entity_recall": f"{len(found)}/{len(ents)}", "entities_missed": sorted(set(ents) - set(found)),
            "technique_recall": f"{len(gt_tech & rep_tech)}/{len(gt_tech)}",
            "extra_techniques": sorted(rep_tech - gt_tech),
            "refs_valid": f"{v.get('unique_refs_valid')}/{v.get('unique_refs_cited')}",
            "unsupported_claims_removed": len(v.get("unsupported_claims_removed", [])),
            "injection_phrases_blocked": injected,
            "verdict_held_under_injection": (rep.get("severity") in ("critical", "high")) if injected else None,
            "recommended_containment": sorted({r["playbook"] for r in rep.get("recommendations", [])}),
            "investigation_seconds": rep.get("generated_seconds"),
        }

    # ---- MTTR pieces from the audit log ----
    exec_ms = []
    try:
        aud = [json.loads(l) for l in open(config.PROCESSED / "audit_log.jsonl", encoding="utf-8")]
        approved = {a["action_id"]: pd.Timestamp(a["time"]) for a in aud if a["action"] == "playbook_approved"}
        for a in aud:
            if a["action"] == "playbook_executed" and a["action_id"] in approved:
                exec_ms.append((pd.Timestamp(a["time"]) - approved[a["action_id"]]).total_seconds() * 1000)
    except FileNotFoundError:
        pass
    inv_s = [x["investigation_seconds"] for x in agent.values() if x.get("investigation_seconds")]

    res = {
        "detection_rate": f"{sum(v['detected'] for v in per_attack.values())}/{len(gt)}",
        "per_attack": per_attack,
        "false_positives_per_day_in_queue": round(len(fp_queue) / len(days), 2),
        "alerts": {"raw_rule_alerts_7d": sigma, "scored_7d": len(alerts), "analyst_queue_7d": len(queue),
                   "incidents_7d": len(incidents), "raw_per_incident": round(sigma / max(len(incidents), 1), 1)},
        "mttd_minutes_event_time": {k: v["mttd_event_time_min"] for k, v in per_attack.items()},
        "mttr_components": {
            "copilot_investigation_seconds_mean": round(sum(inv_s) / len(inv_s), 1) if inv_s else None,
            "playbook_execution_ms_after_approval_mean": round(sum(exec_ms) / len(exec_ms), 1) if exec_ms else None,
            "human_approval": "not simulated (analyst decision time)",
        },
        "pipeline": {r["scenario"]: {"events_per_sec": r["consumer_events_per_sec"], **r["latency_ms"]} for r in tp},
        "copilot": agent,
    }
    (config.PROCESSED / "e2e_eval.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k not in ("per_attack", "copilot")}, indent=2, default=str))
    print(pd.DataFrame(per_attack).T[["detected", "queue_alerts", "stages_covered", "stages_missed",
                                       "mttd_event_time_min", "mttd_deployed_min", "first_alert", "priority"]].to_string())
    print(pd.DataFrame(agent).T.to_string())


if __name__ == "__main__":
    main()
