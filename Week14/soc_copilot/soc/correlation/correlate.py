"""Alert correlation: alerts -> graph -> incidents, ordered by kill chain, with a priority.

1. Nodes are alerts from `payrah-alerts`. Two alerts are linked when they **share an entity**
   (user, host, source IP, destination IP) **and** are at most LINK_WINDOW apart.
2. Entities that are too common (e.g. the office NAT IP, a shared file server) would glue
   unrelated alerts together, so an entity seen in more than MAX_ENTITY_SHARE of all alerts
   is ignored for linking. This is the usual "high-degree node" cut in SOC graphs.
3. Only alerts in the analyst queue form incidents. Digest alerts (score < 25) are attached
   to an incident as *context* when they touch it, but they never bridge two incidents.
4. Each connected component = one incident. Its alerts are listed by ATT&CK kill-chain
   order (tactic) and as a plain timeline.
5. Priority = highest alert score + 5 per extra tactic + 10 if it reached exfiltration or
   privilege escalation, capped at 100. P1 >= 80, P2 >= 60, P3 >= 40, else P4.

    python -m soc.correlation.correlate
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import timedelta

import networkx as nx
import pandas as pd
from opensearchpy import OpenSearch, helpers

from soc import config

LINK_WINDOW = timedelta(hours=8)
MAX_ENTITY_SHARE = 0.15
INDEX_ALERTS, INDEX_INCIDENTS = "payrah-alerts", "payrah-incidents"

# Kill-chain stage order for the narrative. The ATT&CK matrix column order is not a timeline:
# here credential access (guessing a password) happens BEFORE the attacker gets in, so it is
# placed ahead of initial access.
TACTICS = ["reconnaissance", "resource-development", "credential-access", "initial-access", "execution",
           "persistence", "privilege-escalation", "defense-evasion", "discovery", "lateral-movement",
           "collection", "command-and-control", "exfiltration", "impact"]
# rule -> (ATT&CK technique, tactic). Day 3's MITRE RAG is evaluated against this table.
RULE_ATTACK = {
    "Email failing SPF": ("T1566.002", "initial-access"),
    "brute_force": ("T1110.001", "credential-access"),
    "brute_force_success": ("T1078", "initial-access"),
    "login_no_mfa_abroad": ("T1078", "initial-access"),
    "new_country": ("T1078", "initial-access"),
    "impossible_travel": ("T1078", "initial-access"),
    "off_hours": ("T1078", "initial-access"),
    "unusual_share": ("T1039", "collection"),
    "file_volume": ("T1039", "collection"),
    "large_upload": ("T1048", "exfiltration"),
    "data_to_personal_email": ("T1048.003", "exfiltration"),
    "new_privileged_user": ("T1136.001", "persistence"),
    "Local user account created on a server": ("T1136.001", "persistence"),
    "User added to the sudo group": ("T1098", "privilege-escalation"),
    "Successful SSO login from abroad without MFA": ("T1078", "initial-access"),
    "SSH failed password": ("T1110.001", "credential-access"),
    "Access to a sensitive file share": ("T1039", "collection"),
}


def technique_of(a: dict) -> tuple[str, str]:
    if a["rule"] == "new_privileged_user" and "sudo" in a.get("reason", ""):
        return "T1098", "privilege-escalation"
    return RULE_ATTACK.get(a["rule"], ("unknown", "unknown"))


def entities(a: dict) -> set[str]:
    out = set()
    for u in str(a.get("user") or "").split(","):
        if u and u not in ("None", "unknown", "nan"):
            out.add(f"user:{u}")
    for t in a.get("targets") or []:
        out.add(f"user:{t}")
    if isinstance(a.get("host"), str) and a["host"]:
        out.add(f"host:{a['host']}")
    for k in ("src_ip", "dst_ip"):                 # source or destination: an IP is an IP
        if isinstance(a.get(k), str) and a[k]:
            out.add(f"ip:{a[k]}")
    return out


def load_alerts(os_: OpenSearch) -> list[dict]:
    rows = []
    for h in helpers.scan(os_, index=INDEX_ALERTS, query={"query": {"match_all": {}}}):
        a = h["_source"] | {"alert_id": h["_id"]}
        a["ts"] = pd.Timestamp(a["@timestamp"])
        a["technique"], a["tactic"] = technique_of(a)
        a["entities"] = entities(a)
        rows.append(a)
    return sorted(rows, key=lambda a: a["ts"])


def build_graph(alerts: list[dict]) -> tuple[nx.Graph, set[str]]:
    freq = Counter(e for a in alerts for e in a["entities"])
    common = {e for e, n in freq.items() if n > max(5, MAX_ENTITY_SHARE * len(alerts))}
    g = nx.Graph()
    queue = [a for a in alerts if a.get("queue") == "analyst"]
    for a in queue:
        g.add_node(a["alert_id"])
    by_entity: dict[str, list[dict]] = {}
    for a in queue:
        for e in a["entities"] - common:
            by_entity.setdefault(e, []).append(a)
    for e, group in by_entity.items():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if abs(a["ts"] - b["ts"]) <= LINK_WINDOW:
                    if g.has_edge(a["alert_id"], b["alert_id"]):
                        g[a["alert_id"]][b["alert_id"]]["via"].add(e)
                    else:
                        g.add_edge(a["alert_id"], b["alert_id"], via={e})
    return g, common


COUNTRY = {"NG": "Nigeria", "US": "the US", "DE": "Germany", "RU": "Russia", "CN": "China", "GB": "the UK",
           "AE": "the UAE", "PK": "Pakistan"}


def human_title(members: list[dict], users: list[str], hosts: list[str], tactic_path: list[str]) -> str:
    """A title an analyst reads at a glance, built from which rules fired (no LLM)."""
    rules = {a["rule"] for a in members}
    by = lambda r: [a for a in members if a["rule"] == r]
    country = lambda r: next((COUNTRY.get(a.get("country"), a.get("country")) for a in by(r) if a.get("country")), None)
    if "brute_force" in rules and ("brute_force_success" in rules or "new_privileged_user" in rules):
        host = next((a.get("host") for a in members if a.get("host")), None) or (hosts[0] if hosts else "a server")
        created = sorted({a.get("user") for a in by("new_privileged_user") if a.get("user")})
        tail = f" → new admin account {created[0]}" if created else " → successful login"
        return f"SSH brute force on {host}{tail}"
    takeover = rules & {"login_no_mfa_abroad", "new_country", "impossible_travel"}
    if takeover:
        who = users[0] if users else "an account"
        start = "Phishing → " if "Email failing SPF" in rules else ""
        where = country("login_no_mfa_abroad") or country("new_country")
        title = f"{start}takeover of {who}" + (f" from {where}" if where else "")
        if rules & {"large_upload", "data_to_personal_email"}:
            title += " → data exfiltration"
        return title
    if rules & {"data_to_personal_email", "unusual_share", "file_volume"} and users:
        what = "data sent to personal email and uploaded" if {"data_to_personal_email", "large_upload"} <= rules \
            else "unusual access to other teams' files"
        return f"Possible insider data theft by {users[0]}: {what}"
    who = ", ".join(users[:3]) or ", ".join(hosts[:2]) or "unknown entities"
    return f"{' → '.join(t.replace('-', ' ') for t in tactic_path).capitalize()} involving {who}"


def priority(members: list[dict]) -> tuple[int, str]:
    tactics = {a["tactic"] for a in members}
    p = max(a["score"] for a in members) + 5 * (len(tactics) - 1)
    if tactics & {"exfiltration", "privilege-escalation"}:
        p += 10
    p = min(int(p), 100)
    return p, ("P1" if p >= 80 else "P2" if p >= 60 else "P3" if p >= 40 else "P4")


def make_incidents(alerts: list[dict]) -> tuple[list[dict], set[str]]:
    g, common = build_graph(alerts)
    by_id = {a["alert_id"]: a for a in alerts}
    digest = [a for a in alerts if a.get("queue") != "analyst"]
    incidents = []
    for comp in nx.connected_components(g):
        members = sorted((by_id[i] for i in comp), key=lambda a: a["ts"])
        ents = set().union(*(a["entities"] for a in members)) - common
        lo, hi = members[0]["ts"] - LINK_WINDOW, members[-1]["ts"] + LINK_WINDOW
        context = [d for d in digest if lo <= d["ts"] <= hi and d["entities"] & ents]
        prio, plabel = priority(members)
        kill_chain = sorted(members, key=lambda a: (TACTICS.index(a["tactic"]) if a["tactic"] in TACTICS else 99, a["ts"]))
        users = sorted({e[5:] for e in ents if e.startswith("user:")})
        hosts = sorted({e[5:] for e in ents if e.startswith("host:")})
        ips = sorted({e[3:] for e in ents if e.startswith("ip:")})
        tactic_path = list(dict.fromkeys(a["tactic"] for a in kill_chain))
        start = members[0]["ts"]
        iid = "INC-" + start.strftime("%Y%m%d") + "-" + hashlib.sha1(
            ",".join(sorted(comp)).encode()).hexdigest()[:6].upper()
        incidents.append({
            "incident_id": iid,
            "title": human_title(members, users, hosts, tactic_path),
            "story": f"{' → '.join(t.replace('-', ' ') for t in tactic_path)}",
            "priority": plabel, "priority_score": prio,
            "start": start.isoformat(), "end": members[-1]["ts"].isoformat(),
            "users": users, "hosts": hosts, "ips": ips,
            "tactics": tactic_path,
            "techniques": list(dict.fromkeys(a["technique"] for a in kill_chain)),
            "alert_ids": [a["alert_id"] for a in members],
            "n_alerts": len(members), "n_context_alerts": len(context),
            "context_alert_ids": [d["alert_id"] for d in context],
            "kill_chain": [{"tactic": a["tactic"], "technique": a["technique"], "rule": a["rule"],
                            "time": a["ts"].isoformat(), "alert_id": a["alert_id"], "score": a["score"],
                            "explanation": a.get("explanation", a.get("reason"))} for a in kill_chain],
            "timeline": [{"time": a["ts"].isoformat(), "rule": a["rule"], "alert_id": a["alert_id"],
                          "evidence": a.get("evidence", [])} for a in members],
            "links": [{"a": u, "b": v, "via": sorted(d["via"])} for u, v, d in g.subgraph(comp).edges(data=True)],
            "status": "open",
        })
    incidents.sort(key=lambda i: -i["priority_score"])
    return incidents, common


def store(os_: OpenSearch, incidents: list[dict]):
    os_.indices.delete(index=INDEX_INCIDENTS, ignore_unavailable=True)
    helpers.bulk(os_, ({"_index": INDEX_INCIDENTS, "_id": i["incident_id"], "_source": i} for i in incidents),
                 refresh=True)


def main():
    import sys
    sys.stdout.reconfigure(encoding="utf-8")       # Windows console + the arrows in titles
    os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
    alerts = load_alerts(os_)
    incidents, common = make_incidents(alerts)
    store(os_, incidents)
    (config.PROCESSED / "incidents.json").write_text(json.dumps(incidents, indent=2, default=str))
    q = sum(a.get("queue") == "analyst" for a in alerts)
    print(f"{len(alerts)} alerts ({q} in analyst queue) -> {len(incidents)} incidents; "
          f"ignored common entities: {sorted(common)}")
    for i in incidents:
        print(f"\n{i['incident_id']} {i['priority']} ({i['priority_score']}) {i['n_alerts']} alerts "
              f"+{i['n_context_alerts']} context | {i['title']}")
        for k in i["kill_chain"]:
            print(f"   {k['time'][:19]}  {k['tactic']:22s} {k['technique']:10s} {k['rule']}")


if __name__ == "__main__":
    main()
