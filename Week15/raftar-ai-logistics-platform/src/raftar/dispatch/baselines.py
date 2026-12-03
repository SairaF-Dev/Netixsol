"""Task 2: Routing Baselines — Rider-Chosen Order, Nearest Neighbour & 2-Opt Local Search."""

from __future__ import annotations

import time
import numpy as np

from raftar.dispatch.scenarios import (
    SolutionSummary,
    VRPScenario,
    evaluate_routes,
)


def _max_trip_load_ok(scenario: VRPScenario, seq: list[int], cap_kg: float) -> bool:
    """Verify motorbike rack load never exceeds `cap_kg` across stop sequence `seq`."""
    load = sum(scenario.nodes[i].weight_kg for i in seq if scenario.nodes[i].node_type == "delivery")
    if load > cap_kg + 1e-6:
        return False
    for idx in seq:
        nd = scenario.nodes[idx]
        if nd.node_type == "delivery":
            load = max(0.0, load - nd.weight_kg)
        elif nd.node_type == "pickup":
            load += nd.weight_kg
            if load > cap_kg + 1e-6:
                return False
        elif nd.node_type == "paired_dropoff":
            load = max(0.0, load - nd.weight_kg)
    return True


def _precedence_ok(scenario: VRPScenario, seq: list[int]) -> bool:
    """Verify every pickup node appears strictly before its paired dropoff on the same vehicle."""
    pos = {node_idx: i for i, node_idx in enumerate(seq)}
    for p_idx, d_idx in scenario.pickup_delivery_pairs:
        p_in = p_idx in pos
        d_in = d_idx in pos
        if p_in != d_in:
            return False
        if p_in and pos[p_idx] > pos[d_idx]:
            return False
    return True


def solve_rider_chosen_baseline(scenario: VRPScenario) -> SolutionSummary:
    """
    Baseline 1 — Rider-Chosen Order:
    Riders pull orders from their home hub in bag-packing / FIFO arrival sequence,
    roughly grouping only by home hub without OSRM turn optimization or deadline lookahead.
    """
    t0 = time.perf_counter()
    sequences: list[list[int]] = [[] for _ in scenario.vehicles]

    # Group riders by hub
    hub_vehicles: dict[str, list[int]] = {}
    for v in scenario.vehicles:
        hub_vehicles.setdefault(v.hub_id, []).append(v.vehicle_idx)
    all_v_ids = [v.vehicle_idx for v in scenario.vehicles]

    # 1. Assign paired pickup-deliveries first to home-hub riders
    paired_nodes = set()
    for p_idx, d_idx in scenario.pickup_delivery_pairs:
        paired_nodes.add(p_idx)
        paired_nodes.add(d_idx)
        p_node = scenario.nodes[p_idx]
        cand_vs = hub_vehicles.get(p_node.hub_id, all_v_ids) + all_v_ids
        for vid in cand_vs:
            trial = sequences[vid] + [p_idx, d_idx]
            if _max_trip_load_ok(scenario, trial, scenario.vehicles[vid].capacity_kg):
                sequences[vid] = trial
                break

    # 2. Assign hub-loaded deliveries in FIFO order round-robin across hub riders
    rr_cursor: dict[str, int] = {h: 0 for h in hub_vehicles}
    for node in scenario.nodes:
        if node.node_type != "delivery" or node.node_idx in paired_nodes:
            continue
        cand_vs = hub_vehicles.get(node.hub_id, all_v_ids)
        start_c = rr_cursor.get(node.hub_id, 0)
        ordered_vs = [cand_vs[(start_c + k) % len(cand_vs)] for k in range(len(cand_vs))] + all_v_ids
        for vid in ordered_vs:
            trial = sequences[vid] + [node.node_idx]
            if _max_trip_load_ok(scenario, trial, scenario.vehicles[vid].capacity_kg):
                sequences[vid] = trial
                if node.hub_id in rr_cursor:
                    rr_cursor[node.hub_id] = (start_c + 1) % len(cand_vs)
                break

    ms = (time.perf_counter() - t0) * 1000.0
    return evaluate_routes(scenario, "Rider_Chosen_Order", sequences, solve_ms=ms)


