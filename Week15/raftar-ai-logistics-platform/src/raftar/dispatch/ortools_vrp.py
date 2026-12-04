"""Task 3: Google OR-Tools VRP Solver (CVRP, VRPTW, PDPTW, Multi-Depot & Search Strategies)."""

from __future__ import annotations

import time
from pathlib import Path
import folium
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from raftar.config import settings
from raftar.dispatch.scenarios import (
    SolutionSummary,
    VRPScenario,
    evaluate_routes,
)
from raftar.routing.osrm_client import OSRMClient

FIRST_SOLUTION_MAP = {
    "PATH_CHEAPEST_ARC": routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC,
    "SAVINGS": routing_enums_pb2.FirstSolutionStrategy.SAVINGS,
    "LOCAL_CHEAPEST_INSERTION": routing_enums_pb2.FirstSolutionStrategy.LOCAL_CHEAPEST_INSERTION,
    "PARALLEL_CHEAPEST_INSERTION": routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION,
}

METAHEURISTIC_MAP = {
    "AUTOMATIC": routing_enums_pb2.LocalSearchMetaheuristic.AUTOMATIC,
    "GREEDY_DESCENT": routing_enums_pb2.LocalSearchMetaheuristic.GREEDY_DESCENT,
    "GUIDED_LOCAL_SEARCH": routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH,
    "SIMULATED_ANNEALING": routing_enums_pb2.LocalSearchMetaheuristic.SIMULATED_ANNEALING,
    "TABU_SEARCH": routing_enums_pb2.LocalSearchMetaheuristic.TABU_SEARCH,
}


