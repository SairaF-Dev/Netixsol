"""The simulated PayRah company: employees, assets and where IP addresses come from.

Everything is fake and seeded, so the same seed always builds the same company.
The enrichment step (soc.pipeline.enrich) reads ASSETS / EMPLOYEES as its "CMDB" and
"HR directory", exactly like a real SOC enriches events from those systems.
"""
from __future__ import annotations

import ipaddress
import random
from dataclasses import asdict, dataclass, field

from faker import Faker

DOMAIN = "payrah.pk"

# public IP blocks per country. Used to simulate where logins come from, and as the
# GeoIP fallback when the db-ip mmdb file is not downloaded.
COUNTRY_BLOCKS: dict[str, list[str]] = {
    "PK": ["39.32.0.0/11", "182.176.0.0/12"],
    "AE": ["94.200.0.0/13"],
    "GB": ["81.128.0.0/12"],
    "US": ["3.0.0.0/9"],
    "DE": ["91.0.0.0/10", "185.220.100.0/22"],
    "NG": ["102.89.0.0/16"],
    "RU": ["95.24.0.0/13"],
    "CN": ["36.96.0.0/11"],
}
PK_CITIES = ["Karachi", "Lahore", "Islamabad"]

DEPARTMENTS = {
    # department: (share of staff, file shares they normally use)
    "engineering": (0.30, ["/eng/src", "/eng/builds"]),
    "finance": (0.15, ["/finance/ledgers", "/finance/settlements"]),
    "operations": (0.20, ["/ops/runbooks", "/ops/reports"]),
    "support": (0.20, ["/support/tickets", "/customers/lookup"]),
    "hr": (0.07, ["/hr/policies", "/hr/salaries"]),
    "security": (0.08, ["/sec/reports", "/ops/runbooks"]),
}

SERVERS = [
    # name, ip, role, criticality (1 low .. 4 crown jewel)
    ("pay-api-01", "10.20.0.11", "payments-api", 4),
    ("pay-api-02", "10.20.0.12", "payments-api", 4),
    ("pay-db-01", "10.20.0.21", "database", 4),
    ("fileserver-01", "10.20.0.31", "file-server", 3),
    ("vpn-gw-01", "10.20.0.41", "vpn-gateway", 3),
    ("mail-gw-01", "10.20.0.51", "mail-gateway", 2),
    ("jump-01", "10.20.0.61", "bastion", 3),
    ("ci-runner-01", "10.20.0.71", "ci", 2),
]


@dataclass
class Employee:
    username: str
    name: str
    email: str
    department: str
    title: str
    home_city: str
    laptop: str
    laptop_ip: str
    shares: list[str]
    is_admin: bool = False
    travels: bool = False          # sometimes logs in from abroad (legit, but looks odd)
    night_owl: bool = False        # sometimes works late (legit, but looks odd)
    leaving: bool = False          # resigned; the insider scenario uses one of them
    login_hours: tuple[int, int] = (9, 18)   # local (PKT) hours
    extra: dict = field(default_factory=dict)


@dataclass
class Asset:
    hostname: str
    ip: str
    role: str
    criticality: int
    owner: str | None = None


def random_ip(rng: random.Random, country: str) -> str:
    net = ipaddress.ip_network(rng.choice(COUNTRY_BLOCKS[country]))
    return str(net[rng.randrange(1, net.num_addresses - 1)])


def ip_country(ip: str) -> str | None:
    """Fallback GeoIP from the simulator's own blocks (internal 10.x returns None)."""
    addr = ipaddress.ip_address(ip)
    for cc, blocks in COUNTRY_BLOCKS.items():
        if any(addr in ipaddress.ip_network(b) for b in blocks):
            return cc
    return None


def build_world(seed: int, n_employees: int) -> tuple[list[Employee], list[Asset]]:
    rng = random.Random(seed)
    from faker.config import AVAILABLE_LOCALES
    fake = Faker("en_PK" if "en_PK" in AVAILABLE_LOCALES else "en_US")
    fake.seed_instance(seed)

    depts = list(DEPARTMENTS)
    weights = [DEPARTMENTS[d][0] for d in depts]
    employees: list[Employee] = []
    used: set[str] = set()
    for i in range(n_employees):
        name = fake.name()
        first, last = name.split()[0].lower(), name.split()[-1].lower()
        username = f"{first}.{last}"
        while username in used:
            username += str(rng.randint(1, 9))
        used.add(username)
        dept = depts[i] if i < len(depts) else rng.choices(depts, weights)[0]
        start = rng.choice([8, 9, 9, 10])
        employees.append(Employee(
            username=username, name=name, email=f"{username}@{DOMAIN}",
            department=dept, title=fake.job()[:40], home_city=rng.choice(PK_CITIES),
            laptop=f"LT-{1000 + i}", laptop_ip=f"10.10.{i // 200}.{10 + i % 200}",
            shares=list(DEPARTMENTS[dept][1]),
            is_admin=dept in ("engineering", "security") and rng.random() < 0.4,
            travels=rng.random() < 0.08, night_owl=rng.random() < 0.10,
            login_hours=(start, start + 9),
        ))

    # the scenario actors are fixed roles, so attacks are easy to point to in the demo
    finance = [e for e in employees if e.department == "finance"]
    ops = [e for e in employees if e.department == "operations"]
    finance[0].extra["role"] = "phishing_victim"
    ops[0].leaving = True
    ops[0].extra["role"] = "insider"
    ops[0].night_owl = False     # so a late-night spree is out of character
    ops[0].travels = False

    assets = [Asset(h, ip, role, crit) for h, ip, role, crit in SERVERS]
    assets += [Asset(e.laptop, e.laptop_ip, "laptop", 2 if e.department == "finance" else 1, e.username)
               for e in employees]
    return employees, assets


def world_as_dicts(seed: int, n: int) -> tuple[list[dict], list[dict]]:
    emps, assets = build_world(seed, n)
    return [asdict(e) for e in emps], [asdict(a) for a in assets]
