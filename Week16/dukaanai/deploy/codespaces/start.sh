#!/usr/bin/env bash
# Starts DukaanAI inside the codespace (devcontainer.json "postStartCommand", i.e. on every start).
# The database keeps its data between stops (Docker volume), so the demo shops and any sign-ups stay.
# Safe to run again by hand: does nothing that is already running.
set -u
cd "$(dirname "$0")/../.."          # Week16/dukaanai
LOG=/tmp/dukaanai.log
PIDFILE=/tmp/dukaanai.pid

# 1. the database (containers stop when the codespace sleeps)
for _ in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker compose up -d --wait db >/dev/null 2>&1 || { echo "database did not start - see: docker compose logs db"; exit 0; }

# 2. new migrations, if a git pull brought any
python -m alembic upgrade head >>"$LOG" 2>&1 || echo "WARNING: migrations failed (see $LOG)"

# 3. the web app (skip if it is already running)
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "DukaanAI already running on port 8016 (log: $LOG)"; exit 0
fi
setsid nohup python -m uvicorn app.main:app --host 0.0.0.0 --port 8016 --proxy-headers \
  --forwarded-allow-ips='*' >>"$LOG" 2>&1 < /dev/null &
echo $! > "$PIDFILE"
for _ in $(seq 1 30); do curl -fs localhost:8016/health >/dev/null 2>&1 && break; sleep 1; done
if ! curl -fs localhost:8016/health >/dev/null 2>&1; then
  echo "DukaanAI did not answer within 30 s - see $LOG"; exit 0
fi
echo "DukaanAI running on port 8016 (log: $LOG)"

# 4. warm up: the first dashboard of a shop trains its forecast (about 15 s on 2 cores) and then keeps it
#    in memory. Open each demo shop's dashboard once now, so visitors never wait for it.
for owner in ayesha@noor-boutique.example bilal@bilal-mobile.example rasheed@haji-bakers.example; do
  jar=$(mktemp)
  curl -fs -o /dev/null -c "$jar" -d "email=$owner&password=demo-pass-123" localhost:8016/login \
    && curl -fs -o /dev/null -b "$jar" localhost:8016/app && echo "  dashboard ready: $owner"
  rm -f "$jar"
done
