#!/usr/bin/env bash
# Runs once when the codespace is created (devcontainer.json "onCreateCommand").
# Builds what is not in git: the Lahore road graph for OSRM, and the real-time Docker image.
set -euo pipefail
cd "$(dirname "$0")/../.."          # Week15/raftar-ai-logistics-platform

for _ in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done

echo "== 1/3 Lahore road graph for OSRM (download Pakistan, clip Lahore, compile; about 5 minutes)"
python -m pip install --quiet requests tqdm
python scripts/prepare_osrm.py
rm -f data/raw/pakistan-latest.osm.pbf     # 150 MB, only needed for the clip

echo "== 2/3 real-time image (API, dispatcher, simulator)"
docker compose build api

echo "== 3/3 other images"
docker compose pull redis osrm prometheus grafana

echo "setup done"
