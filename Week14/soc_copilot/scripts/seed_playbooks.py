"""Seed the playbook proposals from the saved Copilot investigations, only if there are none yet.

The SOAR database (data/processed/soar.sqlite) is local state and not in git, so a fresh deployment
(e.g. a new codespace) would show an empty Playbooks page. This rebuilds the proposals exactly as an
investigation run would (same policy checks). Safe to run on every start: it does nothing when any
action already exists, so decisions made in the app are never overwritten.

    python scripts/seed_playbooks.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from soc import config  # noqa: E402
from soc.copilot import playbooks  # noqa: E402

if playbooks.actions():
    print(f"playbooks: {len(playbooks.actions())} action(s) already exist, nothing seeded")
    sys.exit(0)
for p in sorted((config.PROCESSED / "investigations").glob("INC-*.json")):
    rep = json.loads(p.read_text(encoding="utf-8"))
    r = playbooks.proposals_from_report(rep)
    print(f"{p.stem}: proposed {len(r['proposed'])}, refused by policy {len(r['refused_by_policy'])}")
