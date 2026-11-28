"""Real-time consumer: Kafka -> parse -> ECS -> enrich -> OpenSearch.

    python -m soc.pipeline.consumer --reset          # wipe payrah-* indices first
    python -m soc.pipeline.consumer --idle-exit 15   # stop after 15 s with no new messages

Latency is measured per event as (indexed time - Kafka produce time), so the number covers
the queue, parsing, enrichment and the bulk write together.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import time
from datetime import datetime, timezone

from confluent_kafka import Consumer

from soc import config
from soc.pipeline import store
from soc.pipeline.ecs import Normalizer

TOPIC_TO_SOURCE = {t: s for s, t in config.TOPICS.items()}


def run(reset: bool, idle_exit: float | None, batch_size: int, group: str, prefix: str = "payrah",
        max_wait_ms: float = 1000) -> dict:
    os_client = store.client()
    store.setup(os_client, reset=reset and prefix == "payrah")
    norm = Normalizer()
    c = Consumer({"bootstrap.servers": config.KAFKA_BOOTSTRAP, "group.id": group,
                  "auto.offset.reset": "earliest", "enable.auto.commit": False})
    c.subscribe(list(config.TOPICS.values()))

    actions, produce_ms = [], []
    latencies_ms: list[float] = []
    counts = {s: 0 for s in config.SOURCES}
    first = last_msg = None
    try:
        while True:
            msgs = c.consume(num_messages=batch_size, timeout=0.25)
            now = time.time()
            if not msgs:
                if actions:
                    flush(os_client, c, actions, produce_ms, latencies_ms)
                if idle_exit and last_msg and now - last_msg > idle_exit:
                    break
                continue
            first = first or now
            last_msg = now
            for m in msgs:
                if m.error():
                    print("kafka error:", m.error())
                    continue
                source = TOPIC_TO_SOURCE[m.topic()]
                ts_ms = m.timestamp()[1]
                created = datetime.fromtimestamp(ts_ms / 1000, timezone.utc).isoformat().replace("+00:00", "Z")
                doc = norm(source, json.loads(m.value()), created=created)
                # deterministic id = hash of the raw message: a re-run (or a fresh deployment) gives every
                # event the same id, so evidence refs in saved Copilot reports stay valid; a replayed
                # duplicate overwrites instead of being indexed twice
                eid = hashlib.sha1(source.encode() + b"|" + m.value()).hexdigest()[:20]
                actions.append({"_index": f"{prefix}-{source}", "_id": eid, "_source": doc})
                produce_ms.append(ts_ms)
                counts[source] += 1
            # flush on size OR age: a full batch is efficient, but no event waits > max_wait
            if len(actions) >= batch_size or (produce_ms and now * 1000 - produce_ms[0] > max_wait_ms):
                flush(os_client, c, actions, produce_ms, latencies_ms)
    except KeyboardInterrupt:
        pass
    finally:
        if actions:
            flush(os_client, c, actions, produce_ms, latencies_ms)
        c.close()
    total = sum(counts.values())
    busy = (last_msg or 0) - (first or 0)
    lat = sorted(latencies_ms) or [0]
    return {"indexed": counts, "total": total, "busy_seconds": round(busy, 1),
            "events_per_sec": round(total / busy) if busy > 0 else None,
            "latency_ms": {"p50": round(statistics.median(lat)), "p95": round(lat[int(len(lat) * .95) - 1]),
                           "max": round(lat[-1])},
            "drain3_templates": len(norm.parser.miner.drain.clusters)}


def flush(os_client, c, actions, produce_ms, latencies_ms):
    store.bulk(os_client, actions)
    done = time.time() * 1000
    latencies_ms.extend(done - p for p in produce_ms)
    c.commit(asynchronous=False)          # commit offsets only after OpenSearch has the data
    actions.clear()
    produce_ms.clear()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--idle-exit", type=float, default=None)
    ap.add_argument("--batch-size", type=int, default=2000)
    ap.add_argument("--group", default="soc-normalizer")
    ap.add_argument("--index-prefix", default="payrah", help="loadtest runs write to loadtest-*")
    a = ap.parse_args()
    print(json.dumps(run(a.reset, a.idle_exit, a.batch_size, a.group, a.index_prefix), indent=2))


if __name__ == "__main__":
    main()
