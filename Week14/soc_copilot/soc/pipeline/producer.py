"""Replay producers: read the simulator's JSONL files and publish them to Redpanda/Kafka.

Ground-truth fields (those starting with "_") are stripped, so nothing downstream can cheat.

    python -m soc.pipeline.producer --sources all --speed 0           # as fast as possible
    python -m soc.pipeline.producer --sources logins,emails --speed 60 # 60x real time
    python -m soc.pipeline.producer --day 2026-11-24 --speed 600       # only the attack day

`--speed 0` is the throughput test mode; a speed > 0 keeps the original gaps between events
(divided by speed), which is what makes the demo look like a live stream.
"""
from __future__ import annotations

import argparse
import heapq
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Iterator

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, NewTopic

from soc import config


def ensure_topics(partitions: int = 3):
    admin = AdminClient({"bootstrap.servers": config.KAFKA_BOOTSTRAP})
    have = set(admin.list_topics(timeout=10).topics)
    new = [NewTopic(t, num_partitions=partitions, replication_factor=1)
           for t in config.TOPICS.values() if t not in have]
    for fut in admin.create_topics(new).values() if new else []:
        fut.result()


def day_window(day: str) -> tuple[str, str]:
    """A PayRah (PKT) calendar day as a UTC [start, end) window of ISO strings."""
    start = datetime.fromisoformat(day).replace(tzinfo=timezone.utc) - timedelta(hours=config.LOCAL_UTC_OFFSET_HOURS)
    fmt = lambda d: d.isoformat().replace("+00:00", "Z")
    return fmt(start), fmt(start + timedelta(days=1))


def read_events(source: str, day: str | None) -> Iterator[tuple[str, str, dict]]:
    lo, hi = day_window(day) if day else ("", "~")
    with open(config.REPLAY / f"{source}.jsonl", encoding="utf-8") as f:
        for line in f:
            ev = json.loads(line)
            if not (lo <= ev["ts"] < hi):
                continue
            clean = {k: v for k, v in ev.items() if not k.startswith("_")}
            yield ev["ts"], source, clean


def merged(sources: list[str], day: str | None) -> Iterator[tuple[str, str, dict]]:
    """All sources merged in time order, like they would arrive in real life."""
    return heapq.merge(*(read_events(s, day) for s in sources), key=lambda x: x[0])


def key_of(source: str, ev: dict) -> str:
    """Partition key: events about the same entity go to the same partition (keeps their order)."""
    return str(ev.get("user") or ev.get("recipient") or ev.get("src_ip") or ev.get("host") or "")


def parse_ts(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def run(sources: list[str], speed: float, day: str | None, limit: int | None, rate: float = 0) -> dict:
    ensure_topics()
    p = Producer({"bootstrap.servers": config.KAFKA_BOOTSTRAP, "linger.ms": 20,
                  "batch.num.messages": 10000, "compression.type": "lz4",
                  "queue.buffering.max.messages": 500000})
    sent = 0
    first_ev_t = wall0 = None
    t0 = time.perf_counter()
    for ts, source, ev in merged(sources, day):
        if rate > 0:                      # fixed events/sec (load test)
            wait = sent / rate - (time.perf_counter() - t0)
            if wait > 0:
                p.poll(0)
                time.sleep(wait)
        elif speed > 0:
            ev_t = parse_ts(ts)
            if first_ev_t is None:
                first_ev_t, wall0 = ev_t, time.perf_counter()
            wait = (ev_t - first_ev_t) / speed - (time.perf_counter() - wall0)
            if wait > 0:
                p.poll(0)
                time.sleep(min(wait, 5))
        while True:
            try:
                p.produce(config.TOPICS[source], key=key_of(source, ev), value=json.dumps(ev))
                break
            except BufferError:          # local queue full: let it drain
                p.poll(0.1)
        sent += 1
        if sent % 20000 == 0:
            p.poll(0)
            print(f"  sent {sent:,}")
        if limit and sent >= limit:
            break
    p.flush(30)
    secs = time.perf_counter() - t0
    return {"sent": sent, "seconds": round(secs, 2), "events_per_sec": round(sent / max(secs, 1e-9))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="all", help="comma list or 'all'")
    ap.add_argument("--speed", type=float, default=0, help="0 = as fast as possible")
    ap.add_argument("--day", default=None, help="YYYY-MM-DD: replay only this day")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--rate", type=float, default=0, help="fixed events/sec, overrides --speed")
    a = ap.parse_args()
    sources = list(config.SOURCES) if a.sources == "all" else a.sources.split(",")
    print(json.dumps(run(sources, a.speed, a.day, a.limit, a.rate)))


if __name__ == "__main__":
    main()
