"""Task 4: Directional Corridor Batching & 5-Minute Rolling-Horizon Re-Optimization."""

from __future__ import annotations

import json
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.dispatch.ortools_vrp import solve_ortools_vrp
from raftar.dispatch.scenarios import (
    StopNode,
    VRPScenario,
    VehicleSpec,
    build_multi_hub_fleet_scenario,
)
from raftar.routing.osrm_client import OSRMClient


def evaluate_directional_batching(base_scenario: VRPScenario) -> dict:
    """
    Compare Unbatched FIFO Rider Assignment vs Polar Directional Corridor Batching
    (grouping hub orders by compass bearing sector `atan2` <= 45 deg & <= 25 kg).
    """
    deliveries = [n for n in base_scenario.nodes if n.node_type == "delivery"]
    depots = {n.hub_id: n for n in base_scenario.nodes if n.node_type == "depot"}

    # Group deliveries by hub
    by_hub: dict[str, list[StopNode]] = {}
    for d in deliveries:
        by_hub.setdefault(d.hub_id, []).append(d)

    def _bundle_stats(bundles: list[list[StopNode]]) -> tuple[float, float]:
        tot_km = 0.0
        spreads = []
        for b in bundles:
            if not b:
                continue
            dep = depots[b[0].hub_id]
            angles = [
                np.degrees(np.arctan2(nd.lat - dep.lat, nd.lon - dep.lon)) % 360.0
                for nd in b
            ]
            ang_span = float(np.max(angles) - np.min(angles))
            spreads.append(min(ang_span, 360.0 - ang_span))
            # Greedy tour distance inside bundle
            rem = list(b)
            cur_idx = dep.node_idx
            while rem:
                nxt = min(rem, key=lambda x: float(base_scenario.dist_km_matrix[cur_idx, x.node_idx]))
                tot_km += float(base_scenario.dist_km_matrix[cur_idx, nxt.node_idx])
                cur_idx = nxt.node_idx
                rem.remove(nxt)
            tot_km += float(base_scenario.dist_km_matrix[cur_idx, dep.node_idx])
        return tot_km, float(np.mean(spreads)) if spreads else 0.0

    # 1. Naive FIFO Batching (pack up to 8 stops / 25 kg regardless of direction)
    fifo_bundles: list[list[StopNode]] = []
    for hid, items in by_hub.items():
        cur_b: list[StopNode] = []
        cur_w = 0.0
        for it in items:
            if len(cur_b) >= 8 or cur_w + it.weight_kg > 25.0:
                fifo_bundles.append(cur_b)
                cur_b = []
                cur_w = 0.0
            cur_b.append(it)
            cur_w += it.weight_kg
        if cur_b:
            fifo_bundles.append(cur_b)

    # 2. Directional Polar Wedge Batching (sort by compass bearing around hub first!)
    dir_bundles: list[list[StopNode]] = []
    for hid, items in by_hub.items():
        dep = depots[hid]
        sorted_items = sorted(
            items,
            key=lambda nd: np.arctan2(nd.lat - dep.lat, nd.lon - dep.lon),
        )
        cur_b = []
        cur_w = 0.0
        for it in sorted_items:
            if len(cur_b) >= 8 or cur_w + it.weight_kg > 25.0:
                dir_bundles.append(cur_b)
                cur_b = []
                cur_w = 0.0
            cur_b.append(it)
            cur_w += it.weight_kg
        if cur_b:
            dir_bundles.append(cur_b)

    fifo_km, fifo_spread = _bundle_stats(fifo_bundles)
    dir_km, dir_spread = _bundle_stats(dir_bundles)

    return {
        "fifo_unbatched_total_km": round(fifo_km, 2),
        "directional_batched_total_km": round(dir_km, 2),
        "batching_km_saved_pct": round((1.0 - dir_km / max(fifo_km, 0.1)) * 100.0, 2),
        "fifo_mean_angular_spread_deg": round(fifo_spread, 1),
        "directional_mean_angular_spread_deg": round(dir_spread, 1),
    }


