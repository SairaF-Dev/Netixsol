"""Read-only investigation tools for the SOC Copilot.

Least privilege by construction:
  * The model passes *parameters* (user, ip, host, time range, ...), never query DSL.
    The query is built here, on an index allowlist, with a size cap.
  * Nothing in this module can write to OpenSearch.
  * Every result row carries `ref` = "<index>/<_id>": the evidence link a claim must cite.
"""
from __future__ import annotations

import ipaddress
import json
import re
from functools import lru_cache

from opensearchpy import OpenSearch

from soc import config
from soc.intel import ioc as ioc_mod
from soc.intel import mitre

ALLOWED_INDICES = {"logins": "payrah-logins", "logs": "payrah-logs", "flows": "payrah-flows",
                   "emails": "payrah-emails", "alerts": "payrah-alerts", "incidents": "payrah-incidents"}
MAX_ROWS = 50


@lru_cache(1)
def os_client() -> OpenSearch:
    return OpenSearch(config.OPENSEARCH_URL, timeout=30)


@lru_cache(1)
def world() -> dict:
    return json.loads((config.REPLAY / "world.json").read_text())


def _is_ip(v: str) -> bool:
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        return False


def _g(d, path, default=None):
    for k in path.split("."):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def _row(h: dict) -> dict:
    s = h["_source"]
    row = {"ref": f"{h['_index']}/{h['_id']}", "time": s.get("@timestamp"), "dataset": _g(s, "event.dataset"),
           "action": _g(s, "event.action"), "outcome": _g(s, "event.outcome"), "user": _g(s, "user.name"),
           "src_ip": _g(s, "source.ip"), "src_country": _g(s, "source.geo.country_iso_code"),
           "dst_ip": _g(s, "destination.ip"), "dst_port": _g(s, "destination.port"),
           "dst_country": _g(s, "destination.geo.country_iso_code"), "host": _g(s, "host.name"),
           "file": _g(s, "file.path"), "bytes_out": _g(s, "source.bytes"), "mfa": _g(s, "payrah.mfa"),
           "user_agent": _g(s, "user_agent.original")}
    if _g(s, "event.dataset") == "payrah.emails":
        row.update({"from": (_g(s, "email.from.address") or [None])[0], "to": (_g(s, "email.to.address") or [None])[0],
                    "subject": _g(s, "email.subject"), "spf": _g(s, "payrah.spf"),
                    "body_snippet": (s.get("message") or "")[:400], "urls": _g(s, "url.original")})
    elif s.get("message"):
        row["message"] = s["message"][:300]
    return {k: v for k, v in row.items() if v not in (None, [], "")}


def search_logs(sources: list[str] | None = None, user: str | None = None, ip: str | None = None,
                host: str | None = None, text: str | None = None, action: str | None = None,
                outcome: str | None = None, start: str | None = None, end: str | None = None,
                limit: int = 20) -> dict:
    """Search raw security events. sources: any of logins, logs, flows, emails (default all four).
    Filters are ANDed. ip matches source or destination. Times are ISO-8601 (UTC or with offset)."""
    sources = sources or ["logins", "logs", "flows", "emails"]
    bad = [s for s in sources if s not in ("logins", "logs", "flows", "emails")]
    if bad:
        return {"error": f"source(s) not allowed: {bad}"}
    f = []
    if user:
        # an employee appears as user.name, as a laptop owner, or as a full mail address (sent or received)
        addrs = [user] if "@" in user else [user, f"{user}@payrah.pk"]
        f.append({"bool": {"should": [{"term": {"user.name": user}}, {"term": {"payrah.src_asset.owner": user}},
                                      {"terms": {"email.to.address": addrs}},
                                      {"terms": {"email.from.address": addrs}}], "minimum_should_match": 1}})
    if ip:
        if not _is_ip(ip):
            return {"error": f"not an IP address: {ip}"}
        f.append({"bool": {"should": [{"term": {"source.ip": ip}}, {"term": {"destination.ip": ip}}],
                           "minimum_should_match": 1}})
    if host:
        f.append({"bool": {"should": [{"term": {"host.name": host}}, {"term": {"payrah.dst_asset.name": host}},
                                      {"term": {"payrah.src_asset.name": host}}], "minimum_should_match": 1}})
    if action:
        f.append({"term": {"event.action": action}})
    if outcome:
        f.append({"term": {"event.outcome": outcome}})
    if start or end:
        f.append({"range": {"@timestamp": {k: v for k, v in (("gte", start), ("lte", end)) if v}}})
    must = [{"simple_query_string": {"query": text[:200], "fields": ["message", "email.subject", "file.path"]}}] if text else []
    body = {"size": max(1, min(int(limit), MAX_ROWS)), "sort": [{"@timestamp": "asc"}],
            "track_total_hits": True, "query": {"bool": {"filter": f, "must": must}}}
    r = os_client().search(index=",".join(ALLOWED_INDICES[s] for s in sources), body=body)
    return {"total": r["hits"]["total"]["value"], "returned": len(r["hits"]["hits"]),
            "events": [_row(h) for h in r["hits"]["hits"]]}


