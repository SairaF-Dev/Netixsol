"""Current operations vs the platform, on the same 10 simulated days (Day 4 digital twin).

Current operations = the Day 4 twin's replay of how dispatch runs today, the replay that matches
PostGIS history within ~6% (delivery minutes, on-time, km, utilisation, COD refusals):
  * each hub's riders serve that hub; the dispatcher books the rider who will be free soonest and
    sends them so their ride to the hub overlaps the kitchen wait; riders drift back toward the hub;
  * one order per trip; every COD order goes out.
Platform = the same replay plus what the platform changes that the twin can represent:
  * same-direction pairing (Day 3 batching): a new order joins a rider already booked at that hub
    when the two customers are within PAIR_KM by road and the rider leaves at most PAIR_DELAY_MIN later;
  * the COD check (Day 2 model): the riskiest 10% of COD orders need OTP/prepayment before dispatch.
Both are judged against the same fixed promise (the twin's SLA), so the ETA model's better quotes are
reported separately from the Day 2 test set, not mixed into on-time.

The Day 4 "greedy" and "Hungarian" policies are also run for reference. They only use riders who are
free at that moment and let riders drift, so in this twin both do worse than today's replay; they are
not used for the savings.

What is measured in the simulator and what is an assumption is kept apart: every assumption is
in ASSUMPTIONS with a low and high value, and the savings are reported as a range.

Run:  python -m raftar.impact.evaluate
"""

from __future__ import annotations

import copy
import json
import time

import numpy as np
import simpy

from raftar.config import settings
from raftar.twin.policies import run_greedy_dispatch_day, run_hungarian_batch_day
from raftar.twin.simulator import (
    TwinRiderState,
    build_twin_fleet,
    finalize_day_metrics,
    load_10day_twin_scenarios,
    run_simpy_bundle_execution,
    simulate_historical_baseline_day,
)

# Headline setting: the loosest rule tested that does not lower on-time (see the trade-off table).
PAIR_KM = 1.0          # two customers this close by road can share a rider
PAIR_DELAY_MIN = 2.0   # the first customer's rider may leave at most this much later
PAIR_GRID = [(0.8, 1.0), (1.0, 1.0), (1.0, 2.0), (1.0, 4.0), (1.5, 2.0), (1.5, 4.0)]

OUT_JSON = settings.processed_dir / "day5_impact_summary.json"
STATIC_JSON = settings.project_root / "src" / "raftar" / "realtime" / "static" / "impact_summary.json"

# name: (base, low, high, where it comes from)
ASSUMPTIONS = {
    "orders_per_day": (25_000, 25_000, 25_000, "Brief: 25,000 orders/day across Lahore"),
    "days_per_month": (30, 30, 30, "Calendar"),
    "fleet_riders": (800, 800, 800, "Brief: 800 riders"),
    "cost_per_km_pkr": (28.0, 24.0, 32.0, "Day 4 twin cost model: fuel + maintenance per km on a 125cc bike"),
    "cost_per_active_min_pkr": (4.5, 4.0, 5.0, "Day 4 twin cost model: rider pay per active minute"),
    "failed_cod_handling_pkr": (120.0, 100.0, 150.0, "Day 4 twin cost model: handling a returned COD parcel"),
    "km_per_litre": (40.0, 35.0, 45.0, "Typical 125cc motorbike in city traffic"),
    "cod_flag_share": (0.10, 0.10, 0.10, "Flag the riskiest 10% of COD orders (Day 2 operating point)"),
    "cod_recall_at_flag": (0.23, 0.23, 0.23, "Day 2 test set: the riskiest 10% hold 23% of refusals"),
    "flagged_refusals_stopped": (0.50, 0.30, 0.70, "Share of flagged would-be refusals stopped by OTP/prepay before dispatch (no data yet; the A/B test measures it)"),
}


def A(name: str, which: int = 0) -> float:
    return float(ASSUMPTIONS[name][which])


def apply_cod_gate(datasets: list, stopped_share: float, seed: int = 505) -> tuple[list, dict]:
    """Remove the would-be refusals the gate stops before dispatch. Uses the Day 2 model's measured
    recall, not the twin's stand-in risk score, to decide how many refusals get flagged."""
    rng = np.random.default_rng(seed)
    out, flagged_ref, stopped = [], 0, 0
    for ds in datasets:
        d2 = copy.copy(ds)
        keep = []
        for o in ds.orders:
            if (o.payment_method == "COD" and o.will_fail_doorstep and not o.will_cancel_midroute
                    and rng.random() < A("cod_recall_at_flag")):
                    flagged_ref += 1
                    if rng.random() < stopped_share:
                        stopped += 1
                        continue  # never dispatched: no wasted trip, no return leg
            keep.append(o)
        d2.orders = keep
        out.append(d2)
    return out, {"flagged_would_be_refusals": flagged_ref, "stopped_before_dispatch": stopped}


