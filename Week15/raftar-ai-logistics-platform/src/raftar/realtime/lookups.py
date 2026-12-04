"""Small lookup tables the live service needs, distilled once from the Day 2 order history.

The live predictor must build the same features the Day 2 ETA and COD models were trained on.
Most of them come from the order itself (distance, hour, value); the rest are historical
aggregates (a rider's past speed, a hex's past COD refusal rate, typical kitchen wait).
Those aggregates are computed here from `day2_order_features.parquet` and written to a
small JSON file, so the service image does not need the 500k-row parquet.

Run: python -m raftar.realtime.lookups
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.simulation.lahore_hubs import (
    HUB_SPECS,
    generate_hubs_df,
    generate_riders_df,
)

LOOKUPS_PATH = settings.processed_dir / "day5_live_lookups.json"


def build_live_lookups() -> dict:
    df = pd.read_parquet(settings.processed_dir / "day2_order_features.parquet")
    train = df[df["split"] == "train"]

    hubs = {}
    for hub_id, name, zone, lat, lon, cap_hr, demand_wt, _ in HUB_SPECS:
        h = train[train["hub_id"] == hub_id]
        cells = h["h3_res8"].value_counts().head(60)
        hubs[hub_id] = {
            "name": name,
            "zone": zone,
            "lat": lat,
            "lon": lon,
            "capacity_orders_hr": cap_hr,
            "demand_weight": demand_wt,
            "pred_prep_mins": round(float(h["pred_prep_mins"].median()), 2),
            "circuity": round(float(h["circuity_ratio"].median()), 3),
            "area_name": str(h["area_name"].mode().iat[0]) if len(h) else zone,
            # Where this hub's customers actually are: the 60 busiest H3 res-8 cells and their share.
            "dropoff_cells": cells.index.tolist(),
            "dropoff_weights": (cells / cells.sum()).round(5).tolist(),
        }

    w = np.array([hubs[k]["demand_weight"] for k in hubs], dtype=float)
    for k, v in zip(hubs, w / w.sum()):
        hubs[k]["demand_weight"] = round(float(v), 5)

    last = df.sort_values("created_at").groupby("rider_id").tail(1)
    riders = {
        r.rider_id: [round(float(r.rider_hist_avg_mins), 2), round(float(r.rider_hist_late_rate), 4),
                     round(float(r.rider_hist_km_per_min), 4)]
        for r in last.itertuples()
    }

    rdf = generate_riders_df(generate_hubs_df())
    rider_meta = {r.rider_id: [r.home_hub_id, r.vehicle_type, r.experience_tier, round(float(r.base_lat), 6),
                               round(float(r.base_lon), 6)] for r in rdf.itertuples()}

    hex_cod = train.groupby("h3_res8")["hex_hist_cod_refusal_rate"].median().round(4).to_dict()
    traffic_by_hour = train.groupby("order_hour")["hist_traffic_index"].median().round(4)
    orders_by_hour = train.groupby("order_hour").size()

    payload = {
        "source": "day2_order_features.parquet (train split)",
        "hubs": hubs,
        "riders": riders,
        "rider_meta": rider_meta,
        "rider_defaults": [
            round(float(train["rider_hist_avg_mins"].median()), 2),
            round(float(train["rider_hist_late_rate"].median()), 4),
            round(float(train["rider_hist_km_per_min"].median()), 4),
        ],
        "hex_cod_refusal": hex_cod,
        "hex_cod_default": round(float(train["hex_hist_cod_refusal_rate"].median()), 4),
        "traffic_by_hour": {int(k): float(v) for k, v in traffic_by_hour.items()},
        "hourly_share": {int(k): round(float(v / orders_by_hour.sum()), 5) for k, v in orders_by_hour.items()},
        "cod_share": round(float((train["payment_method"] == "COD").mean()), 4),
        "order_value_quantiles": [int(x) for x in np.quantile(train["order_value_pkr"], np.linspace(0, 1, 41))],
        "address_conf_quantiles": [round(float(x), 3) for x in np.quantile(train["address_confidence"], np.linspace(0, 1, 41))],
    }
    LOOKUPS_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


if __name__ == "__main__":
    p = build_live_lookups()
    print(f"{len(p['hubs'])} hubs, {len(p['riders'])} riders, {len(p['hex_cod_refusal'])} hexes -> {LOOKUPS_PATH}")
