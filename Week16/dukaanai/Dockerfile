# Image for the DukaanAI web app.
FROM python:3.11-slim

WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# LightGBM (forecasting) needs the OpenMP runtime, which the slim image does not have.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

# Install dependencies first: Docker caches this layer, so code changes rebuild fast.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install --no-cache-dir . && pip uninstall -y dukaanai && rm -rf app
ENV PYTHONPATH=/srv

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

# Run as a normal user, not root.
RUN useradd --create-home dukaan && mkdir -p /srv/var/uploads && chown -R dukaan /srv/var
USER dukaan

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
# On start: bring the database up to date (as admin), then serve the app (as the limited user).
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
