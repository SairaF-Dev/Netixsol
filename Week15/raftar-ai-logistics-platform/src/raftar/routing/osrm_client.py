"""OSRM Docker client and vectorized Haversine distance utilities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence
import numpy as np
import requests

from raftar.config import settings

EARTH_RADIUS_KM = 6371.0088


def haversine_km(
    lat1: np.ndarray | float,
    lon1: np.ndarray | float,
    lat2: np.ndarray | float,
    lon2: np.ndarray | float,
) -> np.ndarray | float:
    """Compute great-circle Haversine distance in kilometers (scalar or vectorized)."""
    lat1_r = np.radians(lat1)
    lon1_r = np.radians(lon1)
    lat2_r = np.radians(lat2)
    lon2_r = np.radians(lon2)

    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r

    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1_r) * np.cos(lat2_r) * np.sin(dlon / 2.0) ** 2
    c = 2.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    return EARTH_RADIUS_KM * c


@dataclass
class RouteResult:
    """Single origin-destination route result comparing road vs straight-line."""

    origin: tuple[float, float]
    destination: tuple[float, float]
    straight_line_km: float
    road_distance_km: float
    duration_mins: float
    circuity_ratio: float
    geometry_latlon: list[tuple[float, float]]


class OSRMClient:
    """HTTP client for OSRM routing and travel-time matrix endpoints."""

    def __init__(self, base_url: str | None = None, timeout: float = 30.0) -> None:
        self.base_url = (base_url or settings.osrm_base_url).rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    def is_healthy(self) -> bool:
        """Test OSRM service availability with a short Lahore Mall Rd query."""
        try:
            url = f"{self.base_url}/nearest/v1/driving/74.3587,31.5204"
            resp = self.session.get(url, timeout=5.0)
            return resp.status_code == 200 and resp.json().get("code") == "Ok"
        except requests.RequestException:
            return False

    def route(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        include_geometry: bool = True,
    ) -> RouteResult:
        """Query OSRM /route/v1/driving for shortest travel-time route and polyline."""
        coords = f"{origin_lon:.6f},{origin_lat:.6f};{dest_lon:.6f},{dest_lat:.6f}"
        params = {
            "overview": "full" if include_geometry else "false",
            "geometries": "geojson",
        }
        resp = self.session.get(
            f"{self.base_url}/route/v1/driving/{coords}",
            params=params,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("code") != "Ok" or not payload.get("routes"):
            raise RuntimeError(f"OSRM route failed: {payload}")

        best = payload["routes"][0]
        road_km = float(best["distance"]) / 1000.0
        duration_mins = float(best["duration"]) / 60.0
        straight_km = float(haversine_km(origin_lat, origin_lon, dest_lat, dest_lon))
        circuity = road_km / max(straight_km, 0.05)

        geom_latlon: list[tuple[float, float]] = []
        if include_geometry and "geometry" in best:
            geom_latlon = [( float(lat), float(lon) ) for lon, lat in best["geometry"]["coordinates"]]

        return RouteResult(
            origin=(origin_lat, origin_lon),
            destination=(dest_lat, dest_lon),
            straight_line_km=straight_km,
            road_distance_km=road_km,
            duration_mins=duration_mins,
            circuity_ratio=circuity,
            geometry_latlon=geom_latlon,
        )

    def travel_time_matrix(
        self,
        sources: Sequence[tuple[float, float]],
        destinations: Sequence[tuple[float, float]],
        batch_size: int = 100,
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Compute N x M travel-time (minutes) and road-distance (km) matrices via OSRM /table.

        Coordinates in `sources` and `destinations` are `(lat, lon)` tuples.
        Automatically chunks large destination sets to stay well within OSRM table limits.
        """
        n_src = len(sources)
        n_dst = len(destinations)
        durations_mins = np.full((n_src, n_dst), np.nan, dtype=np.float32)
        distances_km = np.full((n_src, n_dst), np.nan, dtype=np.float32)

        for src_start in range(0, n_src, batch_size):
            src_chunk = sources[src_start : src_start + batch_size]
            for dst_start in range(0, n_dst, batch_size):
                dst_chunk = destinations[dst_start : dst_start + batch_size]
                combined = list(src_chunk) + list(dst_chunk)
                coord_str = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in combined)

                src_indices = ";".join(str(i) for i in range(len(src_chunk)))
                dst_indices = ";".join(
                    str(i) for i in range(len(src_chunk), len(src_chunk) + len(dst_chunk))
                )
                params = {
                    "sources": src_indices,
                    "destinations": dst_indices,
                    "annotations": "duration,distance",
                }
                resp = self.session.get(
                    f"{self.base_url}/table/v1/driving/{coord_str}",
                    params=params,
                    timeout=self.timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                if data.get("code") != "Ok":
                    raise RuntimeError(f"OSRM table query failed: {data}")

                dur = np.array(data["durations"], dtype=np.float32) / 60.0
                dist = np.array(data["distances"], dtype=np.float32) / 1000.0
                durations_mins[
                    src_start : src_start + len(src_chunk),
                    dst_start : dst_start + len(dst_chunk),
                ] = dur
                distances_km[
                    src_start : src_start + len(src_chunk),
                    dst_start : dst_start + len(dst_chunk),
                ] = dist

        return durations_mins, distances_km
