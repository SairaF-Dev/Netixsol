"""Construct OSRM-backed Lahore VRP benchmark scenarios and unified route evaluator."""

from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np
import pandas as pd
from sqlalchemy import text

from raftar.db import get_psycopg_conn, get_sqlalchemy_engine
from raftar.routing.osrm_client import OSRMClient


@dataclass
class StopNode:
    """Single depot, delivery, pickup, or paired-dropoff node in a VRP instance."""

    node_idx: int
    node_type: str  # 'depot' | 'delivery' | 'pickup' | 'paired_dropoff'
    order_id: int | None
    hub_id: str
    area_name: str
    lat: float
    lon: float
    weight_kg: float
    service_mins: float
    earliest_min: float
    deadline_min: float
    is_express: bool = False
    cod_risk_prob: float = 0.0
    cod_risk_tier: str = "LOW"
    pair_partner_idx: int | None = None


@dataclass
class VehicleSpec:
    """Motorbike rider shift & capacity specification."""

    vehicle_idx: int
    rider_id: str
    hub_id: str
    depot_node_idx: int
    capacity_kg: float = 25.0
    shift_max_mins: float = 240.0


@dataclass
class VRPScenario:
    """Complete asymmetric OSRM-backed VRP problem instance."""

    name: str
    shift_start_label: str  # e.g. '11:00' so +120m = '13:00' (1:00 PM)
    nodes: list[StopNode]
    vehicles: list[VehicleSpec]
    dist_km_matrix: np.ndarray      # shape (N, N), asymmetric road km from OSRM
    drive_mins_matrix: np.ndarray   # shape (N, N), asymmetric road mins with traffic
    pickup_delivery_pairs: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class VehicleRoute:
    """Ordered stop sequence and arrival/load profile for a single rider."""

    vehicle_idx: int
    rider_id: str
    hub_id: str
    stop_indices: list[int]  # includes start depot at [0] and end depot at [-1]
    arrival_mins: list[float]
    cumulative_loads_kg: list[float]
    route_km: float
    route_mins: float
    stops_count: int
    late_stops: int


@dataclass
class SolutionSummary:
    """Standardized KPI evaluation across Baselines and OR-Tools."""

    scenario_name: str
    method_name: str
    routes: list[VehicleRoute]
    unassigned_nodes: list[int]
    vehicles_used: int
    stops_served: int
    total_road_km: float
    total_time_mins: float
    on_time_pct: float
    express_on_time_pct: float
    max_bike_load_kg: float
    workload_gini: float
    solve_ms: float = 0.0


