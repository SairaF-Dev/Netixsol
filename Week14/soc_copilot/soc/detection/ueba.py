"""UEBA: per-user baselines, behavioural detectors and a decaying risk score.

It works like a streaming UEBA engine: events are processed in time order, and every
detector compares an event with what that user / IP did **before** it (no peeking ahead).
The first WARMUP_DAYS only build baselines and raise no "first-seen" alerts.

Detectors (each alert carries the OpenSearch ids of the events behind it = evidence):
  impossible_travel   two successful logins whose countries are too far apart for the time between them
  new_country         first successful login of this user from a country never seen for them
  brute_force         >= 20 failed logins from one IP within 10 minutes
  brute_force_success a successful login from an IP that just brute-forced
  login_no_mfa_abroad successful login from outside PK without MFA
  off_hours           activity outside this user's own usual hours (not a global 9-to-5)
  unusual_share       file access to a share this user never touched before
  file_volume         a user's file reads in 1 hour far above their own hourly baseline
  large_upload        an outbound flow far above this user's own upload history
  new_privileged_user a local account created / added to sudo
  data_to_personal_email  staff mail with attachments to a personal webmail address

Risk score per entity (user): each alert adds points; points decay with a half-life, so old
activity fades: risk(t) = sum_i points_i * 0.5 ** ((t - t_i) / HALF_LIFE).

    python -m soc.detection.ueba
"""
from __future__ import annotations

import json
import math
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd
from opensearchpy import OpenSearch, helpers

from soc import config

WARMUP_DAYS = 2
HALF_LIFE_H = 12
MAX_SPEED_KMH = 900          # a commercial flight
HOME = "PK"
CENTROIDS = {"PK": (30.4, 69.3), "AE": (24.0, 54.0), "GB": (54.0, -2.0), "US": (39.8, -98.6),
             "DE": (51.2, 10.4), "NG": (9.1, 8.7), "RU": (61.5, 105.3), "CN": (35.9, 104.2)}
POINTS = {"impossible_travel": 40, "new_country": 15, "brute_force": 20, "brute_force_success": 45,
          "login_no_mfa_abroad": 25, "off_hours": 10, "unusual_share": 15, "file_volume": 25,
          "large_upload": 35, "new_privileged_user": 40, "data_to_personal_email": 30}
FREEMAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com"}


