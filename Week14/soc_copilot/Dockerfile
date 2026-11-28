# One runtime image for the Copilot API, the analyst app and the pipeline workers.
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
RUN pip install --no-deps -e . && mkdir -p data/replay data/processed data/raw data/geo reports

# run as a non-root user
RUN useradd -m soc && chown -R soc /app
USER soc

EXPOSE 8014 8501
CMD ["uvicorn", "soc.api.main:app", "--host", "0.0.0.0", "--port", "8014"]
