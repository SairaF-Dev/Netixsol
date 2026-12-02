"""Vectorized 60-day (~1.5M orders) Lahore logistics simulator with fast PostGIS COPY loader."""

from __future__ import annotations

from datetime import date, timedelta
import io
import json
import time
import h3
import numpy as np
import pandas as pd
from tqdm import tqdm

from raftar.config import settings
from raftar.db import apply_sql_file, get_psycopg_conn
from raftar.routing.osmnx_graph import load_or_download_lahore_graph
from raftar.routing.osrm_client import OSRMClient, haversine_km
from raftar.simulation.lahore_hubs import generate_hubs_df, generate_riders_df

# Hourly demand profiles (24 hours: 00..23)
REGULAR_HOURLY_WEIGHTS = np.array(
    [
        0.018, 0.010, 0.006, 0.004, 0.004, 0.006,  # 00-05
        0.012, 0.020, 0.028, 0.035, 0.042, 0.062,  # 06-11
        0.088, 0.095, 0.072, 0.045, 0.042, 0.048,  # 12-17 (Lunch peak 12-14)
        0.062, 0.086, 0.096, 0.088, 0.062, 0.039,  # 18-23 (Dinner peak 19-22)
    ],
    dtype=np.float64,
)
REGULAR_HOURLY_WEIGHTS /= REGULAR_HOURLY_WEIGHTS.sum()

RAMADAN_HOURLY_WEIGHTS = np.array(
    [
        0.035, 0.045, 0.075, 0.068, 0.015, 0.005,  # 00-05 (Sehri peak 01-03)
        0.005, 0.008, 0.010, 0.014, 0.018, 0.022,  # 06-11 (Daytime fasting dip)
        0.025, 0.028, 0.035, 0.055, 0.115, 0.145,  # 12-17 (Massive Pre-Iftar surge 16-18)
        0.065, 0.038, 0.055, 0.068, 0.058, 0.041,  # 18-23 (Iftar dip at 18:30, post-Tarawih wave)
    ],
    dtype=np.float64,
)
RAMADAN_HOURLY_WEIGHTS /= RAMADAN_HOURLY_WEIGHTS.sum()

# Base traffic congestion curve by hour (00..23)
HOURLY_TRAFFIC_BASE = np.array(
    [
        1.02, 1.00, 1.00, 1.00, 1.00, 1.02,
        1.08, 1.22, 1.38, 1.28, 1.18, 1.24,
        1.32, 1.35, 1.28, 1.25, 1.34, 1.52,
        1.64, 1.58, 1.46, 1.32, 1.18, 1.08,
    ],
    dtype=np.float32,
)


