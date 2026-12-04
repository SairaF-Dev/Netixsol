"""Current operations vs the platform, on the same 10 simulated days (Day 4 digital twin).

Current operations
  * dispatch: nearest free rider as soon as an order arrives (Day 4 "greedy");
  * ETA promise: the legacy straight-line formula;
  * COD: every order goes out, no risk check.
Platform
  * dispatch: Hungarian batch assignment every 2 minutes (Day 4 policy 2, the one the live dispatcher runs);
  * ETA promise: the Day 2 P50/P90 model (accuracy from the Day 2 held-out test set);
  * COD: the Day 2 risk model flags the riskiest 10% of COD orders for OTP or prepayment before dispatch.

What is measured in the simulator and what is an assumption is kept apart: every assumption is
in ASSUMPTIONS with a low and high value, and the savings are reported as a range.

Run:  python -m raftar.impact.evaluate
"""

from __future__ import annotations

import copy
import json
import time

import numpy as np

from raftar.config import settings
from raftar.twin.policies import run_greedy_dispatch_day, run_hungarian_batch_day
from raftar.twin.simulator import load_10day_twin_scenarios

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
            if o.payment_method == "COD" and o.will_fail_doorstep and not o.will_cancel_midroute:
                if rng.random() < A("cod_recall_at_flag"):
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
        d2.riders_per_hub = {h: max(3, int(round(n * scale))) for h, n in ds.riders_per_hub.items()}
        out.append(d2)
    return out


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


def main() -> dict:
    t0 = time.time()
    datasets = load_10day_twin_scenarios()
    print(f"loaded {len(datasets)} days in {time.time() - t0:.0f}s", flush=True)

    current = run(run_greedy_dispatch_day, datasets)
    platform_dispatch_only = run(run_hungarian_batch_day, datasets)
    gated = {}
    for label, idx in (("base", 0), ("low", 1), ("high", 2)):
        ds_g, info = apply_cod_gate(datasets, A("flagged_refusals_stopped", idx))
        gated[label] = {**run(run_hungarian_batch_day, ds_g), **info}
    platform = gated["base"]
    print("current", current, "\nplatform", platform, flush=True)

    scale_cur = 1.0
    scale_plat = riders_needed(run_hungarian_batch_day, datasets, current["on_time_pct"])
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
        "platform_dispatch_only": platform_dispatch_only,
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
    print(json.dumps({"fleet": summary["fleet"], "monthly_savings_pkr": money}, indent=2))
    return summary


if __name__ == "__main__":
    main()
