# Stage 1: build the React analyst app (web/) into static files.
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# Stage 2: one runtime image for the Copilot API (which also serves the React app at "/"),
# the Streamlit backup app and the pipeline workers.
# Slim on purpose: no torch/transformers (DistilBERT, the autoencoder and the LSTM are trained
# offline; MITRE search falls back to TF-IDF without sentence-transformers).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PYTHONIOENCODING=utf-8
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-ci.txt pyproject.toml ./
RUN pip install -r requirements-ci.txt

COPY soc ./soc
COPY eval ./eval
COPY app ./app
COPY .streamlit ./.streamlit
COPY scripts ./scripts
COPY models ./models
COPY --from=web /web/dist ./web/dist
RUN pip install --no-deps -e . && mkdir -p data/replay data/processed data/raw data/geo reports

# run as a non-root user
RUN useradd -m soc && chown -R soc /app
USER soc

EXPOSE 8014 8501
CMD ["uvicorn", "soc.api.main:app", "--host", "0.0.0.0", "--port", "8014"]