def with_fleet(datasets: list, scale: float) -> list:
    out = []
    for ds in datasets:
        d2 = copy.copy(ds)
        d2.riders_per_hub = {h: max(3, round(n * scale)) for h, n in ds.riders_per_hub.items()}
        out.append(d2)
    return out


def simulate_platform_replay_day(day_ds, pair_km: float = PAIR_KM, pair_delay: float = PAIR_DELAY_MIN):
    """Today's replay (`simulate_historical_baseline_day`) plus same-direction pairing at the hub."""
    env = simpy.Environment()
    riders = build_twin_fleet(day_ds)
    riders_by_hub: dict[int, list[TwinRiderState]] = {}
    for r in riders:
        riders_by_hub.setdefault(r.home_hub_idx, []).append(r)
    stats = {"delivered": 0, "canceled": 0, "failed_cod": 0, "on_time": 0, "linehaul_km": 0.0, "deadhead_km": 0.0,
             "return_km": 0.0, "rider_prep_wait_mins": 0.0, "durations": []}
    open_trips: dict[int, list[dict]] = {}  # hub -> trips not yet left the hub
    paired = 0
    for o in day_ds.orders:
        # 1. Try to add the order to a booked trip that hasn't left this hub yet.
        best = None
        for t in open_trips.get(o.hub_idx, []):
            if len(t["bundle"]) >= 2 or t["leave_at"] < o.created_min:
                continue
            first = t["bundle"][0]
            gap_km = float(day_ds.dist_km_mat[first.dest_cell_idx, o.dest_cell_idx])
            new_leave = max(t["leave_at"], o.created_min + o.prep_wait_mins)
            if (gap_km <= pair_km and new_leave - t["leave_at"] <= pair_delay
                    and (best is None or gap_km < best[1])):
                    best = (t, gap_km, new_leave)
        if best is not None:
            t, gap_km, new_leave = best
            first = t["bundle"][0]
            # Deliver the nearer customer first.
            if float(day_ds.dist_km_mat[o.hub_idx, o.dest_cell_idx]) < float(day_ds.dist_km_mat[o.hub_idx, first.dest_cell_idx]):
                t["bundle"].insert(0, o)
            else:
                t["bundle"].append(o)
            extra = (new_leave - t["leave_at"]) + float(day_ds.dur_min_mat[first.dest_cell_idx, o.dest_cell_idx]) * o.traffic_mult + o.doorstep_mins
            t["leave_at"] = new_leave
            t["rider"].available_at_min += extra
            paired += 1
            continue
        # 2. Otherwise book a rider exactly as today's dispatcher does.
        pool = riders_by_hub[o.hub_idx]
        best_r = min(pool, key=lambda r: max(r.available_at_min, o.created_min) + 0.35 * float(day_ds.dur_min_mat[r.loc_node_idx, o.hub_idx]))
        dh_est = float(day_ds.dur_min_mat[best_r.loc_node_idx, o.hub_idx]) * o.traffic_mult
        hold_m = max(0.0, o.prep_wait_mins - dh_est)
        start_m = max(best_r.available_at_min, o.created_min + hold_m)
        trip_est = dh_est + max(0.0, (o.created_min + o.prep_wait_mins) - (start_m + dh_est)) + o.base_drive_mins * o.traffic_mult + o.doorstep_mins
        ret_est = float(day_ds.dur_min_mat[o.dest_cell_idx, o.hub_idx]) * (1.0 if o.will_fail_doorstep else 0.42)
        best_r.available_at_min = start_m + trip_est + ret_est
        bundle = [o]
        open_trips.setdefault(o.hub_idx, []).append(
            {"bundle": bundle, "rider": best_r, "leave_at": max(start_m + dh_est, o.created_min + o.prep_wait_mins)})
        open_trips[o.hub_idx] = [t for t in open_trips[o.hub_idx] if t["leave_at"] >= o.created_min - 30]
        env.process(run_simpy_bundle_execution(env=env, day_ds=day_ds, rider=best_r, bundle=bundle,
                                               dispatch_min=start_m, stats=stats, reposition_back_to_hub=True))
    env.run()
    m = finalize_day_metrics("Platform_Replay", day_ds, riders, stats)
    m.paired_orders = paired
    return m


