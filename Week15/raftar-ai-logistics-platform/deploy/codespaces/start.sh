#!/usr/bin/env bash
# Starts RaftarExpress inside the codespace (devcontainer.json "postStartCommand", i.e. on every start).
# Brings up the stack, then runs a simulated evening in the background so visitors see a busy city:
# 800 riders, 25,000 orders a day, 6x speed, 17:00 to 23:00 in one real hour, then it starts again.
# Safe to run again by hand: does nothing that is already running.
set -u
cd "$(dirname "$0")/../.."          # Week15/raftar-ai-logistics-platform
LOG=/tmp/raftar-sim.log
PIDFILE=/tmp/raftar-sim.pid

[ -f data/osrm/lahore.osrm.mldgr ] || { echo "NOT started - road graph missing. Run: bash deploy/codespaces/setup.sh"; exit 0; }

# 1. the stack (containers stop when the codespace sleeps)
for _ in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker compose up -d redis osrm api dispatcher prometheus grafana >/dev/null 2>&1
for _ in $(seq 1 60); do curl -fs localhost:8015/health >/dev/null 2>&1 && break; sleep 2; done
curl -fs localhost:8015/health >/dev/null 2>&1 || { echo "API did not answer within 2 minutes - see: docker compose logs api"; exit 0; }

# 2. the simulated city, in a loop (skip if one is already running)
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "RaftarExpress running on port 8015, simulation already running (log: $LOG)"; exit 0
fi
setsid nohup bash -c '
  while true; do
    docker compose --profile sim run --rm simulator python -m raftar.realtime.fleet_sim \
      --api http://api:8015 --riders 800 --orders-per-day 25000 --speed 6 --minutes 60 \
      --start 2026-04-14T17:00:00
    sleep 5
  done' >>"$LOG" 2>&1 < /dev/null &
echo $! > "$PIDFILE"
echo "RaftarExpress running on port 8015, simulation started (log: $LOG)"