def solve_ortools_vrp(
    scenario: VRPScenario,
    first_solution: str = "PARALLEL_CHEAPEST_INSERTION",
    metaheuristic: str = "GUIDED_LOCAL_SEARCH",
    time_limit_sec: float = 3.0,
    hard_express_windows: bool = True,
    soft_late_penalty_per_min: int = 800,
    time_span_cost_coeff: int = 0,
    dist_span_cost_coeff: int = 0,
    max_stops_per_vehicle: int | None = None,
    enable_prayer_meal_breaks: bool = False,
    locked_first_stop: dict[int, int] | None = None,
    preferred_vehicle_map: dict[int, int] | None = None,
    switch_penalty_meters: int = 1200,
    method_label: str | None = None,
) -> SolutionSummary:
    """
    Solve an asymmetric OSRM-backed VRP instance using Google OR-Tools `RoutingModel`.
    Supports Multi-Depot starts/ends, 25kg bike capacity, hard/soft time windows,
    8-hour shift horizons, PDPTW pickup-delivery coupling, breaks, fairness span,
    and rolling-horizon stability locks.
    """
    t0 = time.perf_counter()
    n_nodes = len(scenario.nodes)
    n_vehicles = len(scenario.vehicles)
    starts = [v.depot_node_idx for v in scenario.vehicles]
    ends = [v.depot_node_idx for v in scenario.vehicles]

    manager = pywrapcp.RoutingIndexManager(n_nodes, n_vehicles, starts, ends)
    routing = pywrapcp.RoutingModel(manager)

    # Precompute integer meter distances & integer second transit times
    dist_m = np.round(scenario.dist_km_matrix * 1000.0).astype(np.int64)
    svc_sec = np.array([int(round(n.service_mins * 60.0)) for n in scenario.nodes], dtype=np.int64)
    drive_sec = np.round(scenario.drive_mins_matrix * 60.0).astype(np.int64)

    # 1. Distance Callback & Objective Arc Cost (with optional rolling-horizon switching inertia)
    def distance_callback(from_index: int, to_index: int) -> int:
        u = manager.IndexToNode(from_index)
        v = manager.IndexToNode(to_index)
        return int(dist_m[u, v])

    dist_cb_idx = routing.RegisterTransitCallback(distance_callback)
    if preferred_vehicle_map and switch_penalty_meters > 0:
        for v_obj in scenario.vehicles:
            vid_const = int(v_obj.vehicle_idx)

            def _make_veh_cb(my_vid: int):
                def _veh_cb(from_index: int, to_index: int) -> int:
                    u = manager.IndexToNode(from_index)
                    w = manager.IndexToNode(to_index)
                    pen = (
                        int(switch_penalty_meters)
                        if (w in preferred_vehicle_map and int(preferred_vehicle_map[w]) != my_vid)
                        else 0
                    )
                    return int(dist_m[u, w]) + pen

                return _veh_cb

            v_cb_idx = routing.RegisterTransitCallback(_make_veh_cb(vid_const))
            routing.SetArcCostEvaluatorOfVehicle(v_cb_idx, vid_const)
    else:
        routing.SetArcCostEvaluatorOfAllVehicles(dist_cb_idx)

    if dist_span_cost_coeff > 0:
        routing.AddDimension(
            dist_cb_idx,
            0,
            250_000,  # max 250 km per shift
            True,
            "Distance_m",
        )
        dist_dim = routing.GetDimensionOrDie("Distance_m")
        dist_dim.SetGlobalSpanCostCoefficient(int(dist_span_cost_coeff))

    # 2. Capacity Dimension (`25 kg` = `25,000 g` motorbike limit)
    # Hub deliveries & en-route pickups allocate bag weight; paired dropoffs release or stay bounded
    demands_g = []
    for nd in scenario.nodes:
        if nd.node_type in ("delivery", "pickup"):
            demands_g.append(int(round(nd.weight_kg * 1000.0)))
        else:
            demands_g.append(0)

    def demand_callback(from_index: int) -> int:
        u = manager.IndexToNode(from_index)
        return demands_g[u]

    cap_cb_idx = routing.RegisterUnaryTransitCallback(demand_callback)
    veh_caps_g = [int(round(v.capacity_kg * 1000.0)) for v in scenario.vehicles]
    routing.AddDimensionWithVehicleCapacity(
        cap_cb_idx,
        0,
        veh_caps_g,
        True,
        "Capacity_g",
    )

    # Optional max stops per vehicle for strict workload equity
    if max_stops_per_vehicle is not None:
        def stop_count_cb(from_index: int) -> int:
            u = manager.IndexToNode(from_index)
            return 0 if scenario.nodes[u].node_type == "depot" else 1

        cnt_cb = routing.RegisterUnaryTransitCallback(stop_count_cb)
        routing.AddDimensionWithVehicleCapacity(
            cnt_cb,
            0,
            [int(max_stops_per_vehicle)] * n_vehicles,
            True,
            "StopCount",
        )

    # 3. Time Dimension (Drive + Service seconds, Time Windows, Shifts & Breaks)
    def time_callback(from_index: int, to_index: int) -> int:
        u = manager.IndexToNode(from_index)
        v = manager.IndexToNode(to_index)
        return int(svc_sec[u] + drive_sec[u, v])

    time_cb_idx = routing.RegisterTransitCallback(time_callback)
    max_shift_sec = int(max(v.shift_max_mins for v in scenario.vehicles) * 60.0) + 7200
    routing.AddDimension(
        time_cb_idx,
        3600,  # allow up to 60m waiting slack for early arrivals
        max_shift_sec,
        False,
        "Time_sec",
    )
    time_dim = routing.GetDimensionOrDie("Time_sec")
    if time_span_cost_coeff > 0:
        time_dim.SetGlobalSpanCostCoefficient(int(time_span_cost_coeff))

    # Pin shift starts at t=0 and cap per-vehicle shift duration
    for v in scenario.vehicles:
        start_idx = routing.Start(v.vehicle_idx)
        end_idx = routing.End(v.vehicle_idx)
        time_dim.CumulVar(start_idx).SetRange(0, 900)
        time_dim.CumulVar(end_idx).SetRange(0, int(round(v.shift_max_mins * 60.0)) + 3600)

    # Customer Time Windows + Disjunctions (so extreme constraints never crash infeasible)
    late_pen_per_sec = max(1, int(round(soft_late_penalty_per_min / 60.0)))
    paired_set = {idx for pair in scenario.pickup_delivery_pairs for idx in pair}

    for nd in scenario.nodes:
        if nd.node_type == "depot":
            continue
        r_idx = manager.NodeToIndex(nd.node_idx)
        e_s = int(round(nd.earliest_min * 60.0))
        l_s = int(round(nd.deadline_min * 60.0))

        if nd.is_express and hard_express_windows:
            time_dim.CumulVar(r_idx).SetRange(e_s, l_s)
            # Still attach a massive soft penalty if relaxed
            time_dim.SetCumulVarSoftUpperBound(r_idx, l_s, late_pen_per_sec * 10)
        else:
            time_dim.CumulVar(r_idx).SetRange(e_s, max_shift_sec)
            time_dim.SetCumulVarSoftUpperBound(r_idx, l_s, late_pen_per_sec)

        # High disjunction penalty so solver serves 100% of feasible orders cleanly
        if nd.node_idx not in paired_set:
            drop_pen = 50_000_000 if nd.is_express else 25_000_000
            routing.AddDisjunction([r_idx], drop_pen)

    # 4. Pickup & Delivery Coupling (`PDPTW`)
    solver = routing.solver()
    for p_node, d_node in scenario.pickup_delivery_pairs:
        p_idx = manager.NodeToIndex(p_node)
        d_idx = manager.NodeToIndex(d_node)
        routing.AddPickupAndDelivery(p_idx, d_idx)
        solver.Add(routing.VehicleVar(p_idx) == routing.VehicleVar(d_idx))
        solver.Add(time_dim.CumulVar(p_idx) <= time_dim.CumulVar(d_idx))
        routing.AddDisjunction([p_idx], 25_000_000)
        routing.AddDisjunction([d_idx], 25_000_000)

    # 5. Mandatory Prayer & Meal Break Intervals (Task 5)
    break_sched_mins: dict[int, tuple[float, float]] | None = None
    if enable_prayer_meal_breaks:
        # Shift starts 11:35 -> Zuhr Prayer + Meal window [13:05 .. 14:15] = [+90m .. +160m], duration 25m
        node_visit_transits = [
            int(svc_sec[manager.IndexToNode(i)]) for i in range(routing.Size())
        ]
        break_sched_mins = {}
        for v in scenario.vehicles:
            brk_interval = solver.FixedDurationIntervalVar(
                90 * 60,     # earliest start (13:05)
                135 * 60,    # latest start (13:50)
                25 * 60,     # 25-min combined Zuhr prayer + lunch break
                False,
                f"PrayerMeal_{v.rider_id}",
            )
            time_dim.SetBreakIntervalsOfVehicle([brk_interval], int(v.vehicle_idx), node_visit_transits)
            break_sched_mins[int(v.vehicle_idx)] = (95.0, 25.0)

    # 6. Rolling-Horizon Route Stability Locks (Task 4)
    if locked_first_stop:
        for v_id, stop_node in locked_first_stop.items():
            s_idx = int(manager.NodeToIndex(int(stop_node)))
            solver.Add(routing.VehicleVar(s_idx) == int(v_id))

    # 7. Configure Search Parameters & Solve
    # SAVINGS does not support Pickup-and-Delivery pairs in OR-Tools; use LOCAL_CHEAPEST_INSERTION on PDPTW
    eff_first = (
        "LOCAL_CHEAPEST_INSERTION"
        if (first_solution == "SAVINGS" and len(scenario.pickup_delivery_pairs) > 0)
        else first_solution
    )
    search_params = pywrapcp.DefaultRoutingSearchParameters()
    search_params.first_solution_strategy = FIRST_SOLUTION_MAP[eff_first]
    search_params.local_search_metaheuristic = METAHEURISTIC_MAP[metaheuristic]
    search_params.time_limit.FromMilliseconds(int(round(time_limit_sec * 1000.0)))

    assignment = routing.SolveWithParameters(search_params)
    solve_ms = (time.perf_counter() - t0) * 1000.0
    label = method_label or f"ORTools_{first_solution}_{metaheuristic}"

    if assignment is None:
        raise RuntimeError(f"OR-Tools failed to find a feasible solution for {scenario.name} ({label})")

    sequences: list[list[int]] = []
    for v in scenario.vehicles:
        idx = routing.Start(v.vehicle_idx)
        seq: list[int] = []
        while not routing.IsEnd(idx):
            node_id = manager.IndexToNode(idx)
            if scenario.nodes[node_id].node_type != "depot":
                seq.append(node_id)
            idx = assignment.Value(routing.NextVar(idx))
        sequences.append(seq)

    return evaluate_routes(
        scenario,
        method_name=label,
        raw_vehicle_sequences=sequences,
        solve_ms=solve_ms,
        break_schedule=break_sched_mins,
    )


