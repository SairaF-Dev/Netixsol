#!/usr/bin/env bash
# Runs once when the codespace is created (devcontainer.json "onCreateCommand").
# Builds what is not in git: the Lahore road graph for OSRM, and the real-time Docker image.
# Never exits with an error: a failed onCreateCommand puts the codespace in a recovery container
# without Docker. If a step fails, run this script again by hand.
set -uo pipefail
cd "$(dirname "$0")/../.."          # Week15/raftar-ai-logistics-platform

for _ in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done

echo "== 1/3 Lahore road graph for OSRM (download Pakistan, clip Lahore, compile; about 5 minutes)"
if [ -f data/osrm/lahore.osrm.mldgr ]; then
  echo "already built"
else
  python -m pip install --quiet requests tqdm
  python scripts/prepare_osrm.py && rm -f data/raw/pakistan-latest.osm.pbf   # 150 MB, only needed for the clip
fi

echo "== 2/3 real-time image (API, dispatcher, simulator)"
# Builds inside a codespace's Docker often cannot reach PyPI on the default bridge network
# (pip read timeouts), so build on the host network, and try a few times.
built=0
for attempt in 1 2 3; do
  if docker build --network host --build-arg PIP_DEFAULT_TIMEOUT=100 \
       -f docker/realtime.Dockerfile -t raftar-realtime:latest .; then
    built=1; break
  fi
  echo "build attempt $attempt failed, retrying"; sleep 10
done
[ "$built" = 1 ] || echo "WARNING: image not built - run: bash deploy/codespaces/setup.sh"

echo "== 3/3 other images"
docker compose pull redis osrm prometheus grafana || echo "WARNING: pull failed - start.sh will pull them"

echo "setup done"
exit 0
