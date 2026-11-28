"""Log parsing: Drain3 learns the templates, regex parsers pull out the fields.

Two different jobs:
  * Drain3 groups lines into templates without being told the formats
    ("Failed password for <*> from <*> port <*> ssh2"). That gives the template id used by the
    log-anomaly models (Day 2) and copes with formats nobody wrote a regex for.
  * Regex parsers know the formats that matter for security and extract named fields
    (user, source IP, file path ...), which the detections need.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from drain3 import TemplateMiner
from drain3.masking import MaskingInstruction
from drain3.template_miner_config import TemplateMinerConfig

# "Nov 24 02:10:11 pay-db-01 sshd[123]: ..."  ->  ts, host, message
SYSLOG = re.compile(r"^(?P<ts>\w{3} [ \d]\d \d\d:\d\d:\d\d) (?P<host>\S+) (?P<msg>.*)$")

IP = r"(?:\d{1,3}\.){3}\d{1,3}"
REGEX_PARSERS: dict[str, re.Pattern] = {
    "ssh_failed_invalid": re.compile(
        rf"sshd\[\d+\]: Failed password for invalid user (?P<user>\S+) from (?P<src_ip>{IP}) port (?P<src_port>\d+)"),
    "ssh_failed": re.compile(
        rf"sshd\[\d+\]: Failed password for (?P<user>\S+) from (?P<src_ip>{IP}) port (?P<src_port>\d+)"),
    "ssh_accepted": re.compile(
        rf"sshd\[\d+\]: Accepted (?P<method>\w+) for (?P<user>\S+) from (?P<src_ip>{IP}) port (?P<src_port>\d+)"),
    "ssh_disconnect": re.compile(
        rf"sshd\[\d+\]: Disconnected from user (?P<user>\S+) (?P<src_ip>{IP}) port (?P<src_port>\d+)"),
    "sudo": re.compile(r"sudo: (?P<user>\S+) : TTY=\S+ ; PWD=\S+ ; USER=(?P<target_user>\S+) ; COMMAND=(?P<command>.+)$"),
    "useradd": re.compile(r"useradd\[\d+\]: new user: name=(?P<new_user>[^,]+), UID=(?P<uid>\d+)"),
    "usermod": re.compile(r"usermod\[\d+\]: add '(?P<target_user>[^']+)' to group '(?P<group>[^']+)'"),
    "cron": re.compile(r"CRON\[\d+\]: \((?P<user>\S+)\) CMD \((?P<command>.+)\)$"),
    "systemd_started": re.compile(r"systemd\[1\]: Started (?P<service>\S+)\.$"),
    "payment_txn": re.compile(
        r"payments-api: txn=(?P<txn>\w+) merchant=(?P<merchant>\S+) amount=(?P<amount>\d+) PKR "
        r"status=(?P<status>\w+) latency_ms=(?P<latency_ms>\d+)"),
    "http_access": re.compile(
        rf'nginx: (?P<src_ip>{IP}) - - "(?P<method>[A-Z]+) (?P<path>\S+) HTTP/[\d.]+" (?P<status>\d{{3}}) (?P<bytes>\d+)'),
    "file_access": re.compile(
        rf"fileaudit: user=(?P<user>\S+) action=(?P<action>\w+) path=(?P<path>\S+) bytes=(?P<bytes>\d+) client=(?P<client>{IP})"),
    "vpn_session": re.compile(
        rf"vpn-gw: session started user=(?P<user>\S+) src=(?P<src_ip>{IP}) assigned=(?P<assigned_ip>{IP})"),
}


def make_miner() -> TemplateMiner:
    cfg = TemplateMinerConfig()
    # 0.5 merged "Failed password" with "Accepted publickey" (they differ in 2 of ~10 tokens);
    # a stricter threshold keeps failure and success apart, which matters for security.
    cfg.drain_sim_th = 0.7
    cfg.drain_depth = 5   # tree routes on the first 2 tokens, so "Failed" and "Accepted" never share a leaf
    # order matters: the broad masks run first, so later ones do not cut them into pieces
    cfg.masking_instructions = [
        MaskingInstruction(r"(?<=COMMAND=).+$", "CMD"),        # a command line is one variable
        MaskingInstruction(r"(?<=CMD \().+(?=\)$)", "CMD"),
        MaskingInstruction(r"(?<=Started )\S+(?=\.$)", "SERVICE"),
        MaskingInstruction(rf"{IP}", "IP"),
        MaskingInstruction(r"(?<=\w)\[\d+\]", "PID"),
        MaskingInstruction(r"(?<==)(?!<)[^\s,;'\"]+", "VAL"),     # key=value -> key=<VAL>
        MaskingInstruction(r"(?<=for invalid user )\S+", "USER"),
        MaskingInstruction(r"(?<=for )\S+(?= from)", "USER"),
        MaskingInstruction(r"(?<=from user )\S+", "USER"),
        MaskingInstruction(r"(?<=^sudo: )\S+", "USER"),
        MaskingInstruction(r"'[^']+'", "QUOTED"),
        MaskingInstruction(r'"[A-Z]+ \S+ HTTP/[\d.]+"', "REQUEST"),
        MaskingInstruction(r"(?<![\w/<])\d+(?![\w/>])", "NUM"),
    ]
    cfg.profiling_enabled = False
    return TemplateMiner(config=cfg)


@dataclass
class ParsedLog:
    host: str | None
    message: str                 # message without the syslog header
    parser: str | None           # regex parser that matched, None if no regex knows this format
    fields: dict
    template_id: int
    template: str


class LogParser:
    def __init__(self):
        self.miner = make_miner()

    def parse(self, line: str) -> ParsedLog:
        m = SYSLOG.match(line)
        host, msg = (m["host"], m["msg"]) if m else (None, line)
        parser, fields = None, {}
        for name, rx in REGEX_PARSERS.items():
            hit = rx.search(msg)
            if hit:
                parser, fields = name, {k: v for k, v in hit.groupdict().items() if v is not None}
                break
        res = self.miner.add_log_message(msg)
        return ParsedLog(host, msg, parser, fields, res["cluster_id"], res["template_mined"])