def km(a: str, b: str) -> float:
    (la1, lo1), (la2, lo2) = CENTROIDS[a], CENTROIDS[b]
    p1, p2 = math.radians(la1), math.radians(la2)
    dphi, dl = p2 - p1, math.radians(lo2 - lo1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def g(doc: dict, path: str, default=None):
    for k in path.split("."):
        if not isinstance(doc, dict) or k not in doc:
            return default
        doc = doc[k]
    return doc


@dataclass
class UserState:
    countries: set = field(default_factory=set)
    last_login: tuple | None = None                     # (ts, country)
    hours: defaultdict = field(default_factory=lambda: defaultdict(int))
    shares: set = field(default_factory=set)
    upload_max: float = 0.0
    hourly_reads: defaultdict = field(default_factory=lambda: defaultdict(int))   # (date, hour) -> reads
    reads_window: deque = field(default_factory=deque)


def share_of(path: str) -> str:
    return "/".join(path.split("/")[:3])                # /finance/ledgers


def load_events(os_: OpenSearch) -> list[tuple[str, str, dict]]:
    evs = []
    queries = {
        "logins": {"match_all": {}},
        "logs": {"terms": {"event.action": ["ssh_login", "file_access", "user_created", "group_member_added",
                                            "vpn_connect"]}},
        "flows": {"bool": {"must_not": {"term": {"destination.ip": "10.0.0.0/8"}}}},   # outbound only
        "emails": {"term": {"payrah.sender_domain": "payrah.pk"}},                    # sent by staff
    }
    for src, q in queries.items():
        for h in helpers.scan(os_, index=config.INDEX[src], query={"query": q}, _source=True):
            evs.append((h["_source"]["@timestamp"], f"{config.INDEX[src]}/{h['_id']}", h["_source"]))
    evs.sort(key=lambda x: x[0])
    return evs


class UEBA:
    # Day 5 adversarial fix: a low-and-slow brute force (1 try / 3 min for hours) never reaches 20
    # failures in 10 minutes, so a second, long window counts failures per source IP over 24 h.
    SLOW_WINDOW = timedelta(hours=24)
    SLOW_THRESHOLD = 40

    def __init__(self, start: datetime, slow_window: bool = True):
        self.start = start
        self.slow_window = slow_window
        self.long_fails: dict[str, deque] = defaultdict(deque)
        self.slow_alerted: dict[str, datetime] = {}
        self.users: dict[str, UserState] = defaultdict(UserState)
        self.fails: dict[str, deque] = defaultdict(deque)         # ip -> deque[(ts, ref, user)]
        self.bf_ips: dict[str, datetime] = {}                     # ip -> last brute-force alert time
        # VPN address -> user, learned in EVENT time. The stream consumer also enriches this, but
        # only if the VPN log arrived before the flow; topics are not ordered against each other.
        self.vpn_leases: dict[str, str] = {}
        self.alerts: list[dict] = []

    def warm(self, ts: datetime) -> bool:
        return ts < self.start + timedelta(days=WARMUP_DAYS)

    def alert(self, ts, rule, user, reason, refs, **extra):
        self.alerts.append({"@timestamp": ts.isoformat(), "rule": rule, "source": "ueba",
                            "user": user, "points": POINTS[rule], "reason": reason,
                            "evidence": list(refs)[:50], **extra})

    # ---------- per event type ----------
    def on_login(self, ts, ref, d):
        user, ip, ok = g(d, "user.name"), g(d, "source.ip"), g(d, "event.outcome") == "success"
        cc = g(d, "source.geo.country_iso_code") or HOME
        if not user:
            return
        if not ok:
            self.on_failure(ts, ref, ip, user, g(d, "host.name"))
            return
        st = self.users[user]
        if self._recent_brute_force(ip, ts):
            self.alert(ts, "brute_force_success", user,
                       f"Successful login for {user} from {ip} right after a brute-force burst from the same IP",
                       [ref], src_ip=ip, host=g(d, "host.name"), country=cc)
        if st.last_login and st.last_login[1] != cc:
            hrs = max((ts - st.last_login[0]).total_seconds() / 3600, 1 / 60)
            dist = km(st.last_login[1], cc)
            if dist / hrs > MAX_SPEED_KMH:
                self.alert(ts, "impossible_travel", user,
                           f"{user} logged in from {st.last_login[1]} and then {cc} {hrs:.1f} h later "
                           f"({dist:,.0f} km, {dist / hrs:,.0f} km/h)", [ref, st.last_login[2]],
                           src_ip=ip, country=cc)
        if cc not in st.countries and st.countries and not self.warm(ts):
            self.alert(ts, "new_country", user, f"First login ever for {user} from {cc}", [ref],
                       src_ip=ip, country=cc)
        if cc != HOME and g(d, "payrah.mfa") is False:
            self.alert(ts, "login_no_mfa_abroad", user, f"{user} logged in from {cc} without MFA", [ref],
                       src_ip=ip, country=cc)
        self.check_hours(ts, ref, user, "login")
        st.countries.add(cc)
        st.last_login = (ts, cc, ref)

    def on_failure(self, ts, ref, ip, user, host):
        q = self.fails[ip]
        q.append((ts, ref, user))
        while q and ts - q[0][0] > timedelta(minutes=10):
            q.popleft()
        last = self.bf_ips.get(ip)
        if len(q) >= 20 and (not last or ts - last > timedelta(minutes=30)):
            users = sorted({u for _, _, u in q if u})
            self.alert(ts, "brute_force", users[0] if len(users) == 1 else ",".join(users[:5]),
                       f"{len(q)} failed logins from {ip} in 10 min against {len(users)} account(s): "
                       f"{', '.join(users[:5])}" + (f" on {host}" if host else ""),
                       [r for _, r, _ in q], src_ip=ip, host=host, targets=users)
        if len(q) >= 20:
            self.bf_ips[ip] = ts
        if self.slow_window:
            lq = self.long_fails[ip]
            lq.append((ts, ref, user))
            while lq and ts - lq[0][0] > self.SLOW_WINDOW:
                lq.popleft()
            if len(lq) >= self.SLOW_THRESHOLD:
                if ip not in self.slow_alerted and ip not in self.bf_ips:   # a fast burst already alerted
                    users = sorted({u for _, _, u in lq if u})
                    self.alert(ts, "brute_force", users[0] if len(users) == 1 else ",".join(users[:5]),
                               f"slow brute force: {len(lq)} failed logins from {ip} in 24 h against "
                               f"{len(users)} account(s): {', '.join(users[:5])}" + (f" on {host}" if host else ""),
                               [r for _, r, _ in lq], src_ip=ip, host=host, targets=users)
                self.slow_alerted[ip] = ts

    def _recent_brute_force(self, ip, ts) -> bool:
        return (ip in self.bf_ips and ts - self.bf_ips[ip] < timedelta(minutes=30)) or \
               (ip in self.slow_alerted and ts - self.slow_alerted[ip] < timedelta(hours=1))

    def on_ssh(self, ts, ref, d):
        if g(d, "event.outcome") == "failure":
            self.on_failure(ts, ref, g(d, "source.ip"), g(d, "user.name"), g(d, "host.name"))
        else:
            ip, user = g(d, "source.ip"), g(d, "user.name")
            if self._recent_brute_force(ip, ts):
                self.alert(ts, "brute_force_success", user,
                           f"SSH login accepted for '{user}' on {g(d, 'host.name')} from {ip} right after "
                           f"a brute-force burst from the same IP", [ref], src_ip=ip, host=g(d, "host.name"))

    def on_iam(self, ts, ref, d):
        target = g(d, "user.target.name")
        what = "added to group 'sudo'" if g(d, "event.action") == "group_member_added" else "created"
        self.alert(ts, "new_privileged_user", target or "unknown",
                   f"Local account '{target}' {what} on {g(d, 'host.name')}", [ref], host=g(d, "host.name"))

    def check_hours(self, ts, ref, user, what):
        st = self.users[user]
        h = (ts.hour + config.LOCAL_UTC_OFFSET_HOURS) % 24
        seen = sum(st.hours.values())
        if not self.warm(ts) and seen >= 10:
            near = sum(st.hours[(h + k) % 24] for k in (-1, 0, 1))
            if near == 0:
                usual = sorted(k for k, v in st.hours.items() if v)
                self.alert(ts, "off_hours", user, f"{user} active ({what}) at {h:02d}:00 PKT; their usual hours "
                           f"are {usual[0]:02d}-{usual[-1]:02d}", [ref])
        st.hours[h] += 1

    def on_file(self, ts, ref, d):
        user, path = g(d, "user.name"), g(d, "file.path")
        if not user or not path:
            return
        st = self.users[user]
        share = share_of(path)
        if share not in st.shares and st.shares and not self.warm(ts):
            self.alert(ts, "unusual_share", user, f"{user} ({g(d, 'payrah.user.department')}) opened {share} "
                       f"for the first time; usual shares: {', '.join(sorted(st.shares))}", [ref], share=share)
        st.shares.add(share)
        # hourly read volume vs this user's own history
        st.reads_window.append((ts, ref))
        while st.reads_window and ts - st.reads_window[0][0] > timedelta(hours=1):
            st.reads_window.popleft()
        # baseline = busiest hour on EARLIER days (today's hours would grow with the attack itself)
        hist = [v for (day, _), v in st.hourly_reads.items() if day < ts.date()]
        base = max(hist) if hist else 0
        n = len(st.reads_window)
        if not self.warm(ts) and n == max(15, 3 * base):          # fire once, when the line is crossed
            self.alert(ts, "file_volume", user, f"{user} read {n} files in the last hour; their busiest hour "
                       f"before was {base}", [r for _, r in st.reads_window])
        key = (ts.date(), ts.hour)
        st.hourly_reads[key] += 1
        self.check_hours(ts, ref, user, "file access")

    def on_flow(self, ts, ref, d):
        up = g(d, "source.bytes", 0)
        user = g(d, "user.name") or self.vpn_leases.get(g(d, "source.ip"))
        if not user:
            return
        st = self.users[user]
        if not self.warm(ts) and up > 50e6 and up > 20 * max(st.upload_max, 1e5):
            self.alert(ts, "large_upload", user,
                       f"{user} uploaded {up / 1e6:,.0f} MB to {g(d, 'destination.ip')} "
                       f"({g(d, 'destination.geo.country_iso_code')}); their largest upload before was "
                       f"{st.upload_max / 1e6:,.1f} MB", [ref], dst_ip=g(d, "destination.ip"),
                       country=g(d, "destination.geo.country_iso_code"))
        st.upload_max = max(st.upload_max, up)

    def on_email(self, ts, ref, d):
        """Company mail with attachments sent to a personal webmail address."""
        sender = (g(d, "email.from.address") or [""])[0]
        to = (g(d, "email.to.address") or [""])[0]
        files = [a["file"]["name"] for a in g(d, "email.attachments", [])]
        if sender.endswith("@payrah.pk") and to.split("@")[-1] in FREEMAIL and files:
            user = sender.split("@")[0]
            self.alert(ts, "data_to_personal_email", user,
                       f"{user} emailed {', '.join(files)} to personal address {to}", [ref], recipient=to)

    def process(self, events):
        for ts_s, ref, d in events:
            ts = datetime.fromisoformat(ts_s.replace("Z", "+00:00"))
            ds, action = g(d, "event.dataset"), g(d, "event.action")
            if ds == "payrah.logins":
                self.on_login(ts, ref, d)
            elif action == "ssh_login":
                self.on_ssh(ts, ref, d)
            elif action in ("user_created", "group_member_added"):
                self.on_iam(ts, ref, d)
            elif action == "vpn_connect":
                ip = g(d, "payrah.vpn_assigned_ip")
                if ip and g(d, "user.name"):
                    self.vpn_leases[ip] = g(d, "user.name")
            elif action == "file_access":
                self.on_file(ts, ref, d)
            elif ds == "payrah.flows":
                self.on_flow(ts, ref, d)
            elif ds == "payrah.emails":
                self.on_email(ts, ref, d)
        return self.alerts


def risk_timeline(alerts: pd.DataFrame, freq: str = "30min") -> pd.DataFrame:
    """Decaying risk per user on a time grid: sum of points * 0.5 ** (age / half-life)."""
    rows = []
    a = alerts.assign(ts=pd.to_datetime(alerts["@timestamp"], format="ISO8601"))
    a = a.assign(user=a.user.str.split(",")).explode("user")
    grid = pd.date_range(a.ts.min().floor("D"), a.ts.max().ceil("h") + pd.Timedelta(hours=6), freq=freq)
    for user, ga in a.groupby("user"):
        t = grid.values[:, None]
        age_h = (t - ga.ts.values[None, :]) / pd.Timedelta(hours=1)
        contrib = ga.points.values[None, :] * 0.5 ** (age_h / HALF_LIFE_H) * (age_h >= 0)
        rows.append(pd.Series(contrib.sum(1), index=grid, name=user))
    return pd.concat(rows, axis=1).fillna(0)


def main():
    os_ = OpenSearch(config.OPENSEARCH_URL, timeout=60)
    events = load_events(os_)
    start = datetime.fromisoformat(events[0][0].replace("Z", "+00:00"))
    alerts = UEBA(start).process(events)
    df = pd.DataFrame(alerts)
    df.to_json(config.PROCESSED / "ueba_alerts.jsonl", orient="records", lines=True)
    print(f"{len(events):,} events -> {len(df)} UEBA alerts")
    df["day"] = pd.to_datetime(df["@timestamp"], format="ISO8601").dt.tz_convert("Asia/Karachi").dt.date
    print(df.groupby(["day", "rule"]).size().unstack(fill_value=0).to_string())
    risk = risk_timeline(df)
    risk.to_csv(config.PROCESSED / "ueba_risk_timeline.csv")
    peak = risk.max().sort_values(ascending=False).head(8)
    print("\npeak risk:", peak.round(0).to_dict())


if __name__ == "__main__":
    main()
