"""One place for paths, topics and env settings, so every module agrees on them."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATA = ROOT / "data"
RAW = DATA / "raw"
REPLAY = DATA / "replay"
PROCESSED = DATA / "processed"
GEO = DATA / "geo"
MODELS = ROOT / "models"
REPORTS = ROOT / "reports"

# one Kafka topic per source; the consumer reads all four
SOURCES = ("flows", "logs", "logins", "emails")
TOPICS = {s: f"payrah.{s}" for s in SOURCES}

# one OpenSearch index per source (ECS documents), plus alerts / incidents later
INDEX = {s: f"payrah-{s}" for s in SOURCES}

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:19092")
OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "http://localhost:9200")

SIM_SEED = int(os.getenv("SIM_SEED", "14"))
SIM_EMPLOYEES = int(os.getenv("SIM_EMPLOYEES", "50"))

# PayRah works in Pakistan time; events are stored in UTC
LOCAL_UTC_OFFSET_HOURS = 5
