"""Demo: a live stream of the attack day, then detection and correlation.

  1. empty the topics and the payrah-* indices
  2. replay days 1-6 at full speed (history the baselines need)
  3. replay 24 Nov (the attack day) at --speed (default 600x: 24 h in ~2.5 min), so the
     live-ingest panels in Grafana and the app move
  4. run Sigma + UEBA + scoring, then correlation -> incidents

    python scripts/demo_live.py --speed 600
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
sys.path.insert(0, str(ROOT))


def step(msg):
    print(f"\n=== {msg}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--speed", type=float, default=600)
    a = ap.parse_args()
    from eval.throughput_test import fresh_topics
    from soc.pipeline import store
    step("reset topics and indices")
    fresh_topics()
    store.setup(store.client(), reset=True)
    consumer = subprocess.Popen([PY, "-m", "soc.pipeline.consumer", "--group", f"demo-{int(time.time())}",
                                 "--idle-exit", "20"], cwd=ROOT)
    time.sleep(4)
    step("history: 18-23 Nov at full speed")
    for day in ("2026-11-18", "2026-11-19", "2026-11-20", "2026-11-21", "2026-11-22", "2026-11-23"):
        subprocess.run([PY, "-m", "soc.pipeline.producer", "--day", day, "--speed", "0"], cwd=ROOT, check=True,
                       stdout=subprocess.DEVNULL)
    step(f"LIVE: 24 Nov at {a.speed:.0f}x (watch Grafana 'Live ingest' / app 'Live stream')")
    subprocess.run([PY, "-m", "soc.pipeline.producer", "--day", "2026-11-24", "--speed", str(a.speed)], cwd=ROOT,
                   check=True)
    consumer.wait(timeout=600)
    time.sleep(3)
    step("detection: Sigma + UEBA + scoring")
    subprocess.run([PY, "-m", "soc.detection.scoring"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    step("correlation -> incidents")
    subprocess.run([PY, "-m", "soc.correlation.correlate"], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