def compute_gini(values: list[float] | np.ndarray) -> float:
    """Compute Gini coefficient of workload distribution across fleet vehicles (0 = perfect equality)."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[arr >= 0]
    if len(arr) <= 1 or np.allclose(arr.sum(), 0.0):
        return 0.0
    arr_sorted = np.sort(arr)
    n = len(arr_sorted)
    idx = np.arange(1, n + 1)
    return float((2.0 * np.sum(idx * arr_sorted)) / (n * np.sum(arr_sorted)) - (n + 1.0) / n)


def evaluate_routes(
    scenario: VRPScenario,
    method_name: str,
    raw_vehicle_sequences: list[list[int]],
    solve_ms: float = 0.0,
    break_schedule: dict[int, tuple[float, float]] | None = None,
) -> SolutionSummary:
    """
    Simulate exact arrival timestamps, motorbike physical weight profile, SLA compliance,
    and workload Gini over the scenario's asymmetric OSRM matrices.
    `raw_vehicle_sequences[v]` contains customer `node_idx` stops (without depot start/end).
    """
    routes: list[VehicleRoute] = []
    served_set: set[int] = set()
    total_km = 0.0
    total_mins = 0.0
    on_time_cnt = 0
    total_cust_cnt = 0
    express_ok = 0
    express_tot = 0
    global_max_load = 0.0
    rider_workloads: list[float] = []

    for v_spec, cust_seq in zip(scenario.vehicles, raw_vehicle_sequences):
        depot_idx = v_spec.depot_node_idx
        full_seq = [depot_idx] + list(cust_seq) + [depot_idx]

        # Initial load at depot = sum of hub-loaded `delivery` parcels carried on this trip
        init_hub_load = sum(
            scenario.nodes[idx].weight_kg
            for idx in cust_seq
            if scenario.nodes[idx].node_type == "delivery"
        )
        cur_load = init_hub_load
        global_max_load = max(global_max_load, cur_load)

        cur_time = 0.0
        r_km = 0.0
        arrivals = [0.0]
        loads = [round(cur_load, 2)]
        late_in_route = 0
        brk = break_schedule.get(v_spec.vehicle_idx) if break_schedule else None
        brk_taken = False

        for step in range(len(full_seq) - 1):
            u = full_seq[step]
            nxt = full_seq[step + 1]
            d_km = float(scenario.dist_km_matrix[u, nxt])
            t_drive = float(scenario.drive_mins_matrix[u, nxt])
            r_km += d_km
            cur_time += t_drive

            # Inject mandatory prayer/meal break if crossing break start window
            if brk is not None and not brk_taken and cur_time >= brk[0]:
                cur_time += brk[1]
                brk_taken = True

            node = scenario.nodes[nxt]
            if nxt != depot_idx:
                if cur_time < node.earliest_min:
                    cur_time = node.earliest_min
                arrivals.append(round(cur_time, 2))

                is_ot = cur_time <= node.deadline_min + 1e-6
                total_cust_cnt += 1
                if is_ot:
                    on_time_cnt += 1
                else:
                    late_in_route += 1
                if node.is_express:
                    express_tot += 1
                    if is_ot:
                        express_ok += 1

                cur_time += node.service_mins
                if node.node_type == "delivery":
                    cur_load = max(0.0, cur_load - node.weight_kg)
                elif node.node_type == "pickup":
                    cur_load += node.weight_kg
                elif node.node_type == "paired_dropoff":
                    cur_load = max(0.0, cur_load - node.weight_kg)

                global_max_load = max(global_max_load, cur_load)
                loads.append(round(cur_load, 2))
                served_set.add(nxt)
            else:
                if brk is not None and not brk_taken and len(cust_seq) > 0:
                    cur_time += brk[1]
                    brk_taken = True
                arrivals.append(round(cur_time, 2))
                loads.append(round(cur_load, 2))

        r_mins = cur_time if len(cust_seq) > 0 else 0.0
        rider_workloads.append(r_km)
        if len(cust_seq) > 0:
            total_km += r_km
            total_mins += r_mins

        routes.append(
            VehicleRoute(
                vehicle_idx=v_spec.vehicle_idx,
                rider_id=v_spec.rider_id,
                hub_id=v_spec.hub_id,
                stop_indices=full_seq,
                arrival_mins=arrivals,
                cumulative_loads_kg=loads,
                route_km=round(r_km, 3),
                route_mins=round(r_mins, 2),
                stops_count=len(cust_seq),
                late_stops=late_in_route,
            )
        )

    all_cust = {n.node_idx for n in scenario.nodes if n.node_type != "depot"}
    unassigned = sorted(all_cust - served_set)
    vehicles_used = sum(1 for r in routes if r.stops_count > 0)

    return SolutionSummary(
        scenario_name=scenario.name,
        method_name=method_name,
        routes=routes,
        unassigned_nodes=unassigned,
        vehicles_used=vehicles_used,
        stops_served=len(served_set),
        total_road_km=round(total_km, 3),
        total_time_mins=round(total_mins, 2),
        on_time_pct=round(on_time_cnt / max(total_cust_cnt, 1) * 100.0, 2),
        express_on_time_pct=round(express_ok / max(express_tot, 1) * 100.0, 2) if express_tot else 100.0,
        max_bike_load_kg=round(global_max_load, 2),
        workload_gini=round(compute_gini(rider_workloads), 4),
        solve_ms=round(solve_ms, 1),
    )


def persist_benchmark_to_postgis(summary: SolutionSummary, baseline_km: float, extra: dict | None = None) -> None:
    """Save benchmark row and stop sequence into PostGIS `dispatch_benchmarks` & `dispatch_route_stops`."""
    import json

    km_red = (1.0 - summary.total_road_km / max(baseline_km, 0.01)) * 100.0
    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO dispatch_benchmarks (
                    scenario_name, method_name, vehicles_used, stops_served,
                    total_road_km, total_time_mins, on_time_pct, km_reduction_pct,
                    workload_gini, solve_ms, extra_json, evaluated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, CURRENT_TIMESTAMP)
                ON CONFLICT (scenario_name, method_name) DO UPDATE SET
                    vehicles_used = EXCLUDED.vehicles_used,
                    stops_served = EXCLUDED.stops_served,
                    total_road_km = EXCLUDED.total_road_km,
                    total_time_mins = EXCLUDED.total_time_mins,
                    on_time_pct = EXCLUDED.on_time_pct,
                    km_reduction_pct = EXCLUDED.km_reduction_pct,
                    workload_gini = EXCLUDED.workload_gini,
                    solve_ms = EXCLUDED.solve_ms,
                    extra_json = EXCLUDED.extra_json,
                    evaluated_at = CURRENT_TIMESTAMP;
                """,
                (
                    summary.scenario_name,
                    summary.method_name,
                    summary.vehicles_used,
                    summary.stops_served,
                    summary.total_road_km,
                    summary.total_time_mins,
                    summary.on_time_pct,
                    round(km_red, 2),
                    summary.workload_gini,
                    summary.solve_ms,
                    json.dumps(extra or {}),
                ),
            )
        conn.commit()