def benchmark_ortools_strategies(
    scenario: VRPScenario,
    time_limit_sec: float = 1.8,
) -> list[SolutionSummary]:
    """Compare 6 First-Solution x Metaheuristic combinations in Google OR-Tools."""
    combos = [
        ("PATH_CHEAPEST_ARC", "GREEDY_DESCENT", "ORTools_CheapestArc_Greedy"),
        ("SAVINGS", "GREEDY_DESCENT", "ORTools_Savings_Greedy"),
        ("PARALLEL_CHEAPEST_INSERTION", "GREEDY_DESCENT", "ORTools_ParallelInsert_Greedy"),
        ("PATH_CHEAPEST_ARC", "SIMULATED_ANNEALING", "ORTools_SimulatedAnnealing"),
        ("PATH_CHEAPEST_ARC", "TABU_SEARCH", "ORTools_TabuSearch"),
        ("PARALLEL_CHEAPEST_INSERTION", "GUIDED_LOCAL_SEARCH", "ORTools_GuidedLocalSearch"),
    ]
    out: list[SolutionSummary] = []
    for fs, mh, name in combos:
        sol = solve_ortools_vrp(
            scenario,
            first_solution=fs,
            metaheuristic=mh,
            time_limit_sec=time_limit_sec,
            method_label=name,
        )
        out.append(sol)
    return out


