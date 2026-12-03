"""Central configuration for RaftarExpress Week 15 Capstone Platform."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    """Platform-wide configuration shared across Days 1-5."""

    project_root: Path = PROJECT_ROOT
    data_dir: Path = PROJECT_ROOT / "data"
    raw_dir: Path = PROJECT_ROOT / "data" / "raw"
    osrm_dir: Path = PROJECT_ROOT / "data" / "osrm"
    cache_dir: Path = PROJECT_ROOT / "data" / "cache"
    processed_dir: Path = PROJECT_ROOT / "data" / "processed"
    reports_day1_dir: Path = PROJECT_ROOT / "reports" / "day1"
    maps_day1_dir: Path = PROJECT_ROOT / "reports" / "day1" / "maps"
    figures_day1_dir: Path = PROJECT_ROOT / "reports" / "day1" / "figures"
    reports_day2_dir: Path = PROJECT_ROOT / "reports" / "day2"
    figures_day2_dir: Path = PROJECT_ROOT / "reports" / "day2" / "figures"
    models_day2_dir: Path = PROJECT_ROOT / "models" / "day2"
    reports_day3_dir: Path = PROJECT_ROOT / "reports" / "day3"
    maps_day3_dir: Path = PROJECT_ROOT / "reports" / "day3" / "maps"
    figures_day3_dir: Path = PROJECT_ROOT / "reports" / "day3" / "figures"
    reports_day4_dir: Path = PROJECT_ROOT / "reports" / "day4"
    figures_day4_dir: Path = PROJECT_ROOT / "reports" / "day4" / "figures"
    models_day4_dir: Path = PROJECT_ROOT / "models" / "day4"
    sql_dir: Path = PROJECT_ROOT / "sql"

    # Greater Lahore Bounding Box (West, South, East, North)
    lahore_west: float = 74.14
    lahore_south: float = 31.32
    lahore_east: float = 74.52
    lahore_north: float = 31.66

    # Urban Core Lahore Bounding Box for dense OSMnx graph & POI extraction
    core_west: float = 74.20
    core_south: float = 31.38
    core_east: float = 74.47
    core_north: float = 31.63

    # Lahore Center (Mall Road / Canal)
    lahore_center_lat: float = 31.5204
    lahore_center_lon: float = 74.3587

    # Database & Routing URLs
    postgres_dsn: str = os.getenv(
        "POSTGRES_DSN",
        "postgresql://raftar:raftar_secret_pw@localhost:5432/raftar_logistics",
    )
    osrm_base_url: str = os.getenv("OSRM_BASE_URL", "http://localhost:5000")

    # LLM & Geocoding
    gemini_api_key: str = os.getenv("GEMINI_API_KEY") or os.getenv("Gemini_Api_Key") or ""
    gemini_model: str = (
        "gemini-3.8-flash"
        if os.getenv("GEMINI_MODEL", "gemini-3.8-flash") in ("", "gemini-2.5-flash")
        else os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    )
    nominatim_user_agent: str = os.getenv(
        "NOMINATIM_USER_AGENT", "raftar-express-lahore-capstone/1.0"
    )
    nominatim_base_url: str = os.getenv(
        "NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org"
    )

    def ensure_dirs(self) -> None:
        """Create required project directories if missing."""
        for directory in (
            self.raw_dir,
            self.osrm_dir,
            self.cache_dir,
            self.processed_dir,
            self.maps_day1_dir,
            self.figures_day1_dir,
            self.figures_day2_dir,
            self.models_day2_dir,
            self.maps_day3_dir,
            self.figures_day3_dir,
            self.reports_day4_dir,
            self.figures_day4_dir,
            self.models_day4_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