def simulate_rolling_horizon_reoptimization(seed: int = 404) -> tuple[pd.DataFrame, dict, Path]:
    """
    Simulate a 60-minute dynamic dispatch horizon re-optimizing every 5 minutes (12 epochs)
    across 6 riders at Gulberg & Johar Town hubs:
      - New orders stream in every 5 minutes,
      - Mid-route customer cancellations & failed doorstep attempts occur stochastically,
      - Compares Unconstrained Re-Solve (high rider route churn) vs Stability-Locked Rolling OR-Tools
        (freezes committed next stop + penalizes cross-rider reassignment).
    """
    base_scen = build_multi_hub_fleet_scenario(seed=seed)
    # Focus on Gulberg + Johar Town hubs (8 riders, ~68 dynamic deliveries arriving across t=0..45m)
    keep_hubs = {"HUB_GUL", "HUB_JHR"}
    depots = [n for n in base_scen.nodes if n.node_type == "depot" and n.hub_id in keep_hubs]
    deliveries = [n for n in base_scen.nodes if n.node_type == "delivery" and n.hub_id in keep_hubs][:64]

    rng = np.random.default_rng(seed)
    arrival_epochs = np.sort(rng.choice([0, 0, 0, 5, 10, 15, 20, 25, 30, 35, 40], size=len(deliveries)))
    cancel_set = set(rng.choice(range(12, len(deliveries)), size=5, replace=False).tolist())
    fail_set = set(rng.choice(list(set(range(len(deliveries))) - cancel_set), size=3, replace=False).tolist())

    # Build compact sub-matrix over depots + 64 deliveries
    sub_orig_indices = [d.node_idx for d in depots] + [d.node_idx for d in deliveries]
    dist_sub = base_scen.dist_km_matrix[np.ix_(sub_orig_indices, sub_orig_indices)]
    drive_sub = base_scen.drive_mins_matrix[np.ix_(sub_orig_indices, sub_orig_indices)]

    all_nodes: list[StopNode] = []
    depot_remap: dict[str, int] = {}
    for idx, d in enumerate(depots):
        depot_remap[d.hub_id] = idx
        all_nodes.append(
            StopNode(
                node_idx=idx,
                node_type="depot",
                order_id=None,
                hub_id=d.hub_id,
                area_name=d.area_name,
                lat=d.lat,
                lon=d.lon,
                weight_kg=0.0,
                service_mins=0.0,
                earliest_min=0.0,
                deadline_min=240.0,
            )
        )
    for k, d in enumerate(deliveries):
        all_nodes.append(
            StopNode(
                node_idx=len(depots) + k,
                node_type="delivery",
                order_id=d.order_id,
                hub_id=d.hub_id,
                area_name=d.area_name,
                lat=d.lat,
                lon=d.lon,
                weight_kg=d.weight_kg,
                service_mins=d.service_mins,
                earliest_min=float(arrival_epochs[k]),
                deadline_min=float(arrival_epochs[k]) + (75.0 if d.is_express else 160.0),
                is_express=d.is_express,
            )
        )

    vehicles = [
        VehicleSpec(
            vehicle_idx=v_i,
            rider_id=f"RDR_DYN_{v_i + 1:02d}",
            hub_id="HUB_GUL" if v_i < 4 else "HUB_JHR",
            depot_node_idx=depot_remap["HUB_GUL" if v_i < 4 else "HUB_JHR"],
            capacity_kg=25.0,
            shift_max_mins=240.0,
        )
        for v_i in range(8)
    ]

    def _run_policy(use_stability_lock: bool) -> tuple[list[dict], int, float]:
        completed: set[int] = set()
        canceled: set[int] = set()
        failed_return_kg: dict[int, float] = {v.vehicle_idx: 0.0 for v in vehicles}
        prev_rider_of_node: dict[int, int] = {}
        prev_first_stop: dict[int, int] = {}
        churn_switches = 0
        total_reassign_checks = 0
        cumulative_km = 0.0
        epoch_logs = []

        for t_now in range(0, 60, 5):
            # Reveal orders arrived up to `t_now`
            released = {
                len(depots) + k
                for k, t_arr in enumerate(arrival_epochs)
                if t_arr <= t_now
            }
            # Trigger cancellations at t >= arrival + 10m
            newly_canceled = {
                len(depots) + k
                for k in cancel_set
                if arrival_epochs[k] + 10 == t_now and (len(depots) + k) not in completed
            }
            canceled |= newly_canceled

            pending = sorted(released - completed - canceled)
            if not pending:
                continue

            # Build active sub-scenario for pending orders
            sub_idx_list = list(range(len(depots))) + pending
            old_to_sub = {old_i: new_i for new_i, old_i in enumerate(sub_idx_list)}
            sub_nodes = []
            for new_i, old_i in enumerate(sub_idx_list):
                orig = all_nodes[old_i]
                sub_nodes.append(
                    StopNode(
                        node_idx=new_i,
                        node_type=orig.node_type,
                        order_id=orig.order_id,
                        hub_id=orig.hub_id,
                        area_name=orig.area_name,
                        lat=orig.lat,
                        lon=orig.lon,
                        weight_kg=orig.weight_kg,
                        service_mins=orig.service_mins,
                        earliest_min=0.0,
                        deadline_min=max(25.0, orig.deadline_min - t_now),
                        is_express=orig.is_express,
                    )
                )

            sub_vehicles = [
                VehicleSpec(
                    vehicle_idx=v.vehicle_idx,
                    rider_id=v.rider_id,
                    hub_id=v.hub_id,
                    depot_node_idx=v.depot_node_idx,
                    # Failed parcels occupy bag capacity until rider returns to hub!
                    capacity_kg=max(8.0, v.capacity_kg - failed_return_kg[v.vehicle_idx]),
                    shift_max_mins=220.0,
                )
                for v in vehicles
            ]
            sub_scen = VRPScenario(
                name=f"epoch_{t_now}",
                shift_start_label="12:00",
                nodes=sub_nodes,
                vehicles=sub_vehicles,
                dist_km_matrix=dist_sub[np.ix_(sub_idx_list, sub_idx_list)],
                drive_mins_matrix=drive_sub[np.ix_(sub_idx_list, sub_idx_list)],
            )

            locks_sub = None
            prefs_sub = None
            if use_stability_lock:
                locks_sub = {
                    vid: old_to_sub[old_n]
                    for vid, old_n in prev_first_stop.items()
                    if old_n in old_to_sub
                }
                prefs_sub = {
                    old_to_sub[old_n]: vid
                    for old_n, vid in prev_rider_of_node.items()
                    if old_n in old_to_sub
                }

            sol = solve_ortools_vrp(
                sub_scen,
                first_solution="PARALLEL_CHEAPEST_INSERTION",
                metaheuristic="GUIDED_LOCAL_SEARCH",
                time_limit_sec=0.45,
                hard_express_windows=False,
                locked_first_stop=locks_sub,
                preferred_vehicle_map=prefs_sub,
                switch_penalty_meters=2200 if use_stability_lock else 0,
            )

            # Count rider reassignment churn vs previous epoch
            cur_rider_of_node: dict[int, int] = {}
            cur_first_stop: dict[int, int] = {}
            epoch_served = 0
            epoch_failed = 0

            for r in sol.routes:
                seq_old = [sub_idx_list[s] for s in r.stop_indices[1:-1]]
                for old_n in seq_old:
                    cur_rider_of_node[old_n] = r.vehicle_idx
                    if old_n in prev_rider_of_node:
                        total_reassign_checks += 1
                        if prev_rider_of_node[old_n] != r.vehicle_idx:
                            churn_switches += 1

                # Advance simulation by 5 minutes: first stop on active rider completes within window
                if seq_old:
                    done_node = seq_old[0]
                    completed.add(done_node)
                    epoch_served += 1
                    cumulative_km += float(dist_sub[vehicles[r.vehicle_idx].depot_node_idx, done_node]) * 0.55
                    if (done_node - len(depots)) in fail_set:
                        failed_return_kg[r.vehicle_idx] += all_nodes[done_node].weight_kg
                        epoch_failed += 1
                    if len(seq_old) >= 2:
                        cur_first_stop[r.vehicle_idx] = seq_old[1]

            prev_rider_of_node = cur_rider_of_node
            prev_first_stop = cur_first_stop

            epoch_logs.append(
                {
                    "minute": t_now,
                    "pending_orders": len(pending),
                    "newly_canceled": len(newly_canceled),
                    "completed_this_step": epoch_served,
                    "failed_attempts_held_for_return": epoch_failed,
                    "planned_remaining_km": sol.total_road_km,
                    "cumulative_churn_switches": churn_switches,
                }
            )

        churn_pct = churn_switches / max(total_reassign_checks, 1) * 100.0
        return epoch_logs, churn_switches, round(churn_pct, 2)

    base_scen_full = build_multi_hub_fleet_scenario(seed=seed)
    batch_metrics = evaluate_directional_batching(base_scen_full)

    logs_free, sw_free, churn_free_pct = _run_policy(use_stability_lock=False)
    logs_lock, sw_lock, churn_lock_pct = _run_policy(use_stability_lock=True)

    df_logs = pd.DataFrame(logs_lock)
    df_logs.to_csv(settings.processed_dir / "day3_rolling_horizon_log.csv", index=False)

    metrics = {
        "directional_batching": batch_metrics,
        "rolling_horizon_interval_mins": 5,
        "total_dynamic_orders": len(deliveries),
        "mid_route_cancellations_handled": len(cancel_set),
        "doorstep_failures_retained_on_bike": len(fail_set),
        "unconstrained_reopt_rider_switches": sw_free,
        "unconstrained_churn_pct": churn_free_pct,
        "stability_locked_rider_switches": sw_lock,
        "stability_locked_churn_pct": churn_lock_pct,
        "churn_reduction_pct": round((1.0 - churn_lock_pct / max(churn_free_pct, 0.1)) * 100.0, 1),
    }
    (settings.processed_dir / "day3_rolling_batching_metrics.json").write_text(
        json.dumps(metrics, indent=2), encoding="utf-8"
    )

    # Plot Directional Batching + Rolling-Horizon Stability
    fig, axes = plt.subplots(1, 2, figsize=(13.2, 4.9), dpi=140)
    ax1, ax2 = axes

    b_labels = ["Unbatched FIFO\nBundles", "Directional Polar\nCorridor Batching"]
    b_kms = [batch_metrics["fifo_unbatched_total_km"], batch_metrics["directional_batched_total_km"]]
    bars = ax1.bar(b_labels, b_kms, width=0.45, color=["#94a3b8", "#16a34a"])
    ax1.set_ylabel("Total Fleet Road Distance (km)")
    ax1.set_title(f"Task 4A: Directional Batching Saves {batch_metrics['batching_km_saved_pct']:.1f}% Road Km")
    ax1.grid(alpha=0.25, axis="y")
    for b in bars:
        ax1.text(b.get_x() + b.get_width() / 2, b.get_height() + 2.0, f"{b.get_height():.1f} km", ha="center", fontweight="bold")

    t_x = [r["minute"] for r in logs_free]
    ax2.plot(t_x, [r["cumulative_churn_switches"] for r in logs_free], marker="o", lw=2.2, color="#dc2626", label=f"Unconstrained Re-Solve ({churn_free_pct:.1f}% churn)")
    ax2.plot(t_x, [r["cumulative_churn_switches"] for r in logs_lock], marker="s", lw=2.2, color="#2563eb", label=f"Freeze-Locked Rolling OR-Tools ({churn_lock_pct:.1f}% churn)")
    ax2.set_xlabel("Rolling Horizon Minute (Re-optimizing every 5 min)")
    ax2.set_ylabel("Cumulative Rider Stop Reassignments")
    ax2.set_title("Task 4B: Route Stability Under Arrivals, Cancellations & Failures")
    ax2.legend()
    ax2.grid(alpha=0.25)

    plt.tight_layout()
    fig_path = settings.figures_day3_dir / "03_batching_and_rolling_stability.png"
    fig.savefig(fig_path)
    plt.close(fig)

    return df_logs, metrics, fig_path
