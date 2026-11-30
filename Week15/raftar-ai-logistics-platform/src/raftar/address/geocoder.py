"""Hybrid Nominatim + OpenStreetMap Landmark Spatial Matcher with calibrated confidence score."""

from __future__ import annotations

from dataclasses import dataclass
import json
import time
import numpy as np
import pandas as pd
import requests
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from raftar.address.benchmark import LAHORE_AREAS, build_or_load_osm_gazetteer
from raftar.address.llm_parser import ParsedAddress
from raftar.config import settings
from raftar.routing.osrm_client import haversine_km


@dataclass
class GeocodeResult:
    """Output of hybrid Lahore geocoder with confidence score."""

    lat: float
    lon: float
    confidence: float
    source: str
    nominatim_lat: float | None = None
    nominatim_lon: float | None = None
    landmark_match_name: str | None = None
    landmark_similarity: float = 0.0


class HybridLahoreGeocoder:
    """
    Combines OpenStreetMap Nominatim structured/bounded search with a local
    Lahore OSM Landmark & Locality TF-IDF + spatial proximity index.
    """

    def __init__(self, enable_nominatim: bool = True) -> None:
        self.enable_nominatim = enable_nominatim
        self.gaz_df = build_or_load_osm_gazetteer()
        self.area_centers = {name: (lat, lon) for name, lat, lon, _ in LAHORE_AREAS}

        # Character n-gram TF-IDF over real Lahore OSM landmark names (robust to minor typos)
        self._vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(3, 5),
            lowercase=True,
        )
        self._gaz_matrix = self._vectorizer.fit_transform(
            self.gaz_df["name"].astype(str).tolist()
        )

        self.cache_path = settings.cache_dir / "nominatim_cache.json"
        self._nom_cache: dict[str, dict | None] = self._load_cache()
        self._last_req_ts = 0.0
        self._consecutive_timeouts = 0
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": settings.nominatim_user_agent})

    def _load_cache(self) -> dict[str, dict | None]:
        if self.cache_path.exists():
            try:
                return json.loads(self.cache_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
        return {}

    def _save_cache(self) -> None:
        self.cache_path.write_text(
            json.dumps(self._nom_cache, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _query_nominatim(self, query: str) -> dict | None:
        """Query OSM Nominatim bounded to Greater Lahore with polite 1.05s rate-limiting & cache."""
        q_key = query.strip().lower()
        if not q_key or not self.enable_nominatim or self._consecutive_timeouts >= 4:
            return None
        if q_key in self._nom_cache:
            return self._nom_cache[q_key]

        elapsed = time.monotonic() - self._last_req_ts
        if elapsed < 1.05:
            time.sleep(1.05 - elapsed)

        params = {
            "q": query,
            "format": "jsonv2",
            "limit": 1,
            "countrycodes": "pk",
            "viewbox": f"{settings.lahore_west},{settings.lahore_north},{settings.lahore_east},{settings.lahore_south}",
            "bounded": 1,
        }
        try:
            resp = self._session.get(
                f"{settings.nominatim_base_url.rstrip('/')}/search",
                params=params,
                timeout=6.0,
            )
            self._last_req_ts = time.monotonic()
            self._consecutive_timeouts = 0
            if resp.status_code == 200:
                items = resp.json()
                if items:
                    top = items[0]
                    hit = {
                        "lat": float(top["lat"]),
                        "lon": float(top["lon"]),
                        "category": top.get("category", ""),
                        "type": top.get("type", ""),
                        "importance": float(top.get("importance", 0.3)),
                        "addresstype": top.get("addresstype", ""),
                    }
                    self._nom_cache[q_key] = hit
                    self._save_cache()
                    return hit
        except requests.RequestException:
            self._consecutive_timeouts += 1

        self._nom_cache[q_key] = None
        self._save_cache()
        return None

    def _resolve_area_center(self, area_text: str | None) -> tuple[str | None, tuple[float, float] | None]:
        if not area_text:
            return None, None
        norm = area_text.strip().lower()
        for canonical, coords in self.area_centers.items():
            if canonical.lower() == norm or canonical.lower() in norm or norm in canonical.lower():
                return canonical, coords
        return None, None

    def _match_landmark(
        self,
        landmark_text: str | None,
        anchor_latlon: tuple[float, float] | None,
    ) -> tuple[pd.Series | None, float]:
        """Match parsed landmark text against Lahore OSM Gazetteer, spatially gated by area anchor."""
        if not landmark_text or len(landmark_text.strip()) < 3:
            return None, 0.0

        q_vec = self._vectorizer.transform([landmark_text.strip()])
        sims = cosine_similarity(q_vec, self._gaz_matrix).ravel()

        if anchor_latlon is not None:
            dists_km = haversine_km(
                anchor_latlon[0],
                anchor_latlon[1],
                self.gaz_df["lat"].to_numpy(),
                self.gaz_df["lon"].to_numpy(),
            )
            # Soft spatial penalty beyond 4.5 km from area center so common names (e.g. Jamia Masjid)
            # snap to the landmark inside the customer's actual neighborhood!
            spatial_weight = np.where(dists_km <= 4.5, 1.0, np.exp(-(dists_km - 4.5) / 3.0))
            scores = sims * spatial_weight
        else:
            scores = sims

        best_idx = int(np.argmax(scores))
        best_score = float(scores[best_idx])
        if best_score < 0.42:
            return None, best_score
        return self.gaz_df.iloc[best_idx], best_score

    def geocode(self, parsed: ParsedAddress) -> GeocodeResult:
        """
        Geocode a structured ParsedAddress via Nominatim + OSM Landmark spatial fusion
        and return calibrated coordinates + [0.0, 1.0] confidence score.
        """
        canonical_area, area_anchor = self._resolve_area_center(parsed.area)

        # 1. Nominatim lookup: query most specific available string + cached area fallback
        nom_hit = None
        nom_tier = "none"
        area_label = canonical_area or parsed.area
        if parsed.landmark and area_label:
            nom_hit = self._query_nominatim(f"{parsed.landmark}, {area_label}, Lahore")
            if nom_hit:
                nom_tier = "nominatim_landmark"
        elif parsed.block and area_label:
            nom_hit = self._query_nominatim(f"{parsed.block}, {area_label}, Lahore")
            if nom_hit:
                nom_tier = "nominatim_block"

        if nom_hit is None and area_label:
            nom_hit = self._query_nominatim(f"{area_label}, Lahore")
            if nom_hit:
                nom_tier = "nominatim_area"

        # Use Nominatim area/block hit to refine spatial anchor if canonical area wasn't in lookup
        effective_anchor = area_anchor
        if effective_anchor is None and nom_hit is not None:
            effective_anchor = (nom_hit["lat"], nom_hit["lon"])

        # 2. Local Lahore OSM Landmark Matcher
        lm_row, lm_sim = self._match_landmark(parsed.landmark, effective_anchor)

        # 3. Coordinate fusion & confidence calibration
        if nom_hit is not None and nom_tier == "nominatim_landmark" and lm_row is not None:
            agree_km = float(
                haversine_km(nom_hit["lat"], nom_hit["lon"], float(lm_row["lat"]), float(lm_row["lon"]))
            )
            if agree_km <= 0.25:
                lat = 0.55 * float(lm_row["lat"]) + 0.45 * nom_hit["lat"]
                lon = 0.55 * float(lm_row["lon"]) + 0.45 * nom_hit["lon"]
                conf = min(0.97, 0.86 + 0.11 * lm_sim)
                return GeocodeResult(
                    lat=lat,
                    lon=lon,
                    confidence=round(conf, 3),
                    source="nominatim+landmark_verified",
                    nominatim_lat=nom_hit["lat"],
                    nominatim_lon=nom_hit["lon"],
                    landmark_match_name=str(lm_row["name"]),
                    landmark_similarity=round(lm_sim, 3),
                )

        if lm_row is not None and lm_sim >= 0.52:
            # High-confidence local OSM landmark match inside target neighborhood
            has_house_street = 0.04 if (parsed.house or parsed.street) else 0.0
            area_bonus = 0.05 if effective_anchor is not None else 0.0
            conf = min(0.93, 0.68 + 0.20 * lm_sim + has_house_street + area_bonus)
            return GeocodeResult(
                lat=float(lm_row["lat"]),
                lon=float(lm_row["lon"]),
                confidence=round(conf, 3),
                source="osm_landmark_matched",
                nominatim_lat=nom_hit["lat"] if nom_hit else None,
                nominatim_lon=nom_hit["lon"] if nom_hit else None,
                landmark_match_name=str(lm_row["name"]),
                landmark_similarity=round(lm_sim, 3),
            )

        if nom_hit is not None and nom_tier in ("nominatim_landmark", "nominatim_block"):
            conf = 0.72 if nom_tier == "nominatim_landmark" else 0.61
            return GeocodeResult(
                lat=nom_hit["lat"],
                lon=nom_hit["lon"],
                confidence=conf,
                source=nom_tier,
                nominatim_lat=nom_hit["lat"],
                nominatim_lon=nom_hit["lon"],
                landmark_similarity=round(lm_sim, 3),
            )

        if lm_row is not None:
            return GeocodeResult(
                lat=float(lm_row["lat"]),
                lon=float(lm_row["lon"]),
                confidence=round(0.50 + 0.18 * lm_sim, 3),
                source="osm_landmark_fuzzy",
                landmark_match_name=str(lm_row["name"]),
                landmark_similarity=round(lm_sim, 3),
            )

        if nom_hit is not None:
            return GeocodeResult(
                lat=nom_hit["lat"],
                lon=nom_hit["lon"],
                confidence=0.40,
                source="nominatim_area_fallback",
                nominatim_lat=nom_hit["lat"],
                nominatim_lon=nom_hit["lon"],
            )

        if area_anchor is not None:
            return GeocodeResult(
                lat=area_anchor[0],
                lon=area_anchor[1],
                confidence=0.32,
                source="lahore_area_centroid",
            )

        return GeocodeResult(
            lat=settings.lahore_center_lat,
            lon=settings.lahore_center_lon,
            confidence=0.15,
            source="city_center_fallback",
        )
