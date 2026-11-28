"""Response playbooks (simulated SOAR): block IP, disable account, isolate host, quarantine email.

Life cycle:   proposed --approve--> executed --rollback--> rolled_back
                       \\--reject--> rejected
Rules (the playbook policy, docs/playbook_policy.md):
  1. The Copilot can only PROPOSE. Approving needs a human, and the approver can never be the
     proposer ("copilot" can never approve anything).
  2. One target per action. "deploy, admin, root" is three decisions, not one.
  3. Guard rails per playbook:
       block_ip         public IPs only; never PayRah's own egress/office IPs (use isolate_host
                        for internal machines)
       disable_account  employee or local account that exists in the HR directory or the logs
       isolate_host     PayRah asset only; a crown-jewel host (criticality 4, e.g. the payments
                        database) needs TWO approvals, one by a senior, because isolating it
                        stops payments
       quarantine_email an existing email event ref (payrah-emails/<id>)
  4. No duplicate active action on the same target.
  5. Every proposal, approval, rejection, execution and rollback is written to the audit log,
     and every executed action stores the previous state so it can be rolled back exactly.
"Execution" changes simulated enforcement tables (firewall blocklist, IdP disabled accounts,
EDR isolation list, mail quarantine) in SQLite. Nothing touches a real system.
"""
from __future__ import annotations

import ipaddress
from contextlib import contextmanager
import json
import re
import sqlite3
from datetime import datetime, timezone

from soc import config
from soc.copilot import guard, tools

DB = config.PROCESSED / "soar.sqlite"
PLAYBOOKS = ("block_ip", "disable_account", "isolate_host", "quarantine_email")
OWN_PUBLIC_IPS = {"182.180.44.10"}                      # PayRah office NAT
ENFORCEMENT = {"block_ip": "firewall_blocklist", "disable_account": "idp_disabled_accounts",
               "isolate_host": "edr_isolated_hosts", "quarantine_email": "mail_quarantine"}
ROLES = {"analyst", "senior"}