def solve_nearest_neighbour_baseline(scenario: VRPScenario) -> SolutionSummary:
    """
    Baseline 2 — Nearest Neighbour (Greedy OSRM Distance):
    Partition stops across nearest-hub capacitated riders, then construct each rider's
    tour by greedily stepping to the nearest unvisited legal stop in OSRM road km.
    """
    t0 = time.perf_counter()
    # Start from capacity-feasible rider assignment, then sequence each rider greedily
    seed_sol = solve_rider_chosen_baseline(scenario)
    nn_sequences: list[list[int]] = []

    pair_drop_to_pick = {d: p for p, d in scenario.pickup_delivery_pairs}

    for v_spec, r_plan in zip(scenario.vehicles, seed_sol.routes):
        assigned = list(r_plan.stop_indices[1:-1])
        if not assigned:
            nn_sequences.append([])
            continue

        remaining = set(assigned)
        visited: list[int] = []
        cur = v_spec.depot_node_idx

        while remaining:
            # Legal candidates: either not a paired_dropoff, or its pickup is already visited
            legal = [
                 nxt
                for nxt in remaining
                if nxt not in pair_drop_to_pick or pair_drop_to_pick[nxt] in visited
            ]
            # Pick minimum OSRM road distance from current node
            nxt_best = min(legal, key=lambda j: float(scenario.dist_km_matrix[cur, j]))
            visited.append(nxt_best)
            remaining.remove(nxt_best)
            cur = nxt_best

        nn_sequences.append(visited)

    ms = (time.perf_counter() - t0) * 1000.0
    return evaluate_routes(scenario, "Nearest_Neighbour", nn_sequences, solve_ms=ms)


def _route_distance_km(dist_mat: np.ndarray, depot_idx: int, seq: list[int]) -> float:
    if not seq:
        return 0.0
    full = [depot_idx] + seq + [depot_idx]
    return float(sum(dist_mat[full[i], full[i + 1]] for i in range(len(full) - 1)))


def solve_two_opt_baseline(scenario: VRPScenario, max_passes: int = 25) -> SolutionSummary:
    """
    Baseline 3 — 2-Opt Local Search:
    Starts from Nearest-Neighbour tours and iteratively reverses sub-segments `[i:k]`
    whenever total asymmetric OSRM road km strictly improves while preserving capacity
    and pickup-before-delivery precedence.
    """
    t0 = time.perf_counter()
    nn_sol = solve_nearest_neighbour_baseline(scenario)
    improved_sequences: list[list[int]] = []

    for v_spec, r_plan in zip(scenario.vehicles, nn_sol.routes):
        seq = list(r_plan.stop_indices[1:-1])
        n = len(seq)
        if n < 3:
            improved_sequences.append(seq)
            continue

        best_km = _route_distance_km(scenario.dist_km_matrix, v_spec.depot_node_idx, seq)
        for _ in range(max_passes):
            improved = False
            for i in range(n - 1):
                for k in range(i + 2, n + 1):
                    cand = seq[:i] + seq[i:k][::-1] + seq[k:]
                    if not _precedence_ok(scenario, cand):
                        continue
                    if not _max_trip_load_ok(scenario, cand, v_spec.capacity_kg):
                        continue
                    cand_km = _route_distance_km(scenario.dist_km_matrix, v_spec.depot_node_idx, cand)
                    if cand_km + 1e-5 < best_km:
                        seq = cand
                        best_km = cand_km
                        improved = True
            if not improved:
                break

        improved_sequences.append(seq)

    ms = (time.perf_counter() - t0) * 1000.0
    return evaluate_routes(scenario, "Two_Opt_Local_Search", improved_sequences, solve_ms=ms)
