"""Async OSRM route lookup for live orders (hub to customer), with a straight-line fallback."""

from __future__ import annotations

import os

import httpx

from raftar.realtime.predictor import haversine_km

OSRM_URL = os.getenv("OSRM_URL", "http://localhost:5000")


async def route(client: httpx.AsyncClient, a: tuple[float, float], b: tuple[float, float], circuity: float = 1.4) -> dict:
    """Road km, free-flow minutes and a [[lat, lon], ...] path from a to b. Points are (lat, lon)."""
    url = f"{OSRM_URL}/route/v1/driving/{a[1]},{a[0]};{b[1]},{b[0]}"
    try:
        resp = await client.get(url, params={"overview": "simplified", "geometries": "geojson"}, timeout=3.0)
        data = resp.json()
        if data.get("code") == "Ok" and data.get("routes"):
            r = data["routes"][0]
            path = [[round(lat, 6), round(lon, 6)] for lon, lat in r["geometry"]["coordinates"]]
            return {"km": round(r["distance"] / 1000.0, 3), "mins": round(r["duration"] / 60.0, 2), "path": path, "source": "osrm"}
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    km = haversine_km(a[0], a[1], b[0], b[1]) * circuity
    return {"km": round(km, 3), "mins": round(km / 0.42, 2), "path": [list(a), list(b)], "source": "straight_line"}
