#!/usr/bin/env bash
# Starts the SOC Copilot inside the codespace (devcontainer.json "postStartCommand", i.e. on every start).
# Runs in the background so the codespace finishes starting; output goes to the log below.
# Safe to run again by hand: does nothing that is already running.
set -u
cd "$(dirname "$0")/../.."          # Week14/soc_copilot
LOG=/tmp/soc-copilot.log
PORT=8014

[ -f web/dist/index.html ] || { echo "NOT started - web/dist missing. Run: bash deploy/codespaces/setup.sh"; exit 0; }

# 1. secrets from the codespace (GitHub > Settings > Codespaces > Secrets). Commands run through
#    `gh codespace ssh` do not get them, so read the secrets file (base64). Only names are printed.
SECRETS_FILE=/workspaces/.codespaces/shared/.env-secrets
if [ -f "$SECRETS_FILE" ]; then
  while IFS= read -r line; do
    key="${line%%=*}"
    case "$key" in
      LLM_API_KEY|LLM_FALLBACK_API_KEY|SOC_LLM_API_KEY)
        [ -n "${!key:-}" ] || export "$key=$(printf '%s' "${line#*=}" | base64 -d)" ;;
    esac
  done < "$SECRETS_FILE"
fi
# A Week14-only key wins over the shared LLM_API_KEY (Week13's codespace uses that name too)
[ -n "${SOC_LLM_API_KEY:-}" ] && export LLM_API_KEY="$SOC_LLM_API_KEY"
[ -n "${LLM_API_KEY:-}" ] || echo "warning: LLM_API_KEY is not set - saved investigations still show; new ones will fail"

# 2. LLM routing (the same free-tier chain as on the laptop)
export LLM_BASE_URL="${LLM_BASE_URL:-https://generativelanguage.googleapis.com/v1beta/openai/}"
export LLM_MODEL="${LLM_MODEL:-gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest}"
export LLM_ROMAN_URDU_MODEL="${LLM_ROMAN_URDU_MODEL:-gemini-3.5-flash-lite}"
if [ -n "${LLM_FALLBACK_API_KEY:-}" ]; then
  export LLM_FALLBACK_BASE_URL="${LLM_FALLBACK_BASE_URL:-https://api.groq.com/openai/v1}"
  export LLM_FALLBACK_MODEL="${LLM_FALLBACK_MODEL:-openai/gpt-oss-120b}"
fi

# 3. containers (they stop when the codespace sleeps)
for _ in $(seq 1 45); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker compose up -d redpanda opensearch grafana >/dev/null 2>&1
for _ in $(seq 1 90); do curl -fs localhost:9200/_cluster/health >/dev/null 2>&1 && break; sleep 2; done

# proposals from the saved investigations if the playbook DB is empty (no-op otherwise)
python scripts/seed_playbooks.py >>"$LOG" 2>&1 || true

# 4. already running?
if curl -fs "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
  echo "SOC Copilot already running on port $PORT"; exit 0
fi

# 5. start the API (it also serves the React app at /)
export PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
setsid nohup python -m uvicorn soc.api.main:app --host 0.0.0.0 --port "$PORT" >>"$LOG" 2>&1 < /dev/null &
for _ in $(seq 1 60); do
  if curl -fs "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    echo "SOC Copilot running on port $PORT (log: $LOG)"; exit 0
  fi
  sleep 2
done
echo "SOC Copilot did not answer within 2 minutes - see $LOG"