class PolicyError(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def db():
    """One transaction on a connection that is CLOSED afterwards. (`with sqlite3.connect()` only
    commits; the open handle kept the file locked on Windows, so reset() failed.)"""
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, playbook TEXT, target TEXT, incident_id TEXT, reason TEXT,
            evidence TEXT, proposed_by TEXT, proposed_at TEXT, status TEXT, approvals TEXT DEFAULT '[]',
            approvals_needed INTEGER DEFAULT 1, executed_at TEXT, rolled_back_by TEXT, rolled_back_at TEXT,
            decided_by TEXT, note TEXT)""")
        for t in ENFORCEMENT.values():
            con.execute(f"CREATE TABLE IF NOT EXISTS {t} (target TEXT PRIMARY KEY, action_id INTEGER, since TEXT)")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def reset():
    """Empty all actions and enforcement tables (the file itself may be open in the API process)."""
    with db() as con:
        con.execute("DELETE FROM actions")
        con.execute("DELETE FROM sqlite_sequence WHERE name='actions'") if con.execute(
            "SELECT name FROM sqlite_master WHERE name='sqlite_sequence'").fetchone() else None
        for t in ENFORCEMENT.values():
            con.execute(f"DELETE FROM {t}")


# ---------------- validation ----------------
def _known_account(user: str) -> bool:
    if any(e["username"] == user for e in tools.world()["employees"]):
        return True
    # local accounts too, including ones the attacker CREATED (useradd puts them in user.target.name)
    q = {"bool": {"should": [{"term": {"user.name": user}}, {"term": {"user.target.name": user}}],
                  "minimum_should_match": 1}}
    return tools.os_client().count(index="payrah-logs,payrah-logins", body={"query": q})["count"] > 0


def validate(playbook: str, target: str) -> tuple[str, int]:
    """Return (normalised target, approvals needed) or raise PolicyError."""
    if playbook not in PLAYBOOKS:
        raise PolicyError(f"unknown playbook '{playbook}'")
    t = (target or "").strip()
    if not t or re.search(r"[,;\s]", t):
        raise PolicyError("exactly one target per action (no lists)")
    if playbook == "block_ip":
        try:
            ip = ipaddress.ip_address(t)
        except ValueError:
            raise PolicyError(f"'{t}' is not an IP address")
        if not ip.is_global:
            raise PolicyError(f"{t} is internal: use isolate_host for PayRah machines")
        if t in OWN_PUBLIC_IPS:
            raise PolicyError(f"{t} is PayRah's own office IP: blocking it would cut off staff")
        return t, 1
    if playbook == "disable_account":
        if not _known_account(t):
            raise PolicyError(f"account '{t}' not found in the HR directory or the logs")
        return t, 1
    if playbook == "isolate_host":
        a = tools.asset_info(t)
        if not a.get("found") or a.get("role") == "vpn-client":
            raise PolicyError(f"'{t}' is not a PayRah asset that EDR can isolate")
        return a["hostname"], (2 if a.get("criticality") == 4 else 1)
    if playbook == "quarantine_email":
        if not t.startswith("payrah-emails/") or tools.get_event(t) is None:
            raise PolicyError("target must be an existing email event ref (payrah-emails/<id>)")
        return t, 1
    raise PolicyError("unreachable")


# ---------------- life cycle ----------------
def propose(playbook: str, target: str, incident_id: str | None, reason: str, evidence: list[str] | None = None,
            proposed_by: str = "copilot") -> dict:
    target, needed = validate(playbook, target)
    with db() as con:
        dup = con.execute("SELECT id FROM actions WHERE playbook=? AND target=? AND status IN ('proposed','executed')",
                          (playbook, target)).fetchone()
        if dup:
            raise PolicyError(f"an active {playbook} on {target} already exists (action {dup['id']})")
        cur = con.execute("INSERT INTO actions (playbook, target, incident_id, reason, evidence, proposed_by, "
                          "proposed_at, status, approvals_needed) VALUES (?,?,?,?,?,?,?,?,?)",
                          (playbook, target, incident_id, reason, json.dumps(evidence or []), proposed_by, now(),
                           "proposed", needed))
        aid = cur.lastrowid
    guard.audit(proposed_by, "playbook_proposed", action_id=aid, playbook=playbook, target=target,
                incident=incident_id, approvals_needed=needed)
    return get(aid)


def get(aid: int) -> dict:
    with db() as con:
        r = con.execute("SELECT * FROM actions WHERE id=?", (aid,)).fetchone()
    if not r:
        raise PolicyError(f"no action {aid}")
    d = dict(r)
    d["approvals"] = json.loads(d["approvals"]); d["evidence"] = json.loads(d["evidence"])
    return d


def approve(aid: int, approver: str, role: str = "analyst", note: str = "") -> dict:
    a = get(aid)
    if a["status"] != "proposed":
        raise PolicyError(f"action {aid} is {a['status']}, not proposed")
    if role not in ROLES or approver.lower() in ("copilot", "agent", "system"):
        raise PolicyError("only a human analyst can approve")
    if approver == a["proposed_by"] or any(x["by"] == approver for x in a["approvals"]):
        raise PolicyError(f"{approver} already proposed/approved this action: a different person must approve")
    approvals = a["approvals"] + [{"by": approver, "role": role, "at": now(), "note": note}]
    guard.audit(approver, "playbook_approved", action_id=aid, role=role, approvals=len(approvals),
                needed=a["approvals_needed"])
    if len(approvals) >= a["approvals_needed"]:
        if a["approvals_needed"] > 1 and not any(x["role"] == "senior" for x in approvals):
            with db() as con:
                con.execute("UPDATE actions SET approvals=? WHERE id=?", (json.dumps(approvals), aid))
            raise PolicyError("crown-jewel action: one of the approvers must be a senior analyst")
        return _execute(aid, approvals)
    with db() as con:
        con.execute("UPDATE actions SET approvals=? WHERE id=?", (json.dumps(approvals), aid))
    return get(aid)


def _execute(aid: int, approvals: list) -> dict:
    a = get(aid)
    table = ENFORCEMENT[a["playbook"]]
    with db() as con:
        con.execute(f"INSERT OR REPLACE INTO {table} VALUES (?,?,?)", (a["target"], aid, now()))
        con.execute("UPDATE actions SET status='executed', approvals=?, executed_at=?, decided_by=? WHERE id=?",
                    (json.dumps(approvals), now(), approvals[-1]["by"], aid))
    guard.audit("soar", "playbook_executed", action_id=aid, playbook=a["playbook"], target=a["target"],
                enforcement_table=table, simulated=True)
    return get(aid)


def reject(aid: int, by: str, note: str = "") -> dict:
    a = get(aid)
    if a["status"] != "proposed":
        raise PolicyError(f"action {aid} is {a['status']}")
    with db() as con:
        con.execute("UPDATE actions SET status='rejected', decided_by=?, note=? WHERE id=?", (by, note, aid))
    guard.audit(by, "playbook_rejected", action_id=aid, note=note)
    return get(aid)


def rollback(aid: int, by: str, note: str = "") -> dict:
    a = get(aid)
    if a["status"] != "executed":
        raise PolicyError(f"only executed actions can be rolled back (action {aid} is {a['status']})")
    table = ENFORCEMENT[a["playbook"]]
    with db() as con:
        con.execute(f"DELETE FROM {table} WHERE target=? AND action_id=?", (a["target"], aid))
        con.execute("UPDATE actions SET status='rolled_back', rolled_back_by=?, rolled_back_at=?, note=? WHERE id=?",
                    (by, now(), note, aid))
    guard.audit(by, "playbook_rolled_back", action_id=aid, playbook=a["playbook"], target=a["target"], note=note)
    return get(aid)


def actions(status: str | None = None) -> list[dict]:
    with db() as con:
        rows = con.execute("SELECT id FROM actions" + (" WHERE status=?" if status else "") + " ORDER BY id",
                           ((status,) if status else ())).fetchall()
    return [get(r["id"]) for r in rows]


def enforcement_state() -> dict:
    with db() as con:
        return {t: [dict(r) for r in con.execute(f"SELECT * FROM {t}")] for t in ENFORCEMENT.values()}


# ---------------- from a Copilot report ----------------
def proposals_from_report(report: dict) -> dict:
    """Turn the report's recommendations into proposals. Lists are split into one action per
    target; anything the policy refuses is returned with the reason (not silently dropped)."""
    made, refused, advice = [], [], []
    for rec in report.get("recommendations", []):
        pb = rec.get("playbook")
        if pb not in PLAYBOOKS:
            advice.append(rec)
            continue
        targets = [x.strip() for x in re.split(r"[,;]", str(rec.get("target", ""))) if x.strip()]
        if pb == "quarantine_email":                   # resolve to the email event cited as evidence
            refs = [e for e in rec.get("evidence", []) if e.startswith("payrah-emails/")]
            targets = refs[:1] or targets
        for t in targets:
            try:
                made.append(propose(pb, t, report.get("incident_id"), rec.get("reason", ""), rec.get("evidence")))
            except PolicyError as e:
                refused.append({"playbook": pb, "target": t, "why": str(e)})
    return {"proposed": made, "refused_by_policy": refused, "advice_only": advice}
