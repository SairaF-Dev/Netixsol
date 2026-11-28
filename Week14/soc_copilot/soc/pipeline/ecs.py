"""Normalise every source to ECS (Elastic Common Schema) and enrich it.

Why ECS: the same idea (who, from where, to where, what happened, did it work) has a
different name in every source. After this step a login, an SSH log line and a flow all
say `source.ip`, `user.name`, `event.outcome`, so one query or one detection covers them all.

Enrichment adds what the raw event does not know:
  * GeoIP   -> source.geo.country_iso_code (db-ip lite mmdb if downloaded, else simulator blocks)
  * asset   -> payrah.src_asset / payrah.dst_asset (CMDB: host name, role, criticality, owner)
  * user    -> payrah.user (HR directory: department, admin, leaving)
  * VPN     -> a 10.30.x.x address is mapped back to the user who holds that VPN lease
Fields under `payrah.*` are our own (ECS allows custom namespaces).
"""
from __future__ import annotations

import ipaddress
import json
from datetime import datetime, timezone
from pathlib import Path

from soc import config
from soc.pipeline.parse import LogParser
from soc.simulator.world import ip_country

# what each regex parser means in ECS terms: (event.category, event.action, event.outcome)
LOG_SEMANTICS = {
    "ssh_failed": ("authentication", "ssh_login", "failure"),
    "ssh_failed_invalid": ("authentication", "ssh_login", "failure"),
    "ssh_accepted": ("authentication", "ssh_login", "success"),
    "ssh_disconnect": ("session", "ssh_logout", "success"),
    "sudo": ("process", "sudo", "success"),
    "useradd": ("iam", "user_created", "success"),
    "usermod": ("iam", "group_member_added", "success"),
    "cron": ("process", "cron_job", "success"),
    "systemd_started": ("process", "service_started", "success"),
    "payment_txn": ("web", "payment", None),
    "http_access": ("web", "http_request", None),
    "file_access": ("file", "file_access", "success"),
    "vpn_session": ("session", "vpn_connect", "success"),
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def is_public(ip: str | None) -> bool:
    try:
        return bool(ip) and ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


class GeoIP:
    def __init__(self, mmdb: Path | None = None):
        mmdb = mmdb or next(iter(sorted(config.GEO.glob("*.mmdb"))), None)
        self.reader = None
        if mmdb:
            import geoip2.database
            self.reader = geoip2.database.Reader(str(mmdb))
        self.cache: dict[str, str | None] = {}

    def country(self, ip: str) -> str | None:
        if ip in self.cache:
            return self.cache[ip]
        cc = None
        if self.reader:
            try:
                cc = self.reader.country(ip).country.iso_code
            except Exception:
                cc = None
        cc = cc or ip_country(ip)
        self.cache[ip] = cc
        return cc


class Normalizer:
    def __init__(self, world_file: Path = config.REPLAY / "world.json"):
        world = json.loads(world_file.read_text())
        self.users = {e["username"]: e for e in world["employees"]}
        self.assets_by_ip = {a["ip"]: a for a in world["assets"]}
        self.vpn_leases: dict[str, str] = {}     # 10.30.x.x -> username, learned from vpn logs
        self.geo = GeoIP()
        self.parser = LogParser()

    # ---------- per source ----------
    def flows(self, ev: dict) -> dict:
        return {
            "@timestamp": ev["ts"],
            "event": {"kind": "event", "category": ["network"], "type": ["connection"], "dataset": "payrah.flows"},
            "source": {"ip": ev["src_ip"], "port": ev["src_port"], "bytes": ev["bytes_out"]},
            "destination": {"ip": ev["dst_ip"], "port": ev["dst_port"], "bytes": ev["bytes_in"]},
            "network": {"transport": ev["proto"], "packets": ev["packets"],
                        "bytes": ev["bytes_out"] + ev["bytes_in"]},
            "event_duration_ms": ev["duration_ms"],
        }

    def logins(self, ev: dict) -> dict:
        return {
            "@timestamp": ev["ts"],
            "event": {"kind": "event", "category": ["authentication"], "action": f"{ev['app']}_login",
                      "outcome": ev["outcome"], "reason": ev.get("reason"), "dataset": "payrah.logins"},
            "user": {"name": ev["user"]},
            "source": {"ip": ev["src_ip"]},
            "user_agent": {"original": ev["user_agent"]},
            "service": {"name": ev["app"]},
            "payrah": {"mfa": ev["mfa"]},
        }

    def emails(self, ev: dict) -> dict:
        return {
            "@timestamp": ev["ts"],
            "event": {"kind": "event", "category": ["email"], "action": "email_received", "dataset": "payrah.emails"},
            "email": {
                "message_id": ev["message_id"], "subject": ev["subject"],
                "from": {"address": [ev["sender"]]}, "to": {"address": [ev["recipient"]]},
                "reply_to": {"address": [ev["reply_to"]] if ev.get("reply_to") else []},
                "attachments": [{"file": {"name": n}} for n in ev.get("attachments", [])],
            },
            "message": ev["body"],
            "url": {"original": ev.get("urls", [])},
            "user": {"name": ev["recipient"].split("@")[0]},
            "payrah": {"spf": ev["spf"], "dkim": ev["dkim"],
                       "sender_domain": ev["sender"].split("@")[-1]},
        }

    def logs(self, ev: dict) -> dict:
        p = self.parser.parse(ev["message"])
        cat, action, outcome = LOG_SEMANTICS.get(p.parser, ("host", "unknown", None))
        f = p.fields
        doc = {
            "@timestamp": ev["ts"],
            "event": {"kind": "event", "category": [cat], "action": action, "outcome": outcome,
                      "dataset": "payrah.logs"},
            "host": {"name": ev.get("host") or p.host},
            "message": ev["message"],
            "log": {"template_id": p.template_id, "template": p.template, "parser": p.parser},
        }
        if "user" in f:
            doc["user"] = {"name": f["user"]}
        if "src_ip" in f:
            doc["source"] = {"ip": f["src_ip"], **({"port": int(f["src_port"])} if "src_port" in f else {})}
        if p.parser == "file_access":
            doc["file"] = {"path": f["path"], "size": int(f["bytes"]), "directory": f["path"].rsplit("/", 1)[0]}
            doc["source"] = {"ip": f["client"]}
            doc["event"]["type"] = [f["action"]]
        elif p.parser in ("sudo", "cron"):
            doc["process"] = {"command_line": f["command"]}
        elif p.parser == "useradd":
            doc["user"] = {"target": {"name": f["new_user"]}, **doc.get("user", {})}
        elif p.parser == "usermod":
            doc["user"] = {"target": {"name": f["target_user"]}, **doc.get("user", {})}
            doc["group"] = {"name": f["group"]}
        elif p.parser == "http_access":
            doc["url"] = {"path": f["path"]}
            doc["http"] = {"request": {"method": f["method"]}, "response": {"status_code": int(f["status"])}}
        elif p.parser == "payment_txn":
            doc["payrah"] = {"txn": {"merchant": f["merchant"], "amount": int(f["amount"]),
                                     "status": f["status"], "latency_ms": int(f["latency_ms"])}}
        elif p.parser == "vpn_session":
            self.vpn_leases[f["assigned_ip"]] = f["user"]
            doc["payrah"] = {"vpn_assigned_ip": f["assigned_ip"]}
        return doc

    # ---------- enrichment ----------
    def asset_of(self, ip: str | None) -> dict | None:
        if not ip:
            return None
        if ip in self.assets_by_ip:
            a = self.assets_by_ip[ip]
            return {"name": a["hostname"], "role": a["role"], "criticality": a["criticality"], "owner": a["owner"]}
        if ip in self.vpn_leases:
            return {"name": f"vpn:{ip}", "role": "vpn-client", "criticality": 2, "owner": self.vpn_leases[ip]}
        return None

    def enrich(self, doc: dict) -> dict:
        pay = doc.setdefault("payrah", {})
        for side in ("source", "destination"):
            ip = doc.get(side, {}).get("ip")
            if is_public(ip):
                cc = self.geo.country(ip)
                if cc:
                    doc[side]["geo"] = {"country_iso_code": cc}
            asset = self.asset_of(ip)
            if asset:
                pay["src_asset" if side == "source" else "dst_asset"] = asset
        # the user behind a flow is the laptop owner / VPN lease holder
        if "user" not in doc and pay.get("src_asset", {}).get("owner"):
            doc["user"] = {"name": pay["src_asset"]["owner"]}
        uname = doc.get("user", {}).get("name")
        if uname in self.users:
            u = self.users[uname]
            pay["user"] = {"department": u["department"], "is_admin": u["is_admin"],
                           "leaving": u["leaving"], "home_city": u["home_city"]}
            doc["user"].update({"full_name": u["name"], "email": u["email"]})
        host = doc.get("host", {}).get("name")
        if host:
            a = next((x for x in self.assets_by_ip.values() if x["hostname"] == host), None)
            if a:
                pay["host_asset"] = {"role": a["role"], "criticality": a["criticality"]}
        if not pay:
            doc.pop("payrah")
        return doc

    def __call__(self, source: str, ev: dict, created: str | None = None) -> dict:
        doc = self.enrich(getattr(self, source)(ev))
        doc["event"]["created"] = created or ev["ts"]
        doc["event"]["ingested"] = now_iso()
        return doc
