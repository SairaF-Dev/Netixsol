# Real-time services: API (uvicorn), dispatch worker and fleet simulator share this image.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 curl && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# docker/wheels* matches nothing normally. In a codespace, containers cannot reach PyPI, so
# deploy/codespaces/setup.sh downloads the wheels on the host first and they are installed offline.
COPY docker/requirements-realtime.txt docker/wheels* /tmp/build/
RUN if ls /tmp/build/*.whl >/dev/null 2>&1; \
    then pip install --no-cache-dir --no-index --find-links /tmp/build -r /tmp/build/requirements-realtime.txt; \
    else pip install --no-cache-dir -r /tmp/build/requirements-realtime.txt; fi

# Only the code the live services import; models and lookups are mounted or copied below.
COPY src/raftar/__init__.py src/raftar/config.py src/raftar/
COPY src/raftar/ml/__init__.py src/raftar/ml/eta_range.py src/raftar/ml/
COPY src/raftar/agents/__init__.py src/raftar/agents/plain_status.py src/raftar/agents/
COPY src/raftar/realtime/ src/raftar/realtime/
COPY data/processed/day5_live_lookups.json data/processed/day2_quantile_eta_metrics.json data/processed/
COPY models/day2/eta_quantile_p10.joblib models/day2/eta_quantile_p50.joblib models/day2/eta_quantile_p90.joblib \
     models/day2/cod_risk_lgbm_calibrated.joblib models/day2/
COPY models/day4/ppo_reposition_actor.json models/day4/

RUN useradd --create-home raftar && chown -R raftar /app
USER raftar
EXPOSE 8015 9101
CMD ["uvicorn", "raftar.realtime.api:app", "--host", "0.0.0.0", "--port", "8015"]