def _prepare_spatial_dropoff_pool(
    hubs_df: pd.DataFrame,
    osrm: OSRMClient,
) -> pd.DataFrame:
    """
    Build a pool of real Lahore OSM road dropoff nodes assigned to nearest/catchment hubs,
    precomputing H3 indices (Res 7, 8, 9) and exact OSRM road distance & base drive minutes!
    """
    nodes_csv = settings.processed_dir / "lahore_road_nodes.csv"
    if not nodes_csv.exists():
        load_or_download_lahore_graph()
    nodes_df = pd.read_csv(nodes_csv)

    # Sample up to 3,500 well-distributed road nodes across Lahore for realistic dropoff anchors
    if len(nodes_df) > 3500:
        nodes_df = nodes_df.sample(n=3500, random_state=42).reset_index(drop=True)

    hub_lats = hubs_df["lat"].to_numpy()
    hub_lons = hubs_df["lon"].to_numpy()
    node_lats = nodes_df["lat"].to_numpy()
    node_lons = nodes_df["lon"].to_numpy()

    # Assign each node to its closest hub (with realistic max catchment <= 9 km)
    d_mat = haversine_km(
        node_lats[:, None],
        node_lons[:, None],
        hub_lats[None, :],
        hub_lons[None, :],
    )
    nearest_hub_idx = np.argmin(d_mat, axis=1)
    min_dist = d_mat[np.arange(len(nodes_df)), nearest_hub_idx]
    valid_mask = min_dist <= 9.5
    nodes_df = nodes_df.loc[valid_mask].reset_index(drop=True)
    nearest_hub_idx = nearest_hub_idx[valid_mask]

    nodes_df["hub_idx"] = nearest_hub_idx
    nodes_df["hub_id"] = hubs_df["hub_id"].to_numpy()[nearest_hub_idx]
    nodes_df["area_name"] = hubs_df["zone"].to_numpy()[nearest_hub_idx]
    nodes_df["h3_res7"] = [h3.latlng_to_cell(float(la), float(lo), 7) for la, lo in zip(nodes_df["lat"], nodes_df["lon"])]
    nodes_df["h3_res8"] = [h3.latlng_to_cell(float(la), float(lo), 8) for la, lo in zip(nodes_df["lat"], nodes_df["lon"])]
    nodes_df["h3_res9"] = [h3.latlng_to_cell(float(la), float(lo), 9) for la, lo in zip(nodes_df["lat"], nodes_df["lon"])]

    # Query OSRM matrix from all 15 hubs to all pool nodes in one fast batched call!
    hub_coords = [(float(r.lat), float(r.lon)) for r in hubs_df.itertuples(index=False)]
    dst_coords = [(float(r.lat), float(r.lon)) for r in nodes_df.itertuples(index=False)]
    print(f"[Simulator] Computing OSRM routing matrix: {len(hub_coords)} hubs x {len(dst_coords)} Lahore road nodes...")
    dur_mat, dist_mat = osrm.travel_time_matrix(hub_coords, dst_coords, batch_size=120)

    row_indices = nodes_df["hub_idx"].to_numpy()
    col_indices = np.arange(len(nodes_df))
    nodes_df["osrm_road_km"] = dist_mat[row_indices, col_indices]
    nodes_df["osrm_base_mins"] = dur_mat[row_indices, col_indices]

    # Clean any disconnected dead-end nodes
    nodes_df = nodes_df.dropna(subset=["osrm_road_km", "osrm_base_mins"])
    nodes_df = nodes_df[nodes_df["osrm_road_km"] > 0.15].reset_index(drop=True)
    return nodes_df


