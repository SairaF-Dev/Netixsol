#!/usr/bin/env bash
# Runs once when the codespace is created (devcontainer.json "onCreateCommand").
# Rebuilds everything that is not in git: libraries, the React build, and the whole simulated week
# (simulate -> Kafka -> OpenSearch -> detection -> incidents). Event, alert and incident ids are
# content hashes, so they match the saved Copilot investigations that ARE in git.
set -euo pipefail
cd "$(dirname "$0")/../.."          # Week14/soc_copilot

echo "== 1/4 Python libraries (no torch: the heavy models are trained offline)"
python -m pip install --upgrade pip
python -m pip install -r requirements-ci.txt -e .

echo "== 2/4 React analyst app (web/dist)"
(cd web && npm ci --no-audit --no-fund && npm run build)

echo "== 3/4 Redpanda + OpenSearch + Grafana"
for _ in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker compose up -d redpanda opensearch grafana
for _ in $(seq 1 90); do curl -fs localhost:9200/_cluster/health >/dev/null 2>&1 && break; sleep 2; done

echo "== 4/4 the simulated week: stream, detect, correlate (about 3-5 minutes)"
python scripts/rebuild.py
python scripts/seed_playbooks.py     # proposals from the saved investigations

echo "setup done"