def user_info(username: str) -> dict:
    """HR directory entry for an employee (no salary or personal data), plus their alert count."""
    e = next((x for x in world()["employees"] if x["username"] == username), None)
    if not e:
        return {"username": username, "found": False,
                "note": "not in the HR directory (service/local account or attacker-created)"}
    n = os_client().count(index="payrah-alerts", body={"query": {"term": {"user": username}}})["count"]
    return {"username": username, "found": True, "name": e["name"], "department": e["department"],
            "title": e["title"], "is_admin": e["is_admin"], "resigned": e["leaving"],
            "usual_hours_pkt": f"{e['login_hours'][0]:02d}-{e['login_hours'][1]:02d}", "home_city": e["home_city"],
            "laptop": e["laptop"], "alerts_on_record": n}


def asset_info(host_or_ip: str) -> dict:
    """CMDB entry for a host name or IP: role, criticality (1-4), owner. VPN IPs resolve to their user."""
    for a in world()["assets"]:
        if host_or_ip in (a["hostname"], a["ip"]):
            return {"found": True, **a, "criticality_meaning": {4: "crown jewel", 3: "critical", 2: "important",
                                                               1: "standard"}[a["criticality"]]}
    if _is_ip(host_or_ip) and host_or_ip.startswith("10.30."):
        r = search_logs(sources=["logs"], action="vpn_connect", text=f'"assigned={host_or_ip}"', limit=5)
        return {"found": True, "hostname": f"vpn-client {host_or_ip}", "role": "vpn-client",
                "vpn_sessions": r.get("events", [])}
    return {"found": False, "value": host_or_ip,
            "note": "not a PayRah asset" + (" (public IP)" if _is_ip(host_or_ip) and ipaddress.ip_address(host_or_ip).is_global else "")}


@lru_cache(1)
def intel_feed() -> dict[str, list[str]]:
    """Local threat-intel feed: IOCs extracted from CTI reports + domains blocked via 'Report phishing'."""
    feed: dict[str, list[str]] = {}
    for line in open(config.ROOT / "eval" / "data" / "cti_reports.jsonl", encoding="utf-8"):
        rep = json.loads(line)
        for kind, vals in ioc_mod.extract_regex(rep["text"]).items():
            for v in vals:
                feed.setdefault(v.lower(), []).append(f"CTI report {rep['id']} ({kind})")
    bl = config.PROCESSED / "url_blocklist.txt"
    if bl.exists():
        for d in bl.read_text().split():
            feed.setdefault(d, []).append("reported by an employee (Report phishing)")
    return feed


