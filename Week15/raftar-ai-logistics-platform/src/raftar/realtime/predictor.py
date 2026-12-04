"""Live ETA and COD-risk scoring with the trained Day 2 models.

Builds exactly the feature rows the Day 2 models were trained on (see `raftar.ml.features`),
using the order, the assigned rider, live hub load, and the historical lookups from
`day5_live_lookups.json`. The P10/P50/P90 ETA uses the same conformal offsets as Day 2.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import h3
import joblib
import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.ml.eta_range import format_customer_eta_range

COD_FEATURES = [
    "order_value_pkr", "is_high_value_cod", "address_confidence", "is_messy_address", "eta_p50_mins",
    "eta_p90_mins", "eta_uncertainty_mins", "promised_eta_mins", "pred_delay_p50_mins", "pred_delay_p90_mins",
    "road_distance_km", "circuity_ratio", "order_hour", "is_late_night", "is_rain", "is_ramadan",
    "is_iftar_window", "is_sale_day", "hub_load_ratio", "hex_hist_cod_refusal_rate", "area_name",
]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def cod_tier(prob: float) -> tuple[str, str]:
    """Same thresholds as Day 2 (`raftar.ml.cod_risk.assign_risk_tier_and_action`), worded for the ops screen."""
    if prob >= 0.17:
        return "CRITICAL", "Ask for prepayment or a verification call before dispatch"
    if prob >= 0.11:
        return "HIGH", "Offer PKR 100 off to prepay, or a quieter time slot"
    if prob >= 0.06:
        return "MEDIUM", "Send an OTP confirmation and check the map pin"
    return "LOW", "Dispatch as normal"


@dataclass
class EtaEstimate:
    p10: float
    p50: float
    p90: float
    banner: str


class LivePredictor:
    def __init__(self, lookups_path=None, models_dir=None) -> None:
        lookups_path = lookups_path or settings.processed_dir / "day5_live_lookups.json"
        models_dir = models_dir or settings.models_day2_dir
        self.lk = json.loads(Path(lookups_path).read_text(encoding="utf-8"))
        self.q = {q: joblib.load(models_dir / f"eta_quantile_{q}.joblib") for q in ("p10", "p50", "p90")}
        self.eta_features = list(self.q["p50"].feature_name_)  # the exact training column order
        metrics = json.loads((settings.processed_dir / "day2_quantile_eta_metrics.json").read_text(encoding="utf-8"))
        self.offsets = metrics["conformal_offsets_mins"]
        cod = joblib.load(models_dir / "cod_risk_lgbm_calibrated.joblib")
        self.cod_model, self.cod_cal = cod["model"], cod["calibrator"]
        self.area_categories = list(self.cod_model.booster_.pandas_categorical[0]) if self.cod_model.booster_.pandas_categorical else None

    # ------------------------------------------------------------------ features
    def _time_feats(self, now: datetime, is_rain: bool) -> dict:
        hour = now.hour
        dow = (now.weekday() + 1) % 7  # Postgres DOW, 0 = Sunday, as in training
        return {
            "order_hour": hour,
            "hour_sin": math.sin(2 * math.pi * hour / 24),
            "hour_cos": math.cos(2 * math.pi * hour / 24),
            "day_of_week": dow,
            "is_weekend": int(dow in (5, 6, 0)),
            "is_ramadan": 0, "is_iftar_window": 0, "is_sehri_window": 0, "is_sale_day": 0,
            "is_late_night": int(hour in (23, 0, 1, 2)),
            "is_rain": int(is_rain),
            "hist_traffic_index": self.lk["traffic_by_hour"].get(str(hour), 1.0),
        }

    def eta_rows(self, jobs: list[dict], now: datetime, is_rain: bool = False) -> pd.DataFrame:
        """One feature row per (order, rider) pair. Each job carries the order, the rider and live context."""
        tf = self._time_feats(now, is_rain)
        rows = []
        for j in jobs:
            hub = self.lk["hubs"][j["hub_id"]]
            hist = self.lk["riders"].get(j["rider_id"], self.lk["rider_defaults"])
            straight = haversine_km(hub["lat"], hub["lon"], j["drop_lat"], j["drop_lon"])
            road = j.get("road_km") or straight * hub["circuity"]
            base_mins = j.get("road_mins") or road / 0.42  # OSRM free-flow, ~25 km/h if OSRM is not reachable
            cap = max(hub["capacity_orders_hr"] * (0.82 if is_rain else 1.0), 20.0)
            rows.append({
                **tf,
                "road_distance_km": road,
                "straight_line_km": straight,
                "circuity_ratio": road / max(straight, 0.05),
                "osrm_base_mins": base_mins,
                "address_confidence": j["address_confidence"],
                "pred_prep_mins": hub["pred_prep_mins"],
                "hub_load_ratio": j.get("hub_orders_hour", 0) / cap,
                "rider_hist_avg_mins": hist[0],
                "rider_hist_late_rate": hist[1],
                "rider_hist_km_per_min": hist[2],
                "stops_before": j.get("stops_before", 0),
                "hub_id": j["hub_id"],
                "vehicle_type": j.get("vehicle_type", "125cc_motorbike"),
                "experience_tier": j.get("experience_tier", "standard"),
            })
        X = pd.DataFrame(rows)[self.eta_features]
        for c in ("hub_id", "vehicle_type", "experience_tier"):
            X[c] = X[c].astype("category")
        return X

    def predict_eta(self, jobs: list[dict], now: datetime, is_rain: bool = False) -> list[EtaEstimate]:
        if not jobs:
            return []
        X = self.eta_rows(jobs, now, is_rain)
        pre = "rain_" if is_rain else ""
        p = {q: self.q[q].predict(X) + self.offsets.get(f"{pre}{q}", self.offsets.get(q, 0.0)) for q in self.q}
        out = []
        for i in range(len(X)):
            p10, p50, p90 = sorted((float(p["p10"][i]), float(p["p50"][i]), float(p["p90"][i])))
            out.append(EtaEstimate(round(p10, 1), round(p50, 1), round(p90, 1), format_customer_eta_range(p50, p90, is_rain)))
        return out

    # ------------------------------------------------------------------ COD risk
    def cod_risk(self, order: dict, eta: EtaEstimate, X_row: pd.Series) -> tuple[float, str, str]:
        hub = self.lk["hubs"][order["hub_id"]]
        cell = h3.latlng_to_cell(order["drop_lat"], order["drop_lon"], 8)
        promised = 11.5 + float(X_row["straight_line_km"]) * 3.15  # the legacy straight-line promise (Day 1)
        row = {
            "order_value_pkr": order["order_value_pkr"],
            "is_high_value_cod": int(order["order_value_pkr"] > 4500),
            "address_confidence": order["address_confidence"],
            "is_messy_address": int(order["address_confidence"] < 0.50),
            "eta_p50_mins": eta.p50, "eta_p90_mins": eta.p90, "eta_uncertainty_mins": eta.p90 - eta.p50,
            "promised_eta_mins": promised,
            "pred_delay_p50_mins": eta.p50 - promised, "pred_delay_p90_mins": eta.p90 - promised,
            "road_distance_km": float(X_row["road_distance_km"]), "circuity_ratio": float(X_row["circuity_ratio"]),
            "order_hour": int(X_row["order_hour"]), "is_late_night": int(X_row["order_hour"] in (23, 0, 1, 2)),
            "is_rain": int(X_row["is_rain"]), "is_ramadan": 0, "is_iftar_window": 0, "is_sale_day": 0,
            "hub_load_ratio": float(X_row["hub_load_ratio"]),
            "hex_hist_cod_refusal_rate": self.lk["hex_cod_refusal"].get(cell, self.lk["hex_cod_default"]),
            "area_name": hub["area_name"],
        }
        X = pd.DataFrame([row])[COD_FEATURES]
        X["area_name"] = pd.Categorical(X["area_name"], categories=self.area_categories) if self.area_categories \
            else X["area_name"].astype("category")
        raw = float(self.cod_model.predict_proba(X)[:, 1][0])
        prob = float(np.clip(self.cod_cal.predict([raw])[0], 0.0, 1.0))
        tier, action = cod_tier(prob)
        return round(prob, 4), tier, action