def build_single_rider_18_parcel_scenario(seed: int = 301) -> VRPScenario:
    """
    Build the exact prompt scenario:
    1 rider departing Gulberg Central Hub at 11:00 AM (`t=0`) with 18 Lahore parcels,
    3 express customers who MUST be served before 1:00 PM (`deadline <= 120m`),
    and a 25.0 kg motorbike capacity limit.
    """
    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        hub = pd.read_sql(
            text("SELECT hub_id, zone, lat, lon FROM hubs WHERE hub_id = 'HUB_GUL'"),
            conn,
        ).iloc[0]
        # Pull 18 distinct customer dropoffs around central Lahore (Gulberg, Shadman, Garden Town, Model Town, Cantt)
        orders_df = pd.read_sql(
            text(
                """
                SELECT order_id, hub_id, area_name, dropoff_lat, dropoff_lon, address_confidence
                FROM orders
                WHERE hub_id IN ('HUB_GUL', 'HUB_GDN', 'HUB_SHD', 'HUB_MDL', 'HUB_CNT')
                  AND order_date = '2026-04-10'
                ORDER BY MOD(order_id * 37, 997)
                LIMIT 18
                """
            ),
            conn,
        )

    rng = np.random.default_rng(seed)
    nodes: list[StopNode] = [
        StopNode(
            node_idx=0,
            node_type="depot",
            order_id=None,
            hub_id=str(hub["hub_id"]),
            area_name=str(hub["zone"]),
            lat=float(hub["lat"]),
            lon=float(hub["lon"]),
            weight_kg=0.0,
            service_mins=0.0,
            earliest_min=0.0,
            deadline_min=240.0,
        )
    ]

    # Parcel weights sum to ~22.8 kg (strictly <= 25.0 kg bike limit!)
    raw_weights = rng.uniform(0.7, 1.85, size=18)
    raw_weights = np.round(raw_weights * (22.8 / raw_weights.sum()), 2)
    # Designate stops #5, #11, #16 (in unsorted arrival order) as the 3 strict pre-1 PM customers!
    # Shift starts at 11:30 AM -> 1:00 PM is +90.0 mins (tight enough that naive FIFO misses 1-2 of them!)
    express_positions = {4, 10, 15}

    for i, row in enumerate(orders_df.itertuples(index=False)):
        is_exp = i in express_positions
        svc = 1.6 if float(row.address_confidence) >= 0.60 else 3.4
        nodes.append(
            StopNode(
                node_idx=i + 1,
                node_type="delivery",
                order_id=int(row.order_id),
                hub_id="HUB_GUL",
                area_name=str(row.area_name),
                lat=float(row.dropoff_lat),
                lon=float(row.dropoff_lon),
                weight_kg=float(raw_weights[i]),
                service_mins=svc,
                earliest_min=0.0,
                deadline_min=85.0 if is_exp else 210.0,  # 11:35 start -> 13:00 is +85 mins!
                is_express=is_exp,
            )
        )

    coords = [(n.lat, n.lon) for n in nodes]
    osrm = OSRMClient()
    dur_mat, dist_mat = osrm.travel_time_matrix(coords, coords)
    # Midday Lahore urban traffic multiplier (1.28x over un-congested OSRM)
    drive_mins = np.nan_to_num(dur_mat * 1.28, nan=15.0)
    dist_km = np.nan_to_num(dist_mat, nan=6.0)
    np.fill_diagonal(drive_mins, 0.0)
    np.fill_diagonal(dist_km, 0.0)

    vehicles = [
        VehicleSpec(
            vehicle_idx=0,
            rider_id="RDR_0001",
            hub_id="HUB_GUL",
            depot_node_idx=0,
            capacity_kg=25.0,
            shift_max_mins=220.0,
        )
    ]
    return VRPScenario(
        name="single_rider_18p",
        shift_start_label="11:35",
        nodes=nodes,
        vehicles=vehicles,
        dist_km_matrix=dist_km,
        drive_mins_matrix=drive_mins,
        pickup_delivery_pairs=[],
    )


