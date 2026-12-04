"""Export tomorrow's demand forecast (Day 2 model, 24 h, H3 res-8) for the KPI page heatmap.

Run once after Day 2 (needs PostGIS):  python -m raftar.realtime.demand_export

Reads the latest forecast origin in `h3_demand_forecasts_24h` and writes
`src/raftar/realtime/static/demand_tomorrow.json`: each hexagon's outline, its forecast for every
hour and in total, and the citywide hourly forecast against what actually happened. The live
service only serves the file, so it needs no database.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import h3

from raftar.db import get_psycopg_conn

OUT = Path(__file__).parent / "static" / "demand_tomorrow.json"


def main() -> dict:
    with get_psycopg_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(forecast_origin) FROM h3_demand_forecasts_24h")
        origin = cur.fetchone()[0]
        cur.execute(
            """SELECT h3_res8, horizon_hr, lgbm_pred, actual_orders, seasonal_naive_pred
               FROM h3_demand_forecasts_24h WHERE forecast_origin = %s""",
            (origin,),
        )
        rows = cur.fetchall()

    cells: dict[str, list[float]] = defaultdict(lambda: [0.0] * 24)
    city_pred, city_actual, city_naive = [0.0] * 24, [0] * 24, [0.0] * 24
    for cell, hr, pred, actual, naive in rows:
        i = int(hr) - 1
        cells[cell][i] = round(float(pred), 2)
        city_pred[i] += float(pred)
        city_actual[i] += int(actual)
        city_naive[i] += float(naive)

    out_cells = []
    for cell, hourly in cells.items():
        total = sum(hourly)
        if total < 0.5:
            continue
        out_cells.append({
            "h3": cell,
            "boundary": [[round(lat, 5), round(lon, 5)] for lat, lon in h3.cell_to_boundary(cell)],
            "total": round(total, 1),
            "peak_hour": max(range(24), key=lambda i: hourly[i]),
            "hourly": [round(v, 1) for v in hourly],
        })
    out_cells.sort(key=lambda c: -c["total"])

    abs_err = sum(abs(p - a) for p, a in zip(city_pred, city_actual))
    data = {
        "day": origin.strftime("%Y-%m-%d"),
        "model": "Day 2 LightGBM (Tweedie), forecast made at midnight for the next 24 hours",
        "cells": out_cells,
        "city_hourly_pred": [round(v) for v in city_pred],
        "city_hourly_actual": city_actual,
        "city_hourly_naive": [round(v) for v in city_naive],
        "total_pred": round(sum(city_pred)),
        "total_actual": sum(city_actual),
        "citywide_hourly_error_pct": round(abs_err / max(1, sum(city_actual)) * 100, 1),
    }
    OUT.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"{len(out_cells)} hexagons, {data['total_pred']} orders forecast for {data['day']} "
          f"(actual {data['total_actual']}), {OUT.stat().st_size // 1024} KB")
    return data


if __name__ == "__main__":
    main()