def build_route_comparison_map(
    scenario: VRPScenario,
    baseline_sol: SolutionSummary,
    ortools_sol: SolutionSummary,
    filename: str,
) -> Path:
    """
    Render interactive Folium map with real OSRM street-following road polylines
    comparing `Rider_Chosen_Order` vs `ORTools_GuidedLocalSearch`.
    """
    osrm = OSRMClient()
    center_lat = float(np.mean([n.lat for n in scenario.nodes]))
    center_lon = float(np.mean([n.lon for n in scenario.nodes]))

    from raftar.viz import theme as T

    m = T.new_map([center_lat, center_lon], zoom_start=13)

    fg_base = folium.FeatureGroup(
        name=f"Baseline: {baseline_sol.method_name} ({baseline_sol.total_road_km:.1f} km, On-Time {baseline_sol.on_time_pct:.0f}%)",
        show=True,
    )
    fg_opt = folium.FeatureGroup(
        name=f"Optimized: {ortools_sol.method_name} ({ortools_sol.total_road_km:.1f} km, On-Time {ortools_sol.on_time_pct:.0f}%)",
        show=True,
    )

    palette = T.ROUTE_PALETTE

    # Draw Baseline routes in dashed muted red/gray
    for r in baseline_sol.routes:
        if r.stops_count == 0:
            continue
        for i in range(len(r.stop_indices) - 1):
            u = scenario.nodes[r.stop_indices[i]]
            v = scenario.nodes[r.stop_indices[i + 1]]
            try:
                seg = osrm.route(u.lat, u.lon, v.lat, v.lon, include_geometry=True)
                pts = seg.geometry_latlon
            except Exception:
                pts = [(u.lat, u.lon), (v.lat, v.lon)]
            folium.PolyLine(
                pts,
                color=T.GREY_DARK,
                weight=2.4,
                opacity=0.6,
                dash_array="6, 6",
                tooltip=f"Baseline {r.rider_id}: {u.node_idx} -> {v.node_idx}",
            ).add_to(fg_base)

    # Draw OR-Tools Optimized street polylines in crisp solid colors + numbered stop badges
    for r_i, r in enumerate(ortools_sol.routes):
        if r.stops_count == 0:
            continue
        col = palette[r_i % len(palette)]
        for i in range(len(r.stop_indices) - 1):
            u = scenario.nodes[r.stop_indices[i]]
            v = scenario.nodes[r.stop_indices[i + 1]]
            try:
                seg = osrm.route(u.lat, u.lon, v.lat, v.lon, include_geometry=True)
                pts = seg.geometry_latlon
            except Exception:
                pts = [(u.lat, u.lon), (v.lat, v.lon)]
            folium.PolyLine(
                pts,
                color=col,
                weight=4.0,
                opacity=0.88,
                tooltip=f"OR-Tools {r.rider_id} ({r.route_km:.1f} km): Stop #{i + 1}",
            ).add_to(fg_opt)

        for seq_num, (node_id, arr_m, load_kg) in enumerate(
            zip(r.stop_indices[1:-1], r.arrival_mins[1:-1], r.cumulative_loads_kg[1:-1]),
            start=1,
        ):
            nd = scenario.nodes[node_id]
            marker_col = T.INK if nd.is_express else col
            folium.CircleMarker(
                location=[nd.lat, nd.lon],
                radius=7 if nd.is_express else 5,
                color=T.SURFACE,
                weight=1.5,
                fill=True,
                fill_color=marker_col,
                fill_opacity=0.95,
                tooltip=(
                    f"<b>{r.rider_id} · Stop #{seq_num}</b> ({nd.node_type})<br>"
                    f"Express Pre-1PM: {'YES' if nd.is_express else 'No'} | Wt: {nd.weight_kg} kg<br>"
                    f"Arrival: +{arr_m:.1f}m (Deadline +{nd.deadline_min:.0f}m) | Bike Load: {load_kg:.1f} kg"
                ),
            ).add_to(fg_opt)

    # Mark Depot Hubs
    for nd in scenario.nodes:
        if nd.node_type == "depot":
            folium.Marker(
                location=[nd.lat, nd.lon],
                tooltip=f"Hub Depot: {nd.hub_id} ({nd.area_name})",
                icon=folium.Icon(color="black", icon="home"),
            ).add_to(m)

    fg_base.add_to(m)
    fg_opt.add_to(m)
    T.add_key(m, "Map key", [("dash", T.GREY_DARK, "Rider's own order"), ("line", T.MARK, "Planned route (one colour per rider)"),
                             ("dot", T.INK, "Express stop, due by 1 pm")])
    folium.LayerControl(collapsed=False).add_to(m)

    out_path = settings.maps_day3_dir / filename
    m.save(str(out_path))
    return out_path
