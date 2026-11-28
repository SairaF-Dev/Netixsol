"""One-off: re-link saved Copilot investigations to the (now deterministic) incident ids.

Incident ids used to depend on random OpenSearch alert ids, so they changed on every re-score.
Each saved investigation is matched to the current incident that shares its users, renamed,
and then the playbook proposals and the Word/PDF reports are rebuilt from it.
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from soc import config  # noqa: E402
from soc.copilot import playbooks, tools  # noqa: E402

inv_dir = config.PROCESSED / "investigations"
incidents = [h["_source"] for h in tools.os_client().search(index="payrah-incidents", body={"size": 50})["hits"]["hits"]]
current = {i["incident_id"] for i in incidents}
latest: dict[str, Path] = {}
for p in sorted(inv_dir.glob("INC-*.json"), key=lambda p: p.stat().st_mtime):
    rep = json.loads(p.read_text(encoding="utf-8"))
    text = json.dumps(rep).lower()
    match = max(incidents, key=lambda i: sum(u.lower() in text for u in i["users"] if len(u) > 4))
    latest[match["incident_id"]] = p                      # newest investigation per incident wins
for new_id, p in latest.items():
    rep = json.loads(p.read_text(encoding="utf-8"))
    rep["incident_id"] = new_id
    (inv_dir / f"{new_id}.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{p.stem} -> {new_id}")
for p in inv_dir.glob("INC-*.json"):
    if p.stem not in current:
        p.unlink()
for d in (config.ROOT / "reports").glob("INC-*"):
    if d.name not in current:
        shutil.rmtree(d)
playbooks.reset()
for new_id in latest:
    rep = json.loads((inv_dir / f"{new_id}.json").read_text(encoding="utf-8"))
    r = playbooks.proposals_from_report(rep)
    print(new_id, "proposed", len(r["proposed"]), "refused", len(r["refused_by_policy"]))
