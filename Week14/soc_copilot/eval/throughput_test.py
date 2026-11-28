"""Throughput + latency test of the streaming pipeline.

Scenarios (each on fresh topics, writing to loadtest-* indices so the real data is untouched):
  * steady_avg   : PayRah's real average, 50M lines/day = ~580 events/s
  * steady_peak  : 3x the average (a busy hour)
  * burst        : everything at once, as fast as the producer can go (max throughput)

For each: producer rate achieved, consumer events/s, end-to-end latency p50/p95/max
(Kafka produce time -> document written in OpenSearch).

    python -m eval.throughput_test
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

from confluent_kafka.admin import AdminClient

from soc import config
from soc.pipeline import store
from soc.pipeline.producer import ensure_topics

PY = sys.executable
SCENARIOS = [
    ("steady_avg", 580, 30_000),
    ("steady_peak", 1740, 40_000),
    ("burst", 0, 52_614),
]


def fresh_topics():
    admin = AdminClient({"bootstrap.servers": config.KAFKA_BOOTSTRAP})
    existing = [t for t in config.TOPICS.values() if t in admin.list_topics(timeout=10).topics]
    if existing:
        for f in admin.delete_topics(existing).values():
            f.result()
        time.sleep(2)
    ensure_topics()


def run_one(name: str, rate: float, n: int) -> dict:
    fresh_topics()
    store.client().indices.delete(index="loadtest-*", ignore_unavailable=True)
    consumer = subprocess.Popen(
        [PY, "-m", "soc.pipeline.consumer", "--group", f"loadtest-{name}-{int(time.time())}",
         "--index-prefix", "loadtest", "--idle-exit", "6"],
        stdout=subprocess.PIPE, text=True, cwd=config.ROOT)
    time.sleep(4)      # let the consumer join the group before data arrives
    prod = subprocess.run(
        [PY, "-m", "soc.pipeline.producer", "--rate", str(rate), "--limit", str(n)],
        capture_output=True, text=True, cwd=config.ROOT)
    produced = json.loads(prod.stdout.strip().splitlines()[-1])
    out, _ = consumer.communicate(timeout=600)
    consumed = json.loads(out[out.index("{"):])
    return {"scenario": name, "target_rate": rate or "max", "producer": produced,
            "consumer_events_per_sec": consumed["events_per_sec"], "indexed": consumed["total"],
            "latency_ms": consumed["latency_ms"]}


def main():
    results = []
    for name, rate, n in SCENARIOS:
        print(f"== {name} ...", flush=True)
        r = run_one(name, rate, n)
        print(json.dumps(r), flush=True)
        results.append(r)
    store.client().indices.delete(index="loadtest-*", ignore_unavailable=True)
    out = config.PROCESSED / "throughput_test.json"
    out.write_text(json.dumps(results, indent=2))
    print(f"saved {out}")


if __name__ == "__main__":
    main()
