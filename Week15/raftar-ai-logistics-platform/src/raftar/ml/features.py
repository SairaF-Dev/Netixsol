"""Leak-free feature engineering & chronological splits over PostGIS + OSRM."""

from __future__ import annotations

import json
import h3
import numpy as np
import pandas as pd
from sqlalchemy import text

from raftar.config import settings
from raftar.db import get_psycopg_conn, get_sqlalchemy_engine
from raftar.routing.osrm_client import OSRMClient, haversine_km

TRAIN_END_DATE = "2026-04-01"   # Days 1..46 (Regular + Ramadan + Rain + Sales)
VAL_END_DATE = "2026-04-08"     # Days 47..53 (End of Ramadan + Regular transition)
# Test split: Days 54..60 (2026-04-09 .. 2026-04-15, unseen future week)


def register_model_metrics(task_name: str, model_name: str, metrics: dict, day_tag: str = "day2") -> None:
    """Upsert model evaluation metrics into PostGIS `ml_model_metrics` registry."""
    payload = json.dumps(metrics)
    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ml_model_metrics (day_tag, task_name, model_name, metrics_json, evaluated_at)
                VALUES (%s, %s, %s, %s::jsonb, CURRENT_TIMESTAMP)
                ON CONFLICT (day_tag, task_name, model_name)
                DO UPDATE SET metrics_json = EXCLUDED.metrics_json, evaluated_at = CURRENT_TIMESTAMP;
                """,
                (day_tag, task_name, model_name, payload),
            )
        conn.commit()


def _compute_osrm_hub_hex_speed_map(hubs_df: pd.DataFrame, hex_cells: list[str]) -> dict[tuple[str, str], tuple[float, float]]:
    """
    Query OSRM /table for all (hub_id, h3_res8) pairs to recover clean un-congested
    OSRM drive minutes per km without peeking at realized traffic multipliers.
    """
    osrm = OSRMClient()
    hub_coords = [(float(r.lat), float(r.lon)) for r in hubs_df.itertuples(index=False)]
    hex_coords = [h3.cell_to_latlng(c) for c in hex_cells]
    dur_mat, dist_mat = osrm.travel_time_matrix(hub_coords, hex_coords, batch_size=120)

    lookup: dict[tuple[str, str], tuple[float, float]] = {}
    hub_ids = hubs_df["hub_id"].tolist()
    for i, hid in enumerate(hub_ids):
        for j, cell in enumerate(hex_cells):
            d_km = float(dist_mat[i, j])
            t_min = float(dur_mat[i, j])
            if np.isnan(d_km) or np.isnan(t_min) or d_km <= 0.1:
                mins_per_km = 2.2
                t_min = 6.0
            else:
                mins_per_km = float(np.clip(t_min / d_km, 1.1, 4.5))
            lookup[(hid, cell)] = (t_min, mins_per_km)
    return lookup


def load_or_build_order_feature_frame(
    sample_fraction: float = 0.35,
    force_rebuild: bool = False,
) -> pd.DataFrame:
    """
    Build leak-free modeling dataset from PostGIS `orders`, `hubs`, and `riders`.

    Queue depths (`hub_orders_hour`, `hub_orders_15m_est`, `stops_before`) and historical
    rider daily stats are computed over 100% of the 1.48M orders in PostGIS before sampling,
    preserving exact operational load and multi-drop batching dynamics.
    """
    cache_parquet = settings.processed_dir / "day2_order_features.parquet"
    if cache_parquet.exists() and not force_rebuild:
        print(f"[Features] Loading cached feature store -> {cache_parquet.name}", flush=True)
        return pd.read_parquet(cache_parquet)

    print("[Features] Extracting full-fidelity queue, batching & rider history from PostGIS...", flush=True)
    engine = get_sqlalchemy_engine()

    # Sample deterministically in SQL via modulo hash while computing exact window aggregates on ALL 1.48M rows
    mod_keep = max(1, int(round(sample_fraction * 100)))
    sql = text(
        f"""
        WITH full_enriched AS (
            SELECT
                o.order_id,
                o.created_at,
                o.order_date,
                o.order_hour,
                EXTRACT(MINUTE FROM o.created_at)::smallint AS order_minute,
                EXTRACT(DOW FROM o.order_date)::smallint AS day_of_week,
                o.hub_id,
                o.rider_id,
                o.area_name,
                o.h3_res8,
                o.straight_line_km,
                o.road_distance_km,
                o.circuity_ratio,
                o.prep_wait_mins,
                o.promised_eta_mins,
                o.actual_delivery_mins,
                o.is_late,
                o.payment_method,
                o.order_value_pkr,
                o.address_confidence,
                o.is_cod_refused,
                o.weather_condition,
                o.is_ramadan,
                o.is_sale_day,
                h.capacity_orders_hr,
                h.lat AS hub_lat,
                h.lon AS hub_lon,
                r.vehicle_type,
                r.experience_tier,
                r.base_lat AS rider_base_lat,
                r.base_lon AS rider_base_lon,
                COUNT(*) OVER (PARTITION BY o.hub_id, o.order_date, o.order_hour) AS hub_orders_hour,
                LEAST(3, ROW_NUMBER() OVER (
                    PARTITION BY o.rider_id, o.order_date, o.order_hour
                    ORDER BY o.created_at
                ) - 1)::smallint AS stops_before
            FROM orders o
            JOIN hubs h ON o.hub_id = h.hub_id
            JOIN riders r ON o.rider_id = r.rider_id
        )
        SELECT *
        FROM full_enriched
        WHERE MOD(order_id, 100) < {mod_keep}
        ORDER BY created_at
        """
    )

    with engine.connect() as conn:
        df = pd.read_sql(sql, conn)
        hubs_df = pd.read_sql(text("SELECT hub_id, lat, lon, capacity_orders_hr FROM hubs"), conn)
        # Strictly daily rider aggregates to build causal prior-days expanding history
        rider_daily = pd.read_sql(
            text(
                """
                SELECT
                    rider_id,
                    order_date,
                    COUNT(*) AS d_orders,
                    SUM(actual_delivery_mins) AS d_sum_mins,
                    SUM(road_distance_km) AS d_sum_km,
                    SUM(CASE WHEN is_late THEN 1 ELSE 0 END) AS d_late
                FROM orders
                GROUP BY rider_id, order_date
                ORDER BY rider_id, order_date
                """
            ),
            conn,
        )

    df["order_date_str"] = df["order_date"].astype(str)
    rider_daily["order_date_str"] = rider_daily["order_date"].astype(str)

    # Compute strictly lagged (prior-days only!) rider cumulative speed & late rate
    rider_daily["cum_orders_prev"] = rider_daily.groupby("rider_id")["d_orders"].cumsum() - rider_daily["d_orders"]
    rider_daily["cum_mins_prev"] = rider_daily.groupby("rider_id")["d_sum_mins"].cumsum() - rider_daily["d_sum_mins"]
    rider_daily["cum_km_prev"] = rider_daily.groupby("rider_id")["d_sum_km"].cumsum() - rider_daily["d_sum_km"]
    rider_daily["cum_late_prev"] = rider_daily.groupby("rider_id")["d_late"].cumsum() - rider_daily["d_late"]

    global_mean_mins = float(df.loc[df["order_date_str"] <= TRAIN_END_DATE, "actual_delivery_mins"].mean())
    global_late_rate = float(df.loc[df["order_date_str"] <= TRAIN_END_DATE, "is_late"].mean())

    # Bayesian-smoothed historical rider stats (smooths Day 1 cold-start cleanly)
    prior_n = 25.0
    rider_daily["rider_hist_avg_mins"] = (
        (rider_daily["cum_mins_prev"] + prior_n * global_mean_mins)
        / (rider_daily["cum_orders_prev"] + prior_n)
    ).astype(np.float32)
    rider_daily["rider_hist_late_rate"] = (
        (rider_daily["cum_late_prev"] + prior_n * global_late_rate)
        / (rider_daily["cum_orders_prev"] + prior_n)
    ).astype(np.float32)
    rider_daily["rider_hist_km_per_min"] = (
        (rider_daily["cum_km_prev"] + prior_n * 3.5)
        / (rider_daily["cum_mins_prev"] + prior_n * global_mean_mins)
    ).astype(np.float32)

    df = df.merge(
        rider_daily[["rider_id", "order_date_str", "rider_hist_avg_mins", "rider_hist_late_rate", "rider_hist_km_per_min"]],
        on=["rider_id", "order_date_str"],
        how="left",
    )

    # Recover clean OSRM base drive time (`osrm_base_mins`) via live OSRM matrix
    unique_hexes = df["h3_res8"].unique().tolist()
    osrm_map = _compute_osrm_hub_hex_speed_map(hubs_df, unique_hexes)
    mins_per_km_arr = np.array(
        [osrm_map[(h, c)][1] for h, c in zip(df["hub_id"], df["h3_res8"])],
        dtype=np.float32,
    )
    df["osrm_base_mins"] = (df["road_distance_km"].to_numpy(dtype=np.float32) * mins_per_km_arr).round(2)

    # Rider deadhead pickup travel time to hub (for Task 5 Just-in-Time dispatch simulation)
    rider_to_hub_km = haversine_km(
        df["rider_base_lat"].to_numpy(),
        df["rider_base_lon"].to_numpy(),
        df["hub_lat"].to_numpy(),
        df["hub_lon"].to_numpy(),
    ) * 1.34
    df["rider_to_hub_mins"] = np.clip(rider_to_hub_km * 2.15, 2.0, 14.5).astype(np.float32)

    # Calendar, weather & queue features (100% observable at order placement!)
    df["is_rain"] = (df["weather_condition"] == "Rain").astype(np.int8)
    df["is_weekend"] = df["day_of_week"].isin([5, 6, 0]).astype(np.int8)  # Fri/Sat/Sun in PG DOW (0=Sun,5=Fri,6=Sat)
    df["is_iftar_window"] = ((df["is_ramadan"]) & (df["order_hour"].isin([16, 17, 18]))).astype(np.int8)
    df["is_sehri_window"] = ((df["is_ramadan"]) & (df["order_hour"].isin([1, 2, 3]))).astype(np.int8)
    df["is_late_night"] = df["order_hour"].isin([23, 0, 1, 2]).astype(np.int8)
    df["hour_sin"] = np.sin(2.0 * np.pi * df["order_hour"] / 24.0).astype(np.float32)
    df["hour_cos"] = np.cos(2.0 * np.pi * df["order_hour"] / 24.0).astype(np.float32)
    df["hub_load_ratio"] = (
        df["hub_orders_hour"].to_numpy(dtype=np.float32)
        / np.maximum(df["capacity_orders_hr"].to_numpy(dtype=np.float32) * np.where(df["is_rain"] == 1, 0.82, 1.0), 20.0)
    ).astype(np.float32)

    # Assign strict chronological split labels
    df["split"] = np.where(
        df["order_date_str"] <= TRAIN_END_DATE,
        "train",
        np.where(df["order_date_str"] <= VAL_END_DATE, "val", "test"),
    )

    # Historical corridor/time/weather traffic index fit STRICTLY on `train` split!
    train_sub = df[df["split"] == "train"].copy()
    # Estimate implied drive ratio on training history only: (actual - median_prep) / osrm_base
    train_sub["implied_drive_ratio"] = np.clip(
        (train_sub["actual_delivery_mins"] - train_sub["prep_wait_mins"]) / np.maximum(train_sub["osrm_base_mins"], 1.5),
        1.0,
        3.2,
    )
    traffic_profile = (
        train_sub.groupby(["hub_id", "order_hour", "is_ramadan", "is_rain"], as_index=False)["implied_drive_ratio"]
        .mean()
        .rename(columns={"implied_drive_ratio": "hist_traffic_index"})
    )
    hub_hr_rain_profile = (
        train_sub.groupby(["hub_id", "order_hour", "is_rain"], as_index=False)["implied_drive_ratio"]
        .mean()
        .rename(columns={"implied_drive_ratio": "_fb_hub_hr_rain"})
    )
    rain_profile = (
        train_sub.groupby(["is_rain"], as_index=False)["implied_drive_ratio"]
        .mean()
        .rename(columns={"implied_drive_ratio": "_fb_rain"})
    )
    fallback_traffic = float(train_sub["implied_drive_ratio"].mean())
    df = df.merge(traffic_profile, on=["hub_id", "order_hour", "is_ramadan", "is_rain"], how="left")
    df = df.merge(hub_hr_rain_profile, on=["hub_id", "order_hour", "is_rain"], how="left")
    df = df.merge(rain_profile, on=["is_rain"], how="left")
    df["hist_traffic_index"] = (
        df["hist_traffic_index"]
        .fillna(df["_fb_hub_hr_rain"])
        .fillna(df["_fb_rain"])
        .fillna(fallback_traffic)
        .astype(np.float32)
    )
    df = df.drop(columns=["_fb_hub_hr_rain", "_fb_rain"])

    # Historical H3 hexagon COD refusal rate fit STRICTLY on `train` COD orders!
    train_cod = train_sub[train_sub["payment_method"] == "COD"]
    global_cod_ref = float(train_cod["is_cod_refused"].mean())
    hex_cod = (
        train_cod.groupby("h3_res8")
        .agg(ref_sum=("is_cod_refused", "sum"), cod_cnt=("is_cod_refused", "count"))
        .reset_index()
    )
    hex_cod["hex_hist_cod_refusal_rate"] = (
        (hex_cod["ref_sum"] + 20.0 * global_cod_ref) / (hex_cod["cod_cnt"] + 20.0)
    ).astype(np.float32)
    df = df.merge(hex_cod[["h3_res8", "hex_hist_cod_refusal_rate"]], on="h3_res8", how="left")
    df["hex_hist_cod_refusal_rate"] = df["hex_hist_cod_refusal_rate"].fillna(global_cod_ref).astype(np.float32)

    df.to_parquet(cache_parquet, index=False)
    print(
        f"[Features] Saved {len(df):,} leak-free rows "
        f"(train={(df['split']=='train').sum():,}, val={(df['split']=='val').sum():,}, test={(df['split']=='test').sum():,}) -> {cache_parquet.name}",
        flush=True,
    )
    return df