def run_simulation_and_load_postgis(
    days: int = 60,
    avg_daily_orders: int = 25000,
    seed: int = 202615,
) -> dict:
    """
    Generate 60 days of RaftarExpress operations (~1.5M orders, 800 riders, 15 hubs)
    and bulk-load into PostgreSQL + PostGIS via psycopg COPY.
    """
    t0 = time.perf_counter()
    sql_path = settings.sql_dir / "01_day1_foundation.sql"
    apply_sql_file(sql_path)

    osrm = OSRMClient()
    if not osrm.is_healthy():
        raise RuntimeError(
            f"OSRM service is not reachable at {settings.osrm_base_url}. "
            "Start it via `docker compose up -d osrm` after running `scripts/prepare_osrm.py`."
        )

    hubs_df = generate_hubs_df()
    riders_df = generate_riders_df(hubs_df, n_riders=800, seed=seed)
    pool_df = _prepare_spatial_dropoff_pool(hubs_df, osrm)

    # Group dropoff node indices and rider IDs per hub for O(1) vectorized sampling
    pool_by_hub: dict[str, pd.DataFrame] = {
        hid: grp.reset_index(drop=True) for hid, grp in pool_df.groupby("hub_id")
    }
    riders_by_hub: dict[str, np.ndarray] = {
        hid: grp["rider_id"].to_numpy() for hid, grp in riders_df.groupby("home_hub_id")
    }

    rng = np.random.default_rng(seed)
    start_date = date(2026, 2, 15)  # Spans pre-Ramadan, 30 days of Ramadan (Days 20..49), and post-Eid

    # Stratified rainy days (8 days across train Regular/Ramadan, val, and test) & mega-sale days (6 days)
    if days == 60:
        rain_day_offsets = {2, 11, 18, 24, 32, 41, 49, 57}
    else:
        n_rain = max(1, int(round(days * 8 / 60)))
        edges = np.linspace(0, days, n_rain + 1, dtype=int)
        rain_day_offsets = {
            int(rng.integers(edges[i], max(edges[i] + 1, edges[i + 1])))
            for i in range(n_rain)
        }
    sale_day_offsets = {4, 14, 25, 35, 46, 55} & set(range(days))

    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            # Truncate Day 1 operational tables cleanly for idempotent runs
            cur.execute("TRUNCATE TABLE orders, rider_daily_metrics, riders, hubs CASCADE;")

            # 1. Insert 15 Hubs
            for h in hubs_df.itertuples(index=False):
                cur.execute(
                    """
                    INSERT INTO hubs (hub_id, name, zone, lat, lon, h3_res7, h3_res8, h3_res9, capacity_orders_hr, geom)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography)
                    """,
                    (h.hub_id, h.name, h.zone, h.lat, h.lon, h.h3_res7, h.h3_res8, h.h3_res9, int(h.capacity_orders_hr), h.lon, h.lat),
                )

            # 2. Insert 800 Riders
            for r in riders_df.itertuples(index=False):
                cur.execute(
                    """
                    INSERT INTO riders (rider_id, home_hub_id, vehicle_type, experience_tier, shift_pattern,
                                        base_lat, base_lon, h3_res7, h3_res8, h3_res9, geom)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography)
                    """,
                    (
                        r.rider_id, r.home_hub_id, r.vehicle_type, r.experience_tier, r.shift_pattern,
                        r.base_lat, r.base_lon, r.h3_res7, r.h3_res8, r.h3_res9, r.base_lon, r.base_lat,
                    ),
                )

            # Drop secondary indexes on `orders` prior to bulk COPY for 5x faster ingestion
            for idx_name in (
                "idx_orders_date",
                "idx_orders_hour",
                "idx_orders_h3_res8",
                "idx_orders_area",
                "idx_orders_hub",
                "idx_orders_late_refused",
                "idx_orders_dropoff_geom",
            ):
                cur.execute(f"DROP INDEX IF EXISTS {idx_name};")
        conn.commit()

        # 3. Stream 60 days of orders + rider daily utilization via COPY
        next_order_id = 1_000_001
        total_orders = 0
        total_late = 0
        total_cod = 0
        total_cod_refused = 0

        hub_ids = hubs_df["hub_id"].to_numpy()
        hub_weights = hubs_df["demand_weight"].to_numpy()
        hub_lookup = hubs_df.set_index("hub_id").to_dict(orient="index")
        rider_shift_map = riders_df.set_index("rider_id")["shift_pattern"].to_dict()

        for day_idx in tqdm(range(days), desc=f"Simulating & loading {days} days into PostGIS"):
            cur_date = start_date + timedelta(days=day_idx)
            is_ramadan = 20 <= day_idx < 50
            is_rain_day = day_idx in rain_day_offsets
            is_sale_day = day_idx in sale_day_offsets
            dow = cur_date.weekday()  # 4=Fri, 5=Sat, 6=Sun

            # Daily volume multiplier (normalized so 60-day mean stays ~25,000/day)
            vol_mult = 0.89
            if dow in (4, 5, 6):
                vol_mult *= 1.12
            if is_sale_day:
                vol_mult *= 1.46
            if is_rain_day:
                vol_mult *= 1.18
            if is_ramadan:
                vol_mult *= 0.97

            n_day_orders = int(rng.normal(avg_daily_orders * vol_mult, avg_daily_orders * 0.025))
            n_day_orders = max(500, n_day_orders)

            hourly_probs = RAMADAN_HOURLY_WEIGHTS if is_ramadan else REGULAR_HOURLY_WEIGHTS
            chosen_hubs = rng.choice(hub_ids, size=n_day_orders, p=hub_weights)

            # Storm window on rainy days (e.g. 6 intense rain hours + scattered drizzle)
            rain_hours = set()
            if is_rain_day:
                rain_start = int(rng.choice([12, 14, 16, 18]))
                rain_hours = {(rain_start + h) % 24 for h in range(6)}

            order_buf = io.StringIO()
            rider_order_counts: dict[str, int] = {}
            rider_active_mins: dict[str, float] = {}
            rider_deadhead_mins: dict[str, float] = {}

            for hid in hub_ids:
                mask = chosen_hubs == hid
                cnt = int(mask.sum())
                if cnt == 0:
                    continue

                h_info = hub_lookup[hid]
                h_pool = pool_by_hub[hid]
                h_riders = riders_by_hub[hid]

                # Active rider turnout drops on rain days
                if is_rain_day and len(h_riders) > 5:
                    active_riders = h_riders[: max(5, int(len(h_riders) * 0.82))]
                else:
                    active_riders = h_riders

                hours = rng.choice(24, size=cnt, p=hourly_probs)
                mins = rng.integers(0, 60, size=cnt)
                secs = rng.integers(0, 60, size=cnt)

                node_idx = rng.integers(0, len(h_pool), size=cnt)
                sel_nodes = h_pool.iloc[node_idx]

                # Micro-jitter dropoff within ~35m of road node so homes sit along streets
                dlat = rng.normal(0.0, 0.00022, size=cnt)
                dlon = rng.normal(0.0, 0.00025, size=cnt)
                drop_lats = np.round(sel_nodes["lat"].to_numpy() + dlat, 6)
                drop_lons = np.round(sel_nodes["lon"].to_numpy() + dlon, 6)

                p_lat = float(h_info["lat"])
                p_lon = float(h_info["lon"])

                straight_km = np.maximum(0.25, haversine_km(p_lat, p_lon, drop_lats, drop_lons)).astype(np.float32)
                road_km = np.maximum(
                    straight_km * 1.03,
                    sel_nodes["osrm_road_km"].to_numpy(dtype=np.float32) * rng.uniform(0.96, 1.08, size=cnt).astype(np.float32),
                )
                circuity = road_km / straight_km
                base_drive_mins = sel_nodes["osrm_base_mins"].to_numpy(dtype=np.float32)

                # Traffic multiplier (hour + Ramadan pre-Iftar gridlock + rain slowdown)
                traffic = HOURLY_TRAFFIC_BASE[hours].copy()
                if is_ramadan:
                    iftar_mask = (hours == 17) | (hours == 18)
                    traffic[iftar_mask] *= 1.34
                is_raining_now = np.isin(hours, list(rain_hours))
                traffic = np.where(is_raining_now, traffic * rng.uniform(1.36, 1.56, size=cnt), traffic)
                traffic *= rng.uniform(0.92, 1.12, size=cnt).astype(np.float32)

                # Hub prep & rider queue wait (spikes when hourly demand exceeds hub / rider capacity)
                hr_counts = np.bincount(hours, minlength=24)
                overload_ratio = hr_counts[hours] / max(float(h_info["capacity_orders_hr"]) * (0.82 if is_rain_day else 1.0), 20.0)
                prep_wait = (
                    6.5
                    + 5.5 * np.maximum(0.0, overload_ratio - 0.65) ** 1.35
                    + (3.8 if is_sale_day else 0.0)
                    + rng.gamma(shape=2.0, scale=1.4, size=cnt)
                ).astype(np.float32)

                # Address confidence (lower in dense older neighborhoods, better in planned grid blocks)
                high_clarity_zone = h_info["zone"] in ("DHA Phase 5", "DHA Phase 3", "Model Town", "Gulberg III")
                alpha_c, beta_c = (6.5, 1.8) if high_clarity_zone else (4.2, 2.6)
                addr_conf = np.clip(rng.beta(alpha_c, beta_c, size=cnt), 0.18, 0.99).astype(np.float32)

                # Low address confidence adds rider phone-call & street-search time at doorstep!
                doorstep_search_mins = np.where(addr_conf < 0.55, (0.60 - addr_conf) * 14.5, 1.4).astype(np.float32)

                # Legacy RaftarExpress naive straight-line ETA vs real actual delivery time
                promised_eta = np.round(11.5 + straight_km * 3.15, 1).astype(np.float32)
                actual_mins = np.round(prep_wait + base_drive_mins * traffic + doorstep_search_mins, 1).astype(np.float32)
                eta_err = np.round(actual_mins - promised_eta, 1).astype(np.float32)
                is_late_arr = eta_err > 10.0

                # Payment method & order value (PKR)
                is_cod_arr = rng.random(size=cnt) < (0.64 if high_clarity_zone else 0.79)
                order_val = np.round(rng.lognormal(mean=7.65, sigma=0.58, size=cnt)).clip(350, 18000).astype(np.int32)

                # Logistic COD refusal probability driven by lateness, high basket value, messy address, rain, late hour
                base_ref = float(h_info["base_cod_refusal"])
                logit = (
                    np.log(base_ref / (1.0 - base_ref))
                    + 0.058 * np.maximum(0.0, eta_err - 8.0)
                    + 0.55 * (order_val > 4500)
                    + 0.85 * (addr_conf < 0.50)
                    + 0.38 * is_raining_now
                    + 0.32 * ((hours >= 23) | (hours <= 2))
                )
                cod_ref_prob = 1.0 / (1.0 + np.exp(-logit))
                refused_arr = np.where(is_cod_arr, rng.random(size=cnt) < cod_ref_prob, rng.random(size=cnt) < 0.002)

                assigned_riders = rng.choice(active_riders, size=cnt)

                # Accumulate rider shift utilization stats
                for rid, act_m, b_m in zip(assigned_riders, actual_mins, base_drive_mins):
                    rider_order_counts[rid] = rider_order_counts.get(rid, 0) + 1
                    rider_active_mins[rid] = rider_active_mins.get(rid, 0.0) + float(act_m) * 0.72
                    rider_deadhead_mins[rid] = rider_deadhead_mins.get(rid, 0.0) + float(b_m) * 0.48

                h3_7_arr = sel_nodes["h3_res7"].to_numpy()
                h3_8_arr = sel_nodes["h3_res8"].to_numpy()
                h3_9_arr = sel_nodes["h3_res9"].to_numpy()
                date_str = cur_date.isoformat()
                ram_str = "t" if is_ramadan else "f"
                sale_str = "t" if is_sale_day else "f"
                area_str = str(h_info["zone"])

                for k in range(cnt):
                    oid = next_order_id
                    next_order_id += 1
                    hr_i = int(hours[k])
                    ts_str = f"{date_str} {hr_i:02d}:{int(mins[k]):02d}:{int(secs[k]):02d}"
                    w_str = "Rain" if is_raining_now[k] else "Clear"
                    pay_str = "COD" if is_cod_arr[k] else "Prepaid"
                    late_s = "t" if is_late_arr[k] else "f"
                    ref_s = "t" if refused_arr[k] else "f"
                    d_lat = float(drop_lats[k])
                    d_lon = float(drop_lons[k])

                    order_buf.write(
                        f"{oid}\t{ts_str}\t{date_str}\t{hr_i}\t{hid}\t{assigned_riders[k]}\t{area_str}\t"
                        f"{p_lat:.6f}\t{p_lon:.6f}\t{d_lat:.6f}\t{d_lon:.6f}\t"
                        f"{h3_7_arr[k]}\t{h3_8_arr[k]}\t{h3_9_arr[k]}\t"
                        f"{straight_km[k]:.3f}\t{road_km[k]:.3f}\t{circuity[k]:.3f}\t{traffic[k]:.3f}\t"
                        f"{prep_wait[k]:.1f}\t{promised_eta[k]:.1f}\t{actual_mins[k]:.1f}\t{eta_err[k]:.1f}\t"
                        f"{late_s}\t{pay_str}\t{int(order_val[k])}\t{addr_conf[k]:.3f}\t{ref_s}\t"
                        f"{w_str}\t{ram_str}\t{sale_str}\tSRID=4326;POINT({d_lon:.6f} {d_lat:.6f})\n"
                    )

                total_orders += cnt
                total_late += int(is_late_arr.sum())
                total_cod += int(is_cod_arr.sum())
                total_cod_refused += int((is_cod_arr & refused_arr).sum())

            # Build daily rider utilization rows
            rider_buf = io.StringIO()
            rain_flag = "t" if is_rain_day else "f"
            ram_flag = "t" if is_ramadan else "f"
            for r_row in riders_df.itertuples(index=False):
                rid = r_row.rider_id
                oc = rider_order_counts.get(rid, 0)
                if oc == 0 and is_rain_day:
                    continue
                shift_hrs = 9.0 if r_row.shift_pattern == "lunch_dinner_split" else 8.0
                shift_mins = shift_hrs * 60.0
                act_m = min(shift_mins * 0.86, rider_active_mins.get(rid, 0.0))
                dead_m = min(shift_mins - act_m, rider_deadhead_mins.get(rid, 0.0))
                idle_m = max(0.0, shift_mins - act_m - dead_m)
                util_pct = (act_m + dead_m) / shift_mins * 100.0
                rider_buf.write(
                    f"{cur_date.isoformat()}\t{rid}\t{r_row.home_hub_id}\t{r_row.shift_pattern}\t"
                    f"{shift_hrs:.1f}\t{oc}\t{act_m:.1f}\t{dead_m:.1f}\t{idle_m:.1f}\t{util_pct:.1f}\t"
                    f"{rain_flag}\t{ram_flag}\n"
                )

            # Bulk COPY day's orders & rider metrics into PostGIS
            order_buf.seek(0)
            rider_buf.seek(0)
            with conn.cursor() as cur:
                with cur.copy(
                    """
                    COPY orders (
                        order_id, created_at, order_date, order_hour, hub_id, rider_id, area_name,
                        pickup_lat, pickup_lon, dropoff_lat, dropoff_lon,
                        h3_res7, h3_res8, h3_res9,
                        straight_line_km, road_distance_km, circuity_ratio, traffic_multiplier,
                        prep_wait_mins, promised_eta_mins, actual_delivery_mins, eta_error_mins,
                        is_late, payment_method, order_value_pkr, address_confidence, is_cod_refused,
                        weather_condition, is_ramadan, is_sale_day, dropoff_geom
                    ) FROM STDIN
                    """
                ) as copy:
                    copy.write(order_buf.getvalue())

                with cur.copy(
                    """
                    COPY rider_daily_metrics (
                        metric_date, rider_id, hub_id, shift_pattern, shift_hours,
                        orders_completed, active_delivery_mins, deadhead_mins, idle_mins,
                        utilization_pct, is_rain_day, is_ramadan
                    ) FROM STDIN
                    """
                ) as rcopy:
                    rcopy.write(rider_buf.getvalue())
            conn.commit()

        # Rebuild spatial & analytical indexes + ANALYZE for sub-second Day 1-5 queries
        print("[Simulator] Building PostGIS GIST & analytical indexes on `orders`...")
        with conn.cursor() as cur:
            cur.execute("CREATE INDEX IF NOT EXISTS idx_orders_date ON orders (order_date);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_orders_hour ON orders (order_hour);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_orders_h3_res8 ON orders (h3_res8);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_orders_area ON orders (area_name);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_orders_hub ON orders (hub_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_orders_late_refused ON orders (is_late, is_cod_refused);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_orders_dropoff_geom ON orders USING GIST (dropoff_geom);")
            cur.execute("ANALYZE hubs, riders, rider_daily_metrics, orders;")
        conn.commit()

    elapsed_s = round(time.perf_counter() - t0, 2)
    summary = {
        "days_simulated": days,
        "total_orders": total_orders,
        "avg_daily_orders": round(total_orders / max(days, 1), 1),
        "hubs_count": int(len(hubs_df)),
        "riders_count": int(len(riders_df)),
        "late_delivery_pct": round(total_late / max(total_orders, 1) * 100.0, 2),
        "cod_share_pct": round(total_cod / max(total_orders, 1) * 100.0, 2),
        "cod_refusal_rate_pct": round(total_cod_refused / max(total_cod, 1) * 100.0, 2),
        "elapsed_seconds": elapsed_s,
    }
    (settings.processed_dir / "day1_simulation_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(f"[Simulator] Loaded {total_orders:,} orders into PostGIS in {elapsed_s:.1f}s!")
    return summary
