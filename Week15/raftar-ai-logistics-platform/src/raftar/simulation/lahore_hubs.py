"""Definitions of 15 RaftarExpress Lahore hubs, zone profiles, and 800 fleet riders."""

from __future__ import annotations

import numpy as np
import pandas as pd

from raftar.spatial.h3_grid import assign_h3_columns

# 15 Dark Stores / Fulfillment Hubs across Lahore
HUB_SPECS = [
    ("HUB_GUL", "Gulberg Central Hub", "Gulberg III", 31.5108, 74.3452, 220, 0.115, 0.032),
    ("HUB_JHR", "Johar Town Expo Hub", "Johar Town", 31.4692, 74.2735, 240, 0.135, 0.052),
    ("HUB_DH5", "DHA Phase 5 Hub", "DHA Phase 5", 31.4628, 74.4092, 190, 0.092, 0.025),
    ("HUB_DH3", "DHA Y-Block Hub", "DHA Phase 3", 31.4738, 74.3758, 185, 0.085, 0.026),
    ("HUB_MDL", "Model Town Link Hub", "Model Town", 31.4832, 74.3262, 170, 0.075, 0.030),
    ("HUB_AIT", "Allama Iqbal Town Hub", "Allama Iqbal Town", 31.5128, 74.2852, 175, 0.082, 0.055),
    ("HUB_WPD", "Wapda Town Hub", "Wapda Town", 31.4355, 74.2650, 155, 0.074, 0.050),
    ("HUB_TWN", "Township Peco Hub", "Township", 31.4512, 74.3102, 150, 0.062, 0.058),
    ("HUB_GDN", "Garden & Faisal Hub", "Garden Town", 31.4985, 74.3165, 150, 0.058, 0.035),
    ("HUB_SHD", "Shadman Jail Rd Hub", "Shadman", 31.5405, 74.3318, 145, 0.052, 0.038),
    ("HUB_CNT", "Cavalry Cantt Hub", "Cantt", 31.5365, 74.3835, 140, 0.048, 0.029),
    ("HUB_SMN", "Samanabad Mor Hub", "Samanabad", 31.5352, 74.2985, 130, 0.038, 0.062),
    ("HUB_GRV", "Gulshan-e-Ravi Hub", "Gulshan-e-Ravi", 31.5518, 74.2802, 120, 0.032, 0.068),
    ("HUB_MGH", "Mughalpura Canal Hub", "Mughalpura", 31.5688, 74.3660, 115, 0.028, 0.074),
    ("HUB_ANK", "Anarkali Old City Hub", "Anarkali", 31.5682, 74.3112, 110, 0.024, 0.078),
]


def generate_hubs_df() -> pd.DataFrame:
    """Create DataFrame of 15 RaftarExpress hubs with H3 Resolutions 7, 8, 9."""
    rows = []
    for hub_id, name, zone, lat, lon, cap_hr, demand_wt, base_refusal in HUB_SPECS:
        rows.append(
            {
                "hub_id": hub_id,
                "name": name,
                "zone": zone,
                "lat": lat,
                "lon": lon,
                "capacity_orders_hr": cap_hr,
                "demand_weight": demand_wt,
                "base_cod_refusal": base_refusal,
            }
        )
    df = pd.DataFrame(rows)
    df["demand_weight"] = df["demand_weight"] / df["demand_weight"].sum()
    return assign_h3_columns(df, lat_col="lat", lon_col="lon", resolutions=(7, 8, 9))


def generate_riders_df(hubs_df: pd.DataFrame, n_riders: int = 800, seed: int = 42) -> pd.DataFrame:
    """
    Create 800 riders assigned across the 15 hubs.
    Rapidly growing suburbs (Johar Town, Wapda Town, DHA Phase 5) intentionally have slightly
    tighter rider-to-demand ratios to reflect realistic peak supply-demand deficits.
    """
    rng = np.random.default_rng(seed)

    # Slight supply allocation lag vs demand in outer fast-growing zones
    supply_weights = hubs_df["demand_weight"].to_numpy().copy()
    for i, z in enumerate(hubs_df["zone"]):
        if z in ("Johar Town", "Wapda Town", "DHA Phase 5"):
            supply_weights[i] *= 0.82
        elif z in ("Gulberg III", "Model Town", "Shadman"):
            supply_weights[i] *= 1.15
    supply_weights /= supply_weights.sum()

    counts = np.floor(supply_weights * n_riders).astype(int)
    remainder = n_riders - int(counts.sum())
    top_idx = np.argsort(-supply_weights)[:remainder]
    counts[top_idx] += 1

    vehicles = ["70cc_motorbike", "125cc_motorbike", "electric_bike"]
    veh_probs = [0.68, 0.25, 0.07]
    tiers = ["veteran", "standard", "rookie"]
    tier_probs = [0.28, 0.50, 0.22]
    shifts = ["lunch_dinner_split", "day_shift", "evening_peak", "late_sehri_shift"]
    shift_probs = [0.38, 0.24, 0.28, 0.10]

    rows = []
    rider_num = 1
    for hub_row, cnt in zip(hubs_df.itertuples(index=False), counts):
        for _ in range(cnt):
            # Base waiting position within ~1.4 km of home hub
            dlat = float(rng.normal(0.0, 0.008))
            dlon = float(rng.normal(0.0, 0.009))
            rows.append(
                {
                    "rider_id": f"RDR_{rider_num:04d}",
                    "home_hub_id": hub_row.hub_id,
                    "vehicle_type": str(rng.choice(vehicles, p=veh_probs)),
                    "experience_tier": str(rng.choice(tiers, p=tier_probs)),
                    "shift_pattern": str(rng.choice(shifts, p=shift_probs)),
                    "base_lat": round(float(hub_row.lat) + dlat, 6),
                    "base_lon": round(float(hub_row.lon) + dlon, 6),
                }
            )
            rider_num += 1

    riders_df = pd.DataFrame(rows)
    return assign_h3_columns(riders_df, lat_col="base_lat", lon_col="base_lon", resolutions=(7, 8, 9))
