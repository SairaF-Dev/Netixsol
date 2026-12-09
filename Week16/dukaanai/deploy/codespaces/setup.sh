#!/usr/bin/env bash
# Runs once when the codespace is created (devcontainer.json "onCreateCommand").
# 1. writes .env (a fresh random JWT secret; the Gemini key comes from the GEMINI_API_KEY Codespaces secret)
# 2. installs the app with pip (on the codespace itself: containers in a codespace cannot reach PyPI)
# 3. starts PostgreSQL in Docker, creates the tables, loads the 3 demo shops
# Never exits with an error: a failed onCreateCommand puts the codespace in a recovery container
# without Docker. If a step fails, run this script again by hand.
set -uo pipefail
cd "$(dirname "$0")/../.."          # Week16/dukaanai

echo "== 1/4 .env"
if [ -f .env ]; then
  echo "already there"
else
  sed -e "s/^JWT_SECRET=.*/JWT_SECRET=$(python -c 'import secrets; print(secrets.token_hex(32))')/" \
      -e "s/^ENVIRONMENT=.*/ENVIRONMENT=production/" \
      -e "/^GEMINI_API_KEY=/d" .env.example > .env
  echo "written (ENVIRONMENT=production: login cookies are https-only, which the codespace link is)"
fi

echo "== 2/4 Python packages"
python -m pip install --quiet -e ".[dev]" || echo "WARNING: pip install failed"

echo "== 3/4 PostgreSQL + tables"
for _ in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker compose up -d --wait db || echo "WARNING: database did not start"
python -m alembic upgrade head || echo "WARNING: migrations failed"

echo "== 4/4 demo shops (bill images are already in git, so they are not redrawn)"
python -m seed --no-images || echo "WARNING: seed failed - run: python -m seed --no-images"

echo "setup done"
exit 0