def run(policy, datasets: list) -> dict:
    ms = [policy(ds) for ds in datasets]
    deliv = sum(m.delivered_count for m in ms)
    km = sum(m.km_per_order * m.delivered_count for m in ms)
    cost = sum(m.cost_per_order_pkr * m.delivered_count for m in ms)
    durs = np.concatenate([np.asarray(m.delivery_durations) for m in ms])
    return {
        "orders": sum(m.orders_total for m in ms),
        "delivered": deliv,
        "failed_cod": sum(m.failed_cod_count for m in ms),
        "on_time_pct": round(sum(m.on_time_pct * m.delivered_count for m in ms) / deliv, 2),
        "mean_delivery_mins": round(float(durs.mean()), 2),
        "p90_delivery_mins": round(float(np.percentile(durs, 90)), 2),
        "km_per_order": round(km / deliv, 3),
        "deadhead_km_per_order": round(sum(m.deadhead_km_per_order * m.delivered_count for m in ms) / deliv, 3),
        "cost_per_order_pkr": round(cost / deliv, 2),
        # Rider active minutes per delivered order, recovered from the twin's cost model
        # (cost = 28 PKR/km + 4.5 PKR per active minute + 120 PKR per failed COD).
        "active_mins_per_order": round((cost - km * 28.0 - sum(m.failed_cod_count for m in ms) * 120.0) / 4.5 / deliv, 2),
        "riders": sum(sum(ds.riders_per_hub.values()) for ds in datasets) / len(datasets),
        "paired_orders": sum(getattr(m, "paired_orders", 0) for m in ms),
    }


def riders_needed(policy, datasets: list, target_on_time: float, lo: float = 0.5, hi: float = 1.0, iters: int = 6) -> float:
    """Smallest fleet share that still matches `target_on_time` (bisection)."""
    if run(policy, with_fleet(datasets, lo))["on_time_pct"] >= target_on_time:
        return lo
    for _ in range(iters):
        mid = (lo + hi) / 2
        if run(policy, with_fleet(datasets, mid))["on_time_pct"] >= target_on_time:
            hi = mid
        else:
            lo = mid
    return hi


def eta_accuracy() -> dict:
    """Day 2 held-out test set: legacy straight-line promise vs the platform's model."""
    import pandas as pd

    cmp = pd.read_csv(settings.processed_dir / "day2_eta_model_comparison.csv")
    q = json.loads((settings.processed_dir / "day2_quantile_eta_metrics.json").read_text(encoding="utf-8"))
    return {"comparison": cmp.to_dict(orient="records"), "quantile": {k: v for k, v in q.items() if not isinstance(v, (list, dict))}}


