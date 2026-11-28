"""Rebuild everything downstream of the simulator, in order:

    simulate -> stream (producer -> Kafka -> consumer -> OpenSearch) -> Sigma + UEBA + scoring
    -> correlation -> scenario evaluation

    python scripts/rebuild.py            (needs `docker compose up -d`)
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def run(*args, **kw):
    print(f"\n$ {' '.join(args)}", flush=True)
    return subprocess.run([PY, "-m", *args], cwd=ROOT, check=True, **kw)


def main():
    run("soc.simulator.generate")
    # empty the topics first: a new consumer group reads from the earliest offset, so old
    # messages (e.g. from the load test) would be indexed again as duplicates
    sys.path.insert(0, str(ROOT))
    from eval.throughput_test import fresh_topics
    fresh_topics()
    consumer = subprocess.Popen([PY, "-m", "soc.pipeline.consumer", "--reset", "--idle-exit", "10",
                                 "--group", f"rebuild-{int(time.time())}"], cwd=ROOT,
                                stdout=subprocess.PIPE, text=True)
    time.sleep(4)
    run("soc.pipeline.producer", "--speed", "0")
    out, _ = consumer.communicate(timeout=900)
    print(json.dumps(json.loads(out[out.index("{"):])["indexed"]))
    time.sleep(3)                                   # let OpenSearch refresh
    run("soc.detection.sigma_rules", stdout=subprocess.DEVNULL)
    run("soc.detection.scoring", stdout=subprocess.DEVNULL)
    run("soc.correlation.correlate")
    run("eval.correlation_eval")


if __name__ == "__main__":
    main()