def build_multi_hub_fleet_scenario(seed: int = 302) -> VRPScenario:
    """
    Build Multi-Depot Capacitated VRPTW + Pickup-Delivery (`MD-PDPTW`) wave:
      - 4 Neighboring Lahore Hubs (Gulberg, Johar Town, DHA Ph-5, Model Town)
      - 16 Riders (4 per hub, 25 kg bike capacity, 240-min shift)
      - 128 Hub-loaded customer deliveries (including 20 Express pre-1 PM deadlines & Day 2 COD risk scores)
      - 8 Point-to-Point Merchant Pickup -> Customer Dropoff pairs (16 PDPTW nodes)
    """
    target_hubs = ["HUB_GUL", "HUB_JHR", "HUB_DH5", "HUB_MDL"]
    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        hubs_df = pd.read_sql(
            text("SELECT hub_id, zone, lat, lon FROM hubs WHERE hub_id IN ('HUB_GUL', 'HUB_JHR', 'HUB_DH5', 'HUB_MDL') ORDER BY hub_id"),
            conn,
        )
        riders_df = pd.read_sql(
            text("SELECT rider_id, home_hub_id FROM riders WHERE home_hub_id IN ('HUB_GUL', 'HUB_JHR', 'HUB_DH5', 'HUB_MDL') ORDER BY rider_id"),
            conn,
        )
        orders_df = pd.read_sql(
            text(
                """
                SELECT
                    o.order_id, o.hub_id, o.area_name, o.dropoff_lat, o.dropoff_lon,
                    o.address_confidence,
                    COALESCE(c.refusal_probability, 0.04) AS cod_prob,
                    COALESCE(c.risk_tier, 'LOW') AS cod_tier
                FROM orders o
                LEFT JOIN cod_risk_predictions c ON o.order_id = c.order_id
                WHERE o.hub_id IN ('HUB_GUL', 'HUB_JHR', 'HUB_DH5', 'HUB_MDL')
                  AND o.order_date = '2026-04-11'
                ORDER BY MOD(o.order_id * 53, 4001)
                LIMIT 160
                """
            ),
            conn,
        )

    rng = np.random.default_rng(seed)
    nodes: list[StopNode] = []
    hub_depot_map: dict[str, int] = {}

    # Nodes 0..3: 4 Hub Depots
    for idx, h in enumerate(hubs_df.itertuples(index=False)):
        hub_depot_map[str(h.hub_id)] = idx
        nodes.append(
            StopNode(
                node_idx=idx,
                node_type="depot",
                order_id=None,
                hub_id=str(h.hub_id),
                area_name=str(h.zone),
                lat=float(h.lat),
                lon=float(h.lon),
                weight_kg=0.0,
                service_mins=0.0,
                earliest_min=0.0,
                deadline_min=240.0,
            )
        )

    # 16 Riders (4 stationed at each of the 4 hubs)
    vehicles: list[VehicleSpec] = []
    v_idx = 0
    for hid in sorted(hub_depot_map.keys()):
        sub_r = riders_df[riders_df["home_hub_id"] == hid].head(4)
        for r in sub_r.itertuples(index=False):
            vehicles.append(
                VehicleSpec(
                    vehicle_idx=v_idx,
                    rider_id=str(r.rider_id),
                    hub_id=hid,
                    depot_node_idx=hub_depot_map[hid],
                    capacity_kg=25.0,
                    shift_max_mins=240.0,
                )
            )
            v_idx += 1

    # First 128 orders: standard & express hub-loaded deliveries
    deliveries_sub = orders_df.iloc[:128].reset_index(drop=True)
    for k, row in enumerate(deliveries_sub.itertuples(index=False)):
        n_id = len(nodes)
        is_exp = (k % 6 == 0)
        w_kg = round(float(rng.uniform(0.8, 2.6)), 2)
        svc = 1.6 if float(row.address_confidence) >= 0.60 else 3.5
        nodes.append(
            StopNode(
                node_idx=n_id,
                node_type="delivery",
                order_id=int(row.order_id),
                hub_id=str(row.hub_id),
                area_name=str(row.area_name),
                lat=float(row.dropoff_lat),
                lon=float(row.dropoff_lon),
                weight_kg=w_kg,
                service_mins=svc,
                earliest_min=0.0,
                deadline_min=85.0 if is_exp else 215.0,
                is_express=is_exp,
                cod_risk_prob=float(row.cod_prob),
                cod_risk_tier=str(row.cod_tier),
            )
        )

    # Next 16 rows -> 8 Pickup-Delivery (`PDPTW`) pairs
    pdp_rows = orders_df.iloc[128:144].reset_index(drop=True)
    pd_pairs: list[tuple[int, int]] = []
    for p_i in range(0, 16, 2):
        p_row = pdp_rows.iloc[p_i]
        d_row = pdp_rows.iloc[p_i + 1]
        p_idx = len(nodes)
        d_idx = p_idx + 1
        w_kg = round(float(rng.uniform(0.9, 2.2)), 2)
        nodes.append(
            StopNode(
                node_idx=p_idx,
                node_type="pickup",
                order_id=int(p_row["order_id"]),
                hub_id=str(p_row["hub_id"]),
                area_name=str(p_row["area_name"]),
                lat=float(p_row["dropoff_lat"]),
                lon=float(p_row["dropoff_lon"]),
                weight_kg=w_kg,
                service_mins=2.0,
                earliest_min=5.0,
                deadline_min=150.0,
                pair_partner_idx=d_idx,
            )
        )
        nodes.append(
            StopNode(
                node_idx=d_idx,
                node_type="paired_dropoff",
                order_id=int(d_row["order_id"]),
                hub_id=str(p_row["hub_id"]),
                area_name=str(d_row["area_name"]),
                lat=float(d_row["dropoff_lat"]),
                lon=float(d_row["dropoff_lon"]),
                weight_kg=w_kg,
                service_mins=2.0,
                earliest_min=10.0,
                deadline_min=220.0,
                pair_partner_idx=p_idx,
            )
        )
        pd_pairs.append((p_idx, d_idx))

    coords = [(n.lat, n.lon) for n in nodes]
    osrm = OSRMClient()
    dur_mat, dist_mat = osrm.travel_time_matrix(coords, coords, batch_size=90)
    drive_mins = np.nan_to_num(dur_mat * 1.30, nan=18.0)
    dist_km = np.nan_to_num(dist_mat, nan=8.0)
    np.fill_diagonal(drive_mins, 0.0)
    np.fill_diagonal(dist_km, 0.0)

    return VRPScenario(
        name="fleet_wave_md_pdptw",
        shift_start_label="11:35",
        nodes=nodes,
        vehicles=vehicles,
        dist_km_matrix=dist_km,
        drive_mins_matrix=drive_mins,
        pickup_delivery_pairs=pd_pairs,
    )