def write_dashboard_summary(s: dict) -> None:
    """Compact table for the live KPI page (`/static/impact_summary.json`)."""
    c, p, m = s["current"], s["platform"], s["monthly_savings_pkr"]

    def pct(a: float, b: float) -> str:
        return f"{(b - a) / a * 100:+.1f}%"

    rows = [
        {"label": "Cost per delivered order (PKR)", "before": f"{c['cost_per_order_pkr']:.1f}", "after": f"{p['cost_per_order_pkr']:.1f}", "change": pct(c["cost_per_order_pkr"], p["cost_per_order_pkr"])},
        {"label": "Rider km per order", "before": f"{c['km_per_order']:.2f}", "after": f"{p['km_per_order']:.2f}", "change": pct(c["km_per_order"], p["km_per_order"])},
        {"label": "Delivered on time", "before": f"{c['on_time_pct']:.1f}%", "after": f"{p['on_time_pct']:.1f}%", "change": f"{p['on_time_pct'] - c['on_time_pct']:+.1f} pts"},
        {"label": "Mean delivery time (min)", "before": f"{c['mean_delivery_mins']:.1f}", "after": f"{p['mean_delivery_mins']:.1f}", "change": f"{p['mean_delivery_mins'] - c['mean_delivery_mins']:+.1f} min"},
        {"label": "Failed COD deliveries", "before": f"{c['failed_cod']}", "after": f"{p['failed_cod']}", "change": pct(c["failed_cod"], p["failed_cod"])},
        {"label": "Riders needed for today's on-time rate", "before": f"{s['fleet']['riders_needed_current']}", "after": f"about {s['fleet']['riders_needed_platform']}", "change": f"{-s['fleet']['riders_freed']:+d}"},
    ]
    eta = {r["model"]: r for r in s["eta_accuracy"]["comparison"]}
    if "Legacy_StraightLine" in eta and "LightGBM" in eta:
        rows.append({"label": "ETA error, average (min)", "before": f"{eta['Legacy_StraightLine']['mae_mins']:.1f}", "after": f"{eta['LightGBM']['mae_mins']:.1f}", "change": "Day 2 test set"})
    out = {
        "note": "Same 10 simulated days, same fleet",
        "rows": rows,
        "savings": (f"At 25,000 orders a day: about PKR {m['base']['total_pkr'] / 1e6:.1f} million a month "
                    f"(range {m['low']['total_pkr'] / 1e6:.1f}–{m['high']['total_pkr'] / 1e6:.1f} million), "
                    f"{m['base']['km_saved']:,} fewer km and {m['base']['litres_saved']:,} litres of petrol. "
                    "Freed riders are not counted in the money."),
    }
    STATIC_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> dict:
    t0 = time.time()
    datasets = load_10day_twin_scenarios()
    print(f"loaded {len(datasets)} days in {time.time() - t0:.0f}s", flush=True)

    current = run(simulate_historical_baseline_day, datasets)
    reference = {"greedy_free_riders_only": run(run_greedy_dispatch_day, datasets),
                 "hungarian_free_riders_only": run(run_hungarian_batch_day, datasets)}
    platform_dispatch_only = run(simulate_platform_replay_day, datasets)
    gated = {}
    for label, idx in (("base", 0), ("low", 1), ("high", 2)):
        ds_g, info = apply_cod_gate(datasets, A("flagged_refusals_stopped", idx))
        gated[label] = {**run(simulate_platform_replay_day, ds_g), **info}
    platform = gated["base"]
    print("current", current, "\nplatform", platform, flush=True)

    from functools import partial
    tradeoff = []
    for km, delay in PAIR_GRID:
        r = run(partial(simulate_platform_replay_day, pair_km=km, pair_delay=delay), datasets)
        tradeoff.append({"pair_km": km, "pair_delay_min": delay, "paired_orders": r["paired_orders"],
                         "on_time_pct": r["on_time_pct"], "km_per_order": r["km_per_order"],
                         "cost_per_order_pkr": r["cost_per_order_pkr"]})

    scale_cur = 1.0
    scale_plat = riders_needed(simulate_platform_replay_day, datasets, current["on_time_pct"])
    print(f"platform matches current on-time with {scale_plat:.3f} of the fleet", flush=True)

    # ------------------------------------------------------------------ money (per order -> month, citywide)
    opd, dpm = A("orders_per_day"), A("days_per_month")

    def monthly(which: int) -> dict:
        """Monthly citywide saving: per-order differences priced with this scenario's unit costs."""
        p = gated[("base", "low", "high")[which]]
        n = opd * dpm
        d_km = current["km_per_order"] - p["km_per_order"]
        d_min = current["active_mins_per_order"] - p["active_mins_per_order"]
        d_fail = current["failed_cod"] / current["orders"] - p["failed_cod"] / current["orders"]
        out = {
            "km_saved": round(d_km * n),
            "litres_saved": round(d_km * n / A("km_per_litre", which)),
            "rider_hours_saved": round(d_min * n / 60),
            "failed_cod_avoided": round(d_fail * n),
            "fuel_and_maintenance_pkr": round(d_km * n * A("cost_per_km_pkr", which)),
            "rider_time_pkr": round(d_min * n * A("cost_per_active_min_pkr", which)),
            "failed_cod_handling_pkr": round(d_fail * n * A("failed_cod_handling_pkr", which)),
        }
        out["total_pkr"] = out["fuel_and_maintenance_pkr"] + out["rider_time_pkr"] + out["failed_cod_handling_pkr"]
        return out

    money = {k: monthly(i) for i, k in enumerate(("base", "low", "high"))}

    riders_saved = round((1 - scale_plat) * A("fleet_riders"))
    summary = {
        "method": __doc__.strip().split("\n\n")[0],
        "days": [ds.sim_date for ds in datasets],
        "regimes": sorted({ds.regime_label for ds in datasets}),
        "current": current,
        "platform_pairing_only": platform_dispatch_only,
        "reference_day4_policies": reference,
        "pairing_setting": {"pair_km": PAIR_KM, "pair_delay_min": PAIR_DELAY_MIN},
        "pairing_tradeoff_without_cod_check": tradeoff,
        "platform": platform,
        "platform_cod_gate_range": {k: {kk: gated[k][kk] for kk in ("failed_cod", "stopped_before_dispatch", "on_time_pct", "km_per_order")} for k in gated},
        "fleet": {
            "current_fleet_share": scale_cur,
            "platform_fleet_share_for_same_on_time": round(scale_plat, 3),
            "riders_needed_current": int(A("fleet_riders")),
            "riders_needed_platform": int(A("fleet_riders")) - riders_saved,
            "riders_freed": riders_saved,
        },
        "eta_accuracy": eta_accuracy(),
        "monthly_savings_pkr": money,
        "assumptions": {k: {"base": v[0], "low": v[1], "high": v[2], "source": v[3]} for k, v in ASSUMPTIONS.items()},
        "runtime_s": round(time.time() - t0),
    }
    OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_dashboard_summary(summary)
    print(json.dumps({"fleet": summary["fleet"], "monthly_savings_pkr": money}, indent=2))
    return summary


if __name__ == "__main__":
    main()