def check_ioc(value: str) -> dict:
    """Is this IP / domain / URL / hash known-bad? Threat-intel matches + where PayRah saw it."""
    v = ioc_mod.refang(value.strip()).lower()
    matches = intel_feed().get(v, [])
    if not matches and "://" in v:
        dom = re.sub(r"^https?://", "", v).split("/")[0]
        matches = intel_feed().get(dom, [])
    sightings = {}
    if _is_ip(v):
        r = search_logs(ip=v, limit=5)
        sightings = {"events": r.get("total", 0), "first_examples": r.get("events", [])[:3]}
        geo = next((e.get("src_country") or e.get("dst_country") for e in r.get("events", [])
                    if e.get("src_country") or e.get("dst_country")), None)
        sightings["country"] = geo
    elif "." in v:
        r = search_logs(sources=["emails"], text=f'"{v}"', limit=5)
        sightings = {"events": r.get("total", 0), "first_examples": r.get("events", [])[:3]}
    return {"value": v, "verdict": "known-malicious" if matches else "no threat-intel match",
            "intel": matches, "seen_in_payrah": sightings}


def mitre_lookup(query: str) -> dict:
    """ATT&CK technique by ID (e.g. T1078) or the 3 closest techniques for a description."""
    q = query.strip()
    if re.fullmatch(r"T\d{4}(\.\d{3})?", q, re.I):
        t = mitre.lookup(q)
        return {"found": bool(t), **({k: t[k] for k in ("id", "name", "tactics", "url")} | {
            "description": t["description"][:600]} if t else {})}
    return {"matches": [{k: t[k] for k in ("id", "name", "tactics", "similarity")} for t in mitre.search(q, 3)]}


def related_alerts(incident_id: str | None = None, entity: str | None = None, limit: int = 30) -> dict:
    """Alerts of an incident (with its kill chain), or the alerts that mention a user / IP / host."""
    c = os_client()
    if incident_id:
        try:
            inc = c.get(index="payrah-incidents", id=incident_id)["_source"]
        except Exception:
            return {"error": f"incident {incident_id} not found"}
        docs = c.mget(index="payrah-alerts", body={"ids": inc["alert_ids"] + inc.get("context_alert_ids", [])})["docs"]
        alerts = [{"alert_id": d["_id"], **{k: d["_source"].get(k) for k in
                   ("@timestamp", "rule", "severity", "score", "user", "host", "src_ip", "explanation", "evidence")}}
                  for d in docs if d.get("found")]
        return {"incident": {k: inc[k] for k in ("incident_id", "title", "priority", "priority_score", "start", "end",
                                                  "users", "hosts", "ips", "tactics", "techniques")},
                "alerts": sorted(alerts, key=lambda a: a["@timestamp"])}
    if entity:
        q = {"bool": {"should": [{"term": {"user": entity}}, {"term": {"host": entity}},
                                 {"term": {"src_ip": entity}}, {"term": {"dst_ip": entity}}], "minimum_should_match": 1}}
        r = c.search(index="payrah-alerts", body={"size": min(limit, MAX_ROWS), "query": q, "sort": [{"@timestamp": "asc"}]})
        return {"alerts": [{"alert_id": h["_id"], **{k: h["_source"].get(k) for k in
                            ("@timestamp", "rule", "severity", "score", "user", "explanation", "evidence")}}
                           for h in r["hits"]["hits"]]}
    return {"error": "give incident_id or entity"}


def get_event(ref: str) -> dict | None:
    """Fetch one event by its evidence ref ('index/_id'): used to verify citations."""
    try:
        idx, _id = ref.split("/", 1)
        if idx not in ALLOWED_INDICES.values():
            return None
        h = os_client().get(index=idx, id=_id)
        return _row(h)
    except Exception:
        return None


TOOLS = {"search_logs": search_logs, "user_info": user_info, "asset_info": asset_info, "check_ioc": check_ioc,
         "mitre_lookup": mitre_lookup, "related_alerts": related_alerts}
