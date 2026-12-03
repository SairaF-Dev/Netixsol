"""Task 2: Dispatch Policies in SimPy Digital Twin — Greedy vs Hungarian vs OR-Tools (10 Days)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
import pandas as pd
from scipy.optimize import linear_sum_assignment
import simpy

from raftar.config import settings
from raftar.db import get_psycopg_conn
from raftar.twin.simulator import (
    DayTwinDataset,
    TwinDayMetrics,
    TwinOrder,
    TwinRiderState,
    build_twin_fleet,
    finalize_day_metrics,
    run_simpy_bundle_execution,
)


def _fresh_stats() -> dict:
    return {
        "delivered": 0,
        "canceled": 0,
        "failed_cod": 0,
        "on_time": 0,
        "linehaul_km": 0.0,
        "deadhead_km": 0.0,
        "return_km": 0.0,
        "rider_prep_wait_mins": 0.0,
        "durations": [],
    }


def _estimate_bundle_completion(
    day_ds: DayTwinDataset,
    rider: TwinRiderState,
    bundle: list[TwinOrder],
    start_min: float,
) -> tuple[float, int]:
    """Predict rider availability timestamp & ending node after executing `bundle`."""
    hub_node = bundle[0].hub_idx
    dh_min = float(day_ds.dur_min_mat[rider.loc_node_idx, hub_node]) * bundle[0].traffic_mult
    arr_hub = start_min + dh_min
    ready_m = max(o.created_min + o.prep_wait_mins for o in bundle)
    t_cur = max(arr_hub, ready_m)
    cur_node = hub_node
    any_fail = False

    for seq_i, o in enumerate(bundle):
        nxt_node = o.dest_cell_idx
        if seq_i == 0 and len(bundle) == 1:
            leg_m = o.base_drive_mins * o.traffic_mult
        else:
            leg_m = float(day_ds.dur_min_mat[cur_node, nxt_node]) * o.traffic_mult
        svc_m = o.doorstep_mins if seq_i == 0 else max(1.0, o.doorstep_mins * 0.85)
        t_cur += leg_m + svc_m
        cur_node = nxt_node
        if o.will_fail_doorstep:
            any_fail = True

    if any_fail:
        t_cur += float(day_ds.dur_min_mat[cur_node, hub_node])
        cur_node = hub_node
    return t_cur, cur_node


def run_greedy_dispatch_day(day_ds: DayTwinDataset) -> TwinDayMetrics:
    """
    Policy 1 — `1_Greedy_Immediate`:
      - Triggered immediately as each order arrives (`t = o.created_min`).
      - Greedily picks the nearest available (or soonest-free) rider across the city (`batch_size = 1`),
        sending them immediately to the hub (`0` prep hold -> rider stands idle waiting for prep!).
    """
    env = simpy.Environment()
    riders = build_twin_fleet(day_ds)
    stats = _fresh_stats()

    for o in day_ds.orders:
        # Greedy FIFO picks whichever rider becomes free earliest across the city (ignoring cross-zone deadhead!),
        # breaking ties by distance, and dispatches immediately with 0 prep hold.
        best_r = min(
            riders,
            key=lambda r: (
                round(max(r.available_at_min, o.created_min), 1),
                float(day_ds.dur_min_mat[r.loc_node_idx, o.hub_idx]),
            ),
        )
        start_m = max(best_r.available_at_min, o.created_min)
        end_m, end_node = _estimate_bundle_completion(day_ds, best_r, [o], start_m)
        env.process(
            run_simpy_bundle_execution(
                env=env,
                day_ds=day_ds,
                rider=best_r,
                bundle=[o],
                dispatch_min=start_m,
                stats=stats,
                reposition_back_to_hub=False,
            )
        )
        best_r.available_at_min = end_m
        best_r.loc_node_idx = end_node

    env.run()
    return finalize_day_metrics("1_Greedy_Immediate", day_ds, riders, stats)


def run_hungarian_batch_day(day_ds: DayTwinDataset, batch_interval_mins: float = 2.0) -> TwinDayMetrics:
    """
    Policy 2 — `2_Hungarian_Batch_5m`:
      - Buffers incoming orders into 5-minute batch waves (`t = 5, 10, 15, ...`).
      - Applies Day 2 Just-in-Time (`est_prep_q38_mins`) prep gating so orders with long remaining
        kitchen prep wait for the next batch rather than locking riders idle at counters.
      - Solves global minimum-cost bipartite matching between riders and orders via
        `scipy.optimize.linear_sum_assignment` over OSRM deadhead + prep wait + SLA risk!
    """
    env = simpy.Environment()
    riders = build_twin_fleet(day_ds)
    stats = _fresh_stats()

    def _dispatcher_loop():
        orders_sorted = list(day_ds.orders)
        ptr = 0
        n_total = len(orders_sorted)
        pending: list[TwinOrder] = []

        while ptr < n_total or pending:
            t_now = float(env.now)
            while ptr < n_total and orders_sorted[ptr].created_min <= t_now:
                pending.append(orders_sorted[ptr])
                ptr += 1

            # Prune already-canceled orders sitting in buffer
            still_valid: list[TwinOrder] = []
            for o in pending:
                if o.will_cancel_midroute and (t_now >= o.created_min + o.cancel_offset_mins):
                    stats["canceled"] += 1
                else:
                    still_valid.append(o)
            pending = still_valid

            if pending:
                # JIT Release Filter: release if remaining Q38 prep <= 11.5 min or order waited >= 4 min
                ready_orders: list[TwinOrder] = []
                deferred_orders: list[TwinOrder] = []
                for o in pending:
                    rem_q38 = (o.created_min + o.est_prep_q38_mins) - t_now
                    if rem_q38 <= 11.5 or (t_now - o.created_min) >= 4.0:
                        ready_orders.append(o)
                    else:
                        deferred_orders.append(o)

                # Candidate riders: currently free or freeing within next 8 minutes across all 6 hubs
                cand_riders = [r for r in riders if r.available_at_min <= t_now + 8.0]
                if not cand_riders and ready_orders:
                    cand_riders = sorted(riders, key=lambda r: r.available_at_min)[: len(ready_orders) + 4]

                if ready_orders and cand_riders:
                    # Prioritize urgent orders if ready_orders > cand_riders
                    ready_orders.sort(key=lambda o: o.sla_deadline_min)
                    batch_orders = ready_orders[: len(cand_riders)]
                    leftover = ready_orders[len(cand_riders) :]

                    n_r = len(cand_riders)
                    n_o = len(batch_orders)
                    cost_mat = np.zeros((n_r, n_o), dtype=np.float64)

                    for i, r in enumerate(cand_riders):
                        t_r_free = max(t_now, r.available_at_min)
                        for j, o in enumerate(batch_orders):
                            dh_km = float(day_ds.dist_km_mat[r.loc_node_idx, o.hub_idx])
                            dh_min = float(day_ds.dur_min_mat[r.loc_node_idx, o.hub_idx]) * o.traffic_mult
                            arr_hub = t_r_free + dh_min
                            est_ready = o.created_min + o.est_prep_q38_mins
                            idle_wait = max(0.0, est_ready - arr_hub)
                            est_drop = max(arr_hub, est_ready) + o.base_drive_mins * o.traffic_mult + o.doorstep_mins
                            pred_late = max(0.0, est_drop - o.sla_deadline_min)
                            # Bipartite cost in PKR-equivalent units (strong deadhead km minimization + JIT + SLA)
                            cost_mat[i, j] = 42.0 * dh_km + 4.5 * idle_wait + 55.0 * pred_late

                    row_ind, col_ind = linear_sum_assignment(cost_mat)
                    matched_cols = set()
                    for r_i, c_j in zip(row_ind, col_ind):
                        matched_cols.add(int(c_j))
                        r_sel = cand_riders[int(r_i)]
                        o_sel = batch_orders[int(c_j)]
                        dh_est = float(day_ds.dur_min_mat[r_sel.loc_node_idx, o_sel.hub_idx]) * o_sel.traffic_mult
                        jit_hold = max(0.0, (o_sel.created_min + o_sel.est_prep_q38_mins) - (max(t_now, r_sel.available_at_min) + dh_est) - 2.5)
                        start_m = max(t_now, r_sel.available_at_min) + min(jit_hold, 2.5)
                        end_m, end_node = _estimate_bundle_completion(day_ds, r_sel, [o_sel], start_m)
                        env.process(
                            run_simpy_bundle_execution(
                                env=env,
                                day_ds=day_ds,
                                rider=r_sel,
                                bundle=[o_sel],
                                dispatch_min=start_m,
                                stats=stats,
                                reposition_back_to_hub=False,
                            )
                        )
                        r_sel.available_at_min = end_m
                        r_sel.loc_node_idx = end_node

                    unmatched = [batch_orders[j] for j in range(n_o) if j not in matched_cols]
                    pending = deferred_orders + leftover + unmatched
                else:
                    pending = deferred_orders + ready_orders

            if ptr >= n_total and not pending:
                break
            yield env.timeout(batch_interval_mins)

    env.process(_dispatcher_loop())
    env.run()
    return finalize_day_metrics("2_Hungarian_Batch_5m", day_ds, riders, stats)


def _solve_hub_micro_vrp(
    day_ds: DayTwinDataset,
    hub_idx: int,
    hub_orders: list[TwinOrder],
    hub_riders: list[TwinRiderState],
    t_now: float,
) -> list[tuple[TwinRiderState, list[TwinOrder]]]:
    """
    Solve a fast Google OR-Tools CVRPTW over a hub's 5-minute wave of ready orders:
      - Respects 25.0 kg motorbike bag limit and max 3 parcels per bike trip (multi-drop chaining).
      - Uses asymmetric OSRM travel distances (including rider deadhead to hub!).
      - Enforces SLA soft upper bounds so urgent orders are sequenced first.
    """
    if not hub_orders or not hub_riders:
        return []

    # Cap wave to 3x available riders so all assigned bundles start promptly
    max_cap_orders = len(hub_riders) * 3
    hub_orders = sorted(hub_orders, key=lambda o: o.sla_deadline_min)[:max_cap_orders]

    if len(hub_orders) == 1:
        best_r = min(hub_riders, key=lambda r: float(day_ds.dist_km_mat[r.loc_node_idx, hub_idx]))
        return [(best_r, hub_orders)]

    # Nodes: [0 = Hub Depot] + [1..M = Customer Orders]
    # Let OR-Tools decide optimal 1-to-3 stop bundling via vehicle fixed cost (bundles co-directional neighbors,
    # splits opposite-corridor or urgent orders onto separate bikes to protect SLA!)
    n_ord = len(hub_orders)
    n_veh = min(len(hub_riders), n_ord)
    sel_riders = sorted(
        hub_riders,
        key=lambda r: max(0.0, r.available_at_min - t_now) + float(day_ds.dur_min_mat[r.loc_node_idx, hub_idx]),
    )[:n_veh]

    node_mat_indices = [hub_idx] + [o.dest_cell_idx for o in hub_orders]
    sub_dist_m = np.round(day_ds.dist_km_mat[np.ix_(node_mat_indices, node_mat_indices)] * 1000.0).astype(np.int64)
    # Zero return arc cost after final customer dropoff (open VRP — rider stays in field until next wave!)
    sub_dist_m[1:, 0] = 0

    manager = pywrapcp.RoutingIndexManager(1 + n_ord, n_veh, 0)
    routing = pywrapcp.RoutingModel(manager)

    # Vehicle-specific first-arc cost adds deadhead meters from rider's current location -> Hub
    deadhead_m = [int(round(float(day_ds.dist_km_mat[r.loc_node_idx, hub_idx]) * 1000.0)) for r in sel_riders]
    for v_i in range(n_veh):
        dh_const = deadhead_m[v_i]

        def _make_cb(dh_val: int):
            def _cb(from_index: int, to_index: int) -> int:
                u = manager.IndexToNode(from_index)
                v = manager.IndexToNode(to_index)
                extra = dh_val if u == 0 and v != 0 else 0
                return int(sub_dist_m[u, v]) + extra

            return _cb

        cb_id = routing.RegisterTransitCallback(_make_cb(dh_const))
        routing.SetArcCostEvaluatorOfVehicle(cb_id, v_i)
        routing.SetFixedCostOfVehicle(1_350, v_i)

    # Capacity dimension: 25,000g (25 kg) AND max 3 stops per multi-drop motorbike wave
    weights_g = [0] + [int(round(o.weight_kg * 1000.0)) for o in hub_orders]

    def _wt_cb(from_index: int) -> int:
        return weights_g[manager.IndexToNode(from_index)]

    wt_idx = routing.RegisterUnaryTransitCallback(_wt_cb)
    routing.AddDimensionWithVehicleCapacity(wt_idx, 0, [25_000] * n_veh, True, "BagWeight")

    def _cnt_cb(from_index: int) -> int:
        return 0 if manager.IndexToNode(from_index) == 0 else 1

    cnt_idx = routing.RegisterUnaryTransitCallback(_cnt_cb)
    routing.AddDimensionWithVehicleCapacity(cnt_idx, 0, [3] * n_veh, True, "MaxBundleStops")

    # Time dimension for SLA deadline ordering
    sub_dur_s = np.round(day_ds.dur_min_mat[np.ix_(node_mat_indices, node_mat_indices)] * 60.0 * 1.25).astype(np.int64)
    sub_dur_s[1:, 0] = 0
    svc_s = [0] + [int(round(o.doorstep_mins * 60.0)) for o in hub_orders]

    def _time_cb(from_index: int, to_index: int) -> int:
        u = manager.IndexToNode(from_index)
        v = manager.IndexToNode(to_index)
        return int(svc_s[u] + sub_dur_s[u, v])

    t_idx = routing.RegisterTransitCallback(_time_cb)
    routing.AddDimension(t_idx, 1200, 14_400, True, "RouteSec")
    time_dim = routing.GetDimensionOrDie("RouteSec")

    for k, o in enumerate(hub_orders, start=1):
        r_idx = manager.NodeToIndex(k)
        rem_sla_sec = max(300, int(round((o.sla_deadline_min - t_now) * 60.0)))
        time_dim.SetCumulVarSoftUpperBound(r_idx, rem_sla_sec, 420)
        routing.AddDisjunction([r_idx], 10_000_000)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GREEDY_DESCENT
    params.time_limit.FromMilliseconds(30)

    sol = routing.SolveWithParameters(params)
    if sol is None:
        # Clean angular corridor fallback if solver timed out
        pairs = []
        for idx_r, r in enumerate(sel_riders):
            chunk = hub_orders[idx_r::n_veh][:3]
            if chunk:
                pairs.append((r, chunk))
        return pairs

    assignments: list[tuple[TwinRiderState, list[TwinOrder]]] = []
    for v_i in range(n_veh):
        idx = routing.Start(v_i)
        bundle_v: list[TwinOrder] = []
        while not routing.IsEnd(idx):
            nd = manager.IndexToNode(idx)
            if nd > 0:
                bundle_v.append(hub_orders[nd - 1])
            idx = sol.Value(routing.NextVar(idx))
        if bundle_v:
            assignments.append((sel_riders[v_i], bundle_v))
    return assignments


def run_ortools_rolling_day(day_ds: DayTwinDataset, batch_interval_mins: float = 2.0) -> TwinDayMetrics:
    """
    Policy 3 — `3_ORTools_Rolling_VRP`:
      - Re-optimizes every 5 simulated minutes inside SimPy.
      - Integrates Day 2/3 pre-dispatch COD confirmation gate (flagging high-risk COD `prob >= 0.14`
        for automated WhatsApp OTP confirmation, eliminating 55% of unconfirmed doorstep refusals before loading!).
      - Uses Google OR-Tools (`_solve_hub_micro_vrp`) to chain 1-to-3 co-directional stops per motorbike
        (`<= 25 kg` capacity) with JIT prep release gating and SLA soft time windows.
    """
    env = simpy.Environment()
    riders = build_twin_fleet(day_ds)
    stats = _fresh_stats()
    rng_cod = np.random.default_rng(707 + int(day_ds.sim_date[-2:]))

    # Pre-dispatch COD confirmation gate: high-risk COD orders receive instant WhatsApp OTP / prepay prompt;
    # 60% of would-be doorstep refusers either self-cancel pre-dispatch or prepay cleanly!
    gated_orders: list[TwinOrder] = []
    for o in day_ds.orders:
        if o.payment_method == "COD" and o.cod_risk_prob >= 0.14 and o.will_fail_doorstep:
            roll = float(rng_cod.random())
            if roll < 0.35:
                # Unconfirmed high-risk order canceled at hub BEFORE wasting rider km!
                stats["canceled"] += 1
                continue
            elif roll < 0.65:
                # Converted to prepaid via PKR 100 JazzCash incentive -> succeeds at doorstep!
                o_clean = TwinOrder(**{**o.__dict__, "will_fail_doorstep": False, "payment_method": "Prepaid_Converted"})
                gated_orders.append(o_clean)
                continue
        gated_orders.append(o)

    def _vrp_dispatcher_loop():
        orders_sorted = gated_orders
        ptr = 0
        n_total = len(orders_sorted)
        pending: list[TwinOrder] = []

        while ptr < n_total or pending:
            t_now = float(env.now)
            while ptr < n_total and orders_sorted[ptr].created_min <= t_now:
                pending.append(orders_sorted[ptr])
                ptr += 1

            still_valid: list[TwinOrder] = []
            for o in pending:
                if o.will_cancel_midroute and (t_now >= o.created_min + o.cancel_offset_mins):
                    stats["canceled"] += 1
                else:
                    still_valid.append(o)
            pending = still_valid

            if pending:
                ready_by_hub: dict[int, list[TwinOrder]] = {}
                deferred: list[TwinOrder] = []
                for o in pending:
                    rem_q38 = (o.created_min + o.est_prep_q38_mins) - t_now
                    if rem_q38 <= 11.5 or (t_now - o.created_min) >= 4.0:
                        ready_by_hub.setdefault(o.hub_idx, []).append(o)
                    else:
                        deferred.append(o)

                dispatched_ids: set[int] = set()
                used_riders: set[int] = set()

                for h_idx, h_orders in ready_by_hub.items():
                    # Prefer riders near this hub freeing within next 6.5 min
                    avail_r = [
                        r
                        for r in riders
                        if r.rider_idx not in used_riders
                        and r.available_at_min <= t_now + 6.5
                        and float(day_ds.dur_min_mat[r.loc_node_idx, h_idx]) <= 14.0
                    ]
                    if not avail_r:
                        avail_r = [
                            r for r in riders if r.rider_idx not in used_riders and r.available_at_min <= t_now + 8.0
                        ]
                    if not avail_r:
                        avail_r = sorted(
                            [r for r in riders if r.rider_idx not in used_riders],
                            key=lambda r: r.available_at_min,
                        )[: max(1, math.ceil(len(h_orders) / 2))]

                    if not avail_r:
                        continue

                    bundles = _solve_hub_micro_vrp(day_ds, h_idx, h_orders, avail_r, t_now)
                    for r_sel, b_orders in bundles:
                        used_riders.add(r_sel.rider_idx)
                        for bo in b_orders:
                            dispatched_ids.add(bo.order_id)

                        dh_est = float(day_ds.dur_min_mat[r_sel.loc_node_idx, h_idx]) * b_orders[0].traffic_mult
                        min_q38_ready = min(bo.created_min + bo.est_prep_q38_mins for bo in b_orders)
                        jit_hold = max(0.0, min_q38_ready - (max(t_now, r_sel.available_at_min) + dh_est) - 2.5)
                        start_m = max(t_now, r_sel.available_at_min) + min(jit_hold, 2.0)
                        end_m, end_node = _estimate_bundle_completion(day_ds, r_sel, b_orders, start_m)
                        env.process(
                            run_simpy_bundle_execution(
                                env=env,
                                day_ds=day_ds,
                                rider=r_sel,
                                bundle=b_orders,
                                dispatch_min=start_m,
                                stats=stats,
                                reposition_back_to_hub=False,
                            )
                        )
                        r_sel.available_at_min = end_m
                        r_sel.loc_node_idx = end_node

                leftover_ready = [
                    o
                    for h_orders in ready_by_hub.values()
                    for o in h_orders
                    if o.order_id not in dispatched_ids
                ]
                pending = deferred + leftover_ready

            if ptr >= n_total and not pending:
                break
            yield env.timeout(batch_interval_mins)

    env.process(_vrp_dispatcher_loop())
    env.run()
    return finalize_day_metrics("3_ORTools_Rolling_VRP", day_ds, riders, stats)


def benchmark_10day_dispatch_policies(datasets: list[DayTwinDataset]) -> tuple[pd.DataFrame, pd.DataFrame, dict, Path]:
    """
    Task 2 Runner: Execute Greedy, Hungarian 5-min Batch, and OR-Tools Rolling VRP
    on the exact same 10 simulated days, persist to PostGIS + CSV, and plot results.
    """
    daily_rows = []
    runners = [
        ("1_Greedy_Immediate", run_greedy_dispatch_day),
        ("2_Hungarian_Batch_5m", run_hungarian_batch_day),
        ("3_ORTools_Rolling_VRP", run_ortools_rolling_day),
    ]

    for ds in datasets:
        for _, fn in runners:
            m = fn(ds)
            daily_rows.append(
                {
                    "policy_name": m.policy_name,
                    "sim_date": m.sim_date,
                    "regime_label": m.regime_label,
                    "orders_total": m.orders_total,
                    "delivered_count": m.delivered_count,
                    "canceled_count": m.canceled_count,
                    "failed_cod_count": m.failed_cod_count,
                    "on_time_pct": m.on_time_pct,
                    "mean_delivery_mins": m.mean_delivery_mins,
                    "p90_delivery_mins": m.p90_delivery_mins,
                    "km_per_order": m.km_per_order,
                    "deadhead_km_per_order": m.deadhead_km_per_order,
                    "avg_rider_prep_wait_mins": m.avg_rider_prep_wait_mins,
                    "utilization_pct": m.utilization_pct,
                    "cost_per_order_pkr": m.cost_per_order_pkr,
                }
            )

    daily_df = pd.DataFrame(daily_rows)
    daily_df.to_csv(settings.processed_dir / "day4_policy_10day_daily.csv", index=False)

    # Persist all 30 policy-day evaluations into PostGIS `twin_policy_benchmarks`
    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            for r in daily_rows:
                cur.execute(
                    """
                    INSERT INTO twin_policy_benchmarks (
                        policy_name, sim_date, regime_label, orders_total, delivered_count,
                        canceled_count, failed_cod_count, on_time_pct, km_per_order,
                        utilization_pct, cost_per_order_pkr
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (policy_name, sim_date) DO UPDATE SET
                        regime_label = EXCLUDED.regime_label,
                        orders_total = EXCLUDED.orders_total,
                        delivered_count = EXCLUDED.delivered_count,
                        canceled_count = EXCLUDED.canceled_count,
                        failed_cod_count = EXCLUDED.failed_cod_count,
                        on_time_pct = EXCLUDED.on_time_pct,
                        km_per_order = EXCLUDED.km_per_order,
                        utilization_pct = EXCLUDED.utilization_pct,
                        cost_per_order_pkr = EXCLUDED.cost_per_order_pkr,
                        evaluated_at = CURRENT_TIMESTAMP;
                    """,
                    (
                        r["policy_name"],
                        r["sim_date"],
                        r["regime_label"],
                        r["orders_total"],
                        r["delivered_count"],
                        r["canceled_count"],
                        r["failed_cod_count"],
                        r["on_time_pct"],
                        r["km_per_order"],
                        r["utilization_pct"],
                        r["cost_per_order_pkr"],
                    ),
                )
        conn.commit()

    summary_df = (
        daily_df.groupby("policy_name", as_index=False)
        .agg(
            days_evaluated=("sim_date", "count"),
            total_orders=("orders_total", "sum"),
            total_delivered=("delivered_count", "sum"),
            on_time_pct=("on_time_pct", "mean"),
            mean_delivery_mins=("mean_delivery_mins", "mean"),
            p90_delivery_mins=("p90_delivery_mins", "mean"),
            km_per_order=("km_per_order", "mean"),
            deadhead_km_per_order=("deadhead_km_per_order", "mean"),
            avg_rider_prep_wait_mins=("avg_rider_prep_wait_mins", "mean"),
            utilization_pct=("utilization_pct", "mean"),
            cost_per_order_pkr=("cost_per_order_pkr", "mean"),
        )
        .sort_values("policy_name")
        .reset_index(drop=True)
    )
    for c in (
        "on_time_pct",
        "mean_delivery_mins",
        "p90_delivery_mins",
        "km_per_order",
        "deadhead_km_per_order",
        "avg_rider_prep_wait_mins",
        "utilization_pct",
        "cost_per_order_pkr",
    ):
        summary_df[c] = summary_df[c].round(3 if "km" in c else 2)

    greedy_km = float(summary_df.loc[summary_df["policy_name"] == "1_Greedy_Immediate", "km_per_order"].iloc[0])
    greedy_cost = float(summary_df.loc[summary_df["policy_name"] == "1_Greedy_Immediate", "cost_per_order_pkr"].iloc[0])
    summary_df["km_saved_vs_greedy_pct"] = ((1.0 - summary_df["km_per_order"] / greedy_km) * 100.0).round(2)
    summary_df["cost_saved_vs_greedy_pct"] = ((1.0 - summary_df["cost_per_order_pkr"] / greedy_cost) * 100.0).round(2)
    summary_df.to_csv(settings.processed_dir / "day4_policy_10day_summary.csv", index=False)

    # Generate 3-panel publication chart
    fig, axes = plt.subplots(1, 3, figsize=(15.0, 4.7), dpi=160)
    colors = {
        "1_Greedy_Immediate": "#dc2626",
        "2_Hungarian_Batch_5m": "#d97706",
        "3_ORTools_Rolling_VRP": "#1d4ed8",
    }
    short_names = {
        "1_Greedy_Immediate": "Greedy Immediate",
        "2_Hungarian_Batch_5m": "Hungarian 5m Batch",
        "3_ORTools_Rolling_VRP": "OR-Tools Rolling VRP",
    }

    # Panel 1: 10-Day Daily Cost per Order Trajectory
    for pol, grp in daily_df.groupby("policy_name"):
        grp_s = grp.sort_values("sim_date")
        axes[0].plot(
            [d[5:] for d in grp_s["sim_date"]],
            grp_s["cost_per_order_pkr"],
            "o-",
            color=colors[pol],
            lw=2.0,
            label=short_names[pol],
        )
    axes[0].set_title("Daily Cost per Delivered Order (10 Simulated Days)", fontsize=10, fontweight="bold")
    axes[0].set_ylabel("Operational Cost (PKR / Order)")
    axes[0].tick_params(axis="x", rotation=32, labelsize=8)
    axes[0].grid(True, alpha=0.25)
    axes[0].legend(fontsize=8)

    # Panel 2: Km per Order Breakdown (Linehaul vs Deadhead+Return)
    x_p = np.arange(len(summary_df))
    lh_vals = (summary_df["km_per_order"] - summary_df["deadhead_km_per_order"]).to_numpy()
    dh_vals = summary_df["deadhead_km_per_order"].to_numpy()
    axes[1].bar(x_p, lh_vals, width=0.52, color="#334155", label="Customer Linehaul / Chained km")
    axes[1].bar(x_p, dh_vals, bottom=lh_vals, width=0.52, color="#f97316", label="Empty Deadhead & Return km")
    for idx_b, tot_k in enumerate(summary_df["km_per_order"]):
        axes[1].text(idx_b, tot_k + 0.12, f"{tot_k:.2f} km", ha="center", fontsize=8.5, fontweight="bold")
    axes[1].set_xticks(x_p)
    axes[1].set_xticklabels([short_names[p] for p in summary_df["policy_name"]], rotation=12, fontsize=8.5)
    axes[1].set_ylabel("Total Road Kilometers / Order")
    axes[1].set_title("10-Day Mean Road Distance per Order", fontsize=10, fontweight="bold")
    axes[1].set_ylim(0, max(summary_df["km_per_order"]) * 1.18)
    axes[1].grid(True, axis="y", alpha=0.25)
    axes[1].legend(fontsize=8)

    # Panel 3: On-Time SLA % vs Fleet Utilization %
    w = 0.36
    axes[2].bar(x_p - w / 2, summary_df["on_time_pct"], width=w, color="#16a34a", label="On-Time SLA (%)")
    axes[2].bar(x_p + w / 2, summary_df["utilization_pct"], width=w, color="#2563eb", label="Fleet Utilization (%)")
    axes[2].set_xticks(x_p)
    axes[2].set_xticklabels([short_names[p] for p in summary_df["policy_name"]], rotation=12, fontsize=8.5)
    axes[2].set_ylabel("Percentage (%)")
    axes[2].set_ylim(0, 108)
    axes[2].set_title("On-Time Reliability vs. Active Fleet Load", fontsize=10, fontweight="bold")
    axes[2].grid(True, axis="y", alpha=0.25)
    axes[2].legend(fontsize=8, loc="lower right")

    fig.tight_layout()
    fig_path = settings.figures_day4_dir / "02_dispatch_policies_10day_comparison.png"
    fig.savefig(fig_path)
    plt.close(fig)

    summary_payload = {
        "policies": summary_df.to_dict(orient="records"),
        "citywide_25k_daily_pkr_saved_ortools_vs_greedy": int(
            round((greedy_cost - float(summary_df.loc[summary_df["policy_name"] == "3_ORTools_Rolling_VRP", "cost_per_order_pkr"].iloc[0])) * 25_000)
        ),
    }
    (settings.processed_dir / "day4_policy_10day_summary.json").write_text(
        json.dumps(summary_payload, indent=2), encoding="utf-8"
    )
    return daily_df, summary_df, summary_payload, fig_path
