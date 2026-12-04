"""Dispatch worker: assigns pending orders every few seconds and repositions idle riders.

Run:  python -m raftar.realtime.dispatcher

Each cycle (default every 2 s):
  1. take the waiting orders, grouped by hub; first try to add each one to a trip that has not left
     the hub yet (pairing: drops at most 1 km apart, the first customer waits at most 2 extra
     minutes and keeps their place, delivered first);
  2. find free riders near each hub (Redis GEOSEARCH, 5 km, widening to 10 km for orders that have waited);
  3. score every (order, rider) pair with the Day 2 P50 ETA model, plus any extra time the rider needs
     to reach the hub beyond the kitchen wait;
  4. solve the assignment per hub with the Hungarian method (the Day 4 "batch" policy);
  5. push the job to the rider and the ETA to the customer.

Every 20 simulated minutes the Day 4 PPO policy looks at idle riders, waiting orders and the
expected demand at its six hubs and may move riders along one corridor. A move is skipped if the
source hub has no riders to spare.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time

import numpy as np
from prometheus_client import Counter, Histogram, start_http_server
from redis.exceptions import WatchError
from scipy.optimize import linear_sum_assignment

from raftar.config import settings
from raftar.ml.eta_range import format_customer_eta_range
from raftar.realtime import store
from raftar.realtime.predictor import LivePredictor, haversine_km

log = logging.getLogger("dispatcher")

CYCLE_S = float(os.getenv("DISPATCH_CYCLE_S", "2.0"))
SEARCH_KM = 5.0
WIDE_SEARCH_KM = 10.0
WIDEN_AFTER_S = 20.0
RIDER_SPEED = 0.40  # km per minute, same as the API and the simulator
REPOSITION_EVERY_SIM_MIN = 20.0
# Pairing rule, the headline setting of the impact evaluation (raftar.impact.evaluate).
PAIR_KM = float(os.getenv("PAIR_KM", "1.0"))
PAIR_DELAY_MIN = float(os.getenv("PAIR_DELAY_MIN", "2.0"))

DISPATCH_LAT = Histogram("raftar_dispatch_latency_seconds", "Order created to rider assigned (real seconds)",
                         buckets=(0.5, 1, 2, 3, 5, 10, 20, 30, 60, 120))
CYCLE_TIME = Histogram("raftar_dispatch_cycle_seconds", "Time for one dispatch cycle",
                       buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2))
ASSIGNED = Counter("raftar_assigned_total", "Orders assigned")
PAIRED = Counter("raftar_paired_total", "Orders added to a trip that had not left the hub")
REPOSITIONS = Counter("raftar_reposition_moves_total", "Riders moved by the RL policy")


class PpoActor:
    """The Day 4 PPO actor (exported weights), run with numpy."""

    def __init__(self) -> None:
        d = json.loads((settings.project_root / "models" / "day4" / "ppo_reposition_actor.json").read_text(encoding="utf-8"))
        self.hub_ids: list[str] = d["hub_ids"]
        self.labels: list[str] = d["corridor_labels"]
        self.layers = [(np.array(L["W"], dtype=np.float32), np.array(L["b"], dtype=np.float32), L["activation"]) for L in d["layers"]]
        # corridor i -> (from_hub, to_hub); 0 is HOLD
        self.corridors: list[tuple[str, str] | None] = [None]
        for lab in self.labels[1:]:
            parts = lab.split("Riders ", 1)[1].split(" -> ")
            self.corridors.append((parts[0].strip(), parts[1].strip()))

    def act(self, obs: np.ndarray) -> int:
        x = obs.astype(np.float32)
        for W, b, act in self.layers:
            x = W @ x + b
            if act == "tanh":
                x = np.tanh(x)
        return int(np.argmax(x))


# Training fleet at the six RL hubs (raftar.rl.repositioning_env.init_fleet), used to scale live counts.
TRAIN_FLEET = np.array([15, 22, 16, 19, 16, 14], dtype=np.float32)


class Dispatcher:
    def __init__(self) -> None:
        self.r = store.connect()
        self.clock = store.SimClock()
        self.pred = LivePredictor()
        self.hubs = self.pred.lk["hubs"]
        self.actor = PpoActor()
        self.last_reposition_sim = None

    # ------------------------------------------------------------------ dispatch
    async def cycle(self) -> int:
        await self.clock.refresh(self.r)
        pending = await self.r.zrange("orders:pending", 0, 499, withscores=True)
        if not pending:
            return 0
        p = self.r.pipeline()
        for oid, _ in pending:
            p.hgetall(f"order:{oid}")
        orders = [o for o in await p.execute() if o and o.get("status") == "PENDING"]
        by_hub: dict[str, list[dict]] = {}
        for o in orders:
            by_hub.setdefault(o["hub_id"], []).append(o)

        now_real = time.time()
        now_sim = self.clock.now()
        direct = await self._direct_pass(by_hub, now_real, now_sim)
        paired = await self._pair_pass(by_hub, now_real, now_sim)
        if paired:
            by_hub = {h: [o for o in hos if o["order_id"] not in paired] for h, hos in by_hub.items()}
            by_hub = {h: hos for h, hos in by_hub.items() if hos}
        jobs, pairs, hub_riders = [], [], {}
        for hid, hos in by_hub.items():
            hub = self.hubs[hid]
            oldest = min(now_real - float(o["created_ts"]) for o in hos)
            radius = WIDE_SEARCH_KM if oldest > WIDEN_AFTER_S else SEARCH_KM
            found = await self.r.geosearch("riders:idle", longitude=hub["lon"], latitude=hub["lat"], radius=radius,
                                           unit="km", sort="ASC", count=max(3 * len(hos), 8), withdist=True)
            if not found:
                continue
            rp = self.r.pipeline()
            for rid, _ in found:
                rp.hmget(f"rider:{rid}", "status", "vehicle_type", "experience_tier")
            meta = await rp.execute()
            riders = [(rid, dist, m) for (rid, dist), m in zip(found, meta) if m[0] == "IDLE"]
            if not riders:
                continue
            hub_riders[hid] = riders
            load = int(await self.r.zcount(f"hub:{hid}:recent", now_real - self.clock.real_seconds_for(60), "+inf"))
            for oi, o in enumerate(hos):
                for ri, (rid, dist, m) in enumerate(riders):
                    jobs.append({"hub_id": hid, "rider_id": rid, "drop_lat": float(o["drop_lat"]), "drop_lon": float(o["drop_lon"]),
                                 "address_confidence": float(o["address_confidence"]), "road_km": float(o["road_km"]),
                                 "road_mins": float(o["road_mins"]), "hub_orders_hour": load, "stops_before": 0,
                                 "vehicle_type": m[1], "experience_tier": m[2]})
                    pairs.append((hid, oi, ri, float(dist)))
        if not jobs:
            return len(paired) + direct

        etas = self.pred.predict_eta(jobs, now_sim)
        assigned = len(paired) + direct
        for hid, hos in by_hub.items():
            riders = hub_riders.get(hid)
            if not riders:
                continue
            prep = self.hubs[hid]["pred_prep_mins"]
            cost = np.full((len(hos), len(riders)), 1e6, dtype=np.float64)
            pick = {}
            for k, (h2, oi, ri, dist) in enumerate(pairs):
                if h2 != hid:
                    continue
                to_hub_mins = dist * 1.35 / RIDER_SPEED
                cost[oi, ri] = etas[k].p50 + max(0.0, to_hub_mins - prep)
                pick[(oi, ri)] = (k, dist)
            rows, cols = linear_sum_assignment(cost)
            for oi, ri in zip(rows, cols):
                if cost[oi, ri] >= 1e6:
                    continue
                k, dist = pick[(oi, ri)]
                await self._assign(hos[oi], riders[ri][0], etas[k], dist, now_real)
                assigned += 1
        return assigned

    async def _assign(self, o: dict, rid: str, eta, dist_km: float, now_real: float) -> None:
        oid, hid = o["order_id"], o["hub_id"]
        hub = self.hubs[hid]
        extra = max(0.0, dist_km * 1.35 / RIDER_SPEED - hub["pred_prep_mins"])
        p50, p90 = eta.p50 + extra, eta.p90 + extra
        banner = format_customer_eta_range(p50, p90)
        p = self.r.pipeline()
        p.hset(f"order:{oid}", mapping={"status": "ASSIGNED", "rider_id": rid, "assigned_ts": f"{now_real:.3f}",
                                        "eta_p50": round(p50, 1), "eta_p90": round(p90, 1), "eta_banner": banner,
                                        "pickup_km": round(dist_km * 1.35, 3)})
        p.hset(f"rider:{rid}", mapping={"status": "TO_HUB", "order_id": oid})
        p.zrem("riders:idle", rid)
        p.srem("riders:idle_set", rid)
        p.zrem("orders:pending", oid)
        p.sadd("orders:active", oid)
        p.sadd(f"hub:{hid}:open_trips", rid)  # can take one more order until it leaves the hub
        p.incr("kpi:assigned")
        await p.execute()
        lat_ms = (time.time() - float(o["created_ts"])) * 1000
        await store.record_latency(self.r, "kpi:dispatch_ms", lat_ms)
        DISPATCH_LAT.observe(lat_ms / 1000)
        ASSIGNED.inc()
        await store.push(self.r, f"rider:{rid}", {"type": "job", "order_id": oid, "hub": [hub["lat"], hub["lon"]],
                                                  "drop": [float(o["drop_lat"]), float(o["drop_lon"])]})
        await store.push(self.r, f"track:{oid}", {"type": "assigned", "order_id": oid, "rider_id": rid,
                                                  "p50": round(p50, 1), "p90": round(p90, 1), "banner": banner})
        await store.emit(self.r, "assigned", order_id=oid, rider_id=rid, hub_id=hid, eta=banner,
                         dispatch_ms=round(lat_ms))

    async def _direct_pass(self, by_hub: dict[str, list[dict]], now_real: float, now_sim) -> int:
        """Orders a phone rider asked for go to that rider when they are free. They are kept out of the normal
        matching, unless the phone has gone for a minute: then any rider may take the order."""
        assigned = 0
        for hid in list(by_hub):
            keep = []
            for o in by_hub[hid]:
                rid = o.get("for_rider") or ""
                if not rid:
                    keep.append(o)
                    continue
                st, lat, lon, vt, tier = await self.r.hmget(f"rider:{rid}", "status", "lat", "lon",
                                                            "vehicle_type", "experience_tier")
                if st == "IDLE" and lat:
                    hub = self.hubs[hid]
                    dist = haversine_km(float(lat), float(lon), hub["lat"], hub["lon"])
                    load = int(await self.r.zcount(f"hub:{hid}:recent", now_real - self.clock.real_seconds_for(60), "+inf"))
                    job = {"hub_id": hid, "rider_id": rid, "drop_lat": float(o["drop_lat"]), "drop_lon": float(o["drop_lon"]),
                           "address_confidence": float(o["address_confidence"]), "road_km": float(o["road_km"]),
                           "road_mins": float(o["road_mins"]), "hub_orders_hour": load, "stops_before": 0,
                           "vehicle_type": vt or "125cc_motorbike", "experience_tier": tier or "standard"}
                    await self._assign(o, rid, self.pred.predict_eta([job], now_sim)[0], dist, now_real)
                    assigned += 1
                elif st in (None, "OFFLINE") and now_real - float(o["created_ts"]) > 60:
                    keep.append(o)
            if keep:
                by_hub[hid] = keep
            else:
                del by_hub[hid]
        return assigned

    # ------------------------------------------------------------------ pairing
    async def _pair_pass(self, by_hub: dict[str, list[dict]], now_real: float, now_sim) -> set[str]:
        """Add waiting orders to trips that have not left their hub. Returns the order ids paired."""
        done: set[str] = set()
        for hid, hos in by_hub.items():
            trips = sorted(await self.r.smembers(f"hub:{hid}:open_trips"))
            if not trips:
                continue
            p = self.r.pipeline()
            for rid in trips:
                p.hmget(f"rider:{rid}", "status", "order_id", "order_id2", "vehicle_type", "experience_tier")
            cands = []
            for rid, (st, o1, o2, vt, tier) in zip(trips, await p.execute()):
                if st in ("TO_HUB", "AT_HUB") and o1 and not o2:
                    cands.append((rid, o1, vt, tier))
                else:
                    await self.r.srem(f"hub:{hid}:open_trips", rid)
            if not cands:
                continue
            p = self.r.pipeline()
            for _, o1, _, _ in cands:
                p.hmget(f"order:{o1}", "drop_lat", "drop_lon", "ready_ts", "leave_ts", "road_km")
            firsts = await p.execute()
            circ = float(self.hubs[hid].get("circuity", 1.3))
            used: set[str] = set()
            for o in hos:
                best = None
                for (rid, o1, vt, tier), (dlat, dlon, ready, leave, rkm) in zip(cands, firsts):
                    if rid in used or dlat is None:
                        continue
                    hop = haversine_km(float(dlat), float(dlon), float(o["drop_lat"]), float(o["drop_lon"])) * circ
                    if hop > PAIR_KM:
                        continue
                    leave1 = max(now_real, float(leave or ready or 0))
                    new_leave = max(leave1, float(o["ready_ts"]))
                    if (new_leave - leave1) * self.clock.speed / 60.0 > PAIR_DELAY_MIN:
                        continue
                    if best is None or hop < best[0]:
                        best = (hop, rid, o1, new_leave, float(rkm or 0), vt, tier)
                if best and await self._attach(o, best, now_real, now_sim):
                    done.add(o["order_id"])
                    used.add(best[1])
        return done

    async def _attach(self, o: dict, best: tuple, now_real: float, now_sim) -> bool:
        """Give order `o` to a rider as the second stop of their trip. False if the rider left meanwhile."""
        hop, rid, o1, new_leave, road_km1, vt, tier = best
        oid, hid = o["order_id"], o["hub_id"]
        load = int(await self.r.zcount(f"hub:{hid}:recent", now_real - self.clock.real_seconds_for(60), "+inf"))
        job = {"hub_id": hid, "rider_id": rid, "drop_lat": float(o["drop_lat"]), "drop_lon": float(o["drop_lon"]),
               "address_confidence": float(o["address_confidence"]), "road_km": float(o["road_km"]),
               "road_mins": float(o["road_mins"]), "hub_orders_hour": load, "stops_before": 1,
               "vehicle_type": vt, "experience_tier": tier}
        eta = self.pred.predict_eta([job], now_sim)[0]
        # The model prices hub -> this drop as a second stop; the real trip goes via the first drop.
        detour = max(0.0, road_km1 + hop - float(o["road_km"])) / RIDER_SPEED
        p50, p90 = eta.p50 + detour, eta.p90 + detour
        banner = format_customer_eta_range(p50, p90)
        rkey = f"rider:{rid}"
        async with self.r.pipeline(transaction=True) as pipe:
            try:
                await pipe.watch(rkey)
                st, cur1, cur2 = await pipe.hmget(rkey, "status", "order_id", "order_id2")
                if st not in ("TO_HUB", "AT_HUB") or cur1 != o1 or cur2:
                    await pipe.unwatch()
                    return False
                pipe.multi()
                pipe.hset(f"order:{oid}", mapping={
                    "status": "ASSIGNED", "rider_id": rid, "assigned_ts": f"{now_real:.3f}", "eta_p50": round(p50, 1),
                    "eta_p90": round(p90, 1), "eta_banner": banner, "pickup_km": 0, "kpi_leg_km": round(hop, 3),
                    "paired_with": o1, "leave_ts": f"{new_leave:.3f}"})
                pipe.hset(f"order:{o1}", mapping={"leave_ts": f"{new_leave:.3f}", "paired_with": oid})
                pipe.hset(rkey, "order_id2", oid)
                pipe.srem(f"hub:{hid}:open_trips", rid)
                pipe.zrem("orders:pending", oid)
                pipe.sadd("orders:active", oid)
                pipe.incr("kpi:assigned")
                pipe.incr("kpi:paired")
                await pipe.execute()
            except WatchError:
                return False
        lat_ms = (time.time() - float(o["created_ts"])) * 1000
        await store.record_latency(self.r, "kpi:dispatch_ms", lat_ms)
        DISPATCH_LAT.observe(lat_ms / 1000)
        ASSIGNED.inc()
        PAIRED.inc()
        await store.push(self.r, f"rider:{rid}", {"type": "job2", "order_id": oid,
                                                  "drop": [float(o["drop_lat"]), float(o["drop_lon"])]})
        await store.push(self.r, f"track:{oid}", {"type": "assigned", "order_id": oid, "rider_id": rid,
                                                  "p50": round(p50, 1), "p90": round(p90, 1), "banner": banner})
        await store.emit(self.r, "paired", order_id=oid, first_order_id=o1, rider_id=rid, hub_id=hid,
                         hop_km=round(hop, 2), eta=banner, dispatch_ms=round(lat_ms))
        return True

    # ------------------------------------------------------------------ RL repositioning
    async def maybe_reposition(self) -> None:
        now_sim = self.clock.now()
        if self.last_reposition_sim is not None:
            since = (now_sim - self.last_reposition_sim).total_seconds() / 60
            if 0 <= since < REPOSITION_EVERY_SIM_MIN:  # negative means the sim clock was restarted
                return
        self.last_reposition_sim = now_sim
        hubs = self.actor.hub_ids
        idle = np.zeros(6, dtype=np.float32)
        backlog = np.zeros(6, dtype=np.float32)
        idle_ids: dict[str, list[tuple[str, float]]] = {}
        for i, hid in enumerate(hubs):
            h = self.hubs[hid]
            found = await self.r.geosearch("riders:idle", longitude=h["lon"], latitude=h["lat"], radius=2.5, unit="km",
                                           sort="ASC", withdist=True)
            idle_ids[hid] = [(rid, float(d)) for rid, d in found
                            if not rid.startswith("PHONE_")]  # a real person is never sent across town
            idle[i] = len(found)
        pend = await self.r.zrange("orders:pending", 0, -1)
        if pend:
            p = self.r.pipeline()
            for oid in pend:
                p.hget(f"order:{oid}", "hub_id")
            for hid in await p.execute():
                if hid in hubs:
                    backlog[hubs.index(hid)] += 1
        # Expected orders in the next 40 min per hub, from the historical hourly profile.
        hour = now_sim.hour
        share = self.pred.lk["hourly_share"]
        per_day = float(os.getenv("ORDERS_PER_DAY", "25000"))
        fcst = np.array([per_day * self.hubs[h]["demand_weight"] * (share.get(str(hour), 0.04) * 40 / 60) for h in hubs],
                        dtype=np.float32)
        live_fleet = np.maximum(idle + backlog, 1.0)
        scale = float(TRAIN_FLEET.sum() / max(1.0, live_fleet.sum())) if live_fleet.sum() > TRAIN_FLEET.sum() else 1.0
        idle_s, backlog_s, fcst_s = idle * scale, backlog * scale, fcst * scale
        gap = idle_s - (backlog_s + fcst_s)
        hr = hour + now_sim.minute / 60
        obs = np.concatenate([idle_s / 30, backlog_s / 25, fcst_s / 25, gap / 20,
                              np.array([math.sin(2 * math.pi * hr / 24), math.cos(2 * math.pi * hr / 24), 0, 0, 0, 0],
                                       dtype=np.float32)])
        action = self.actor.act(np.clip(obs, -3, 6))
        if action == 0:
            await store.emit(self.r, "reposition", action="hold")
            return
        src, dst = self.actor.corridors[action]
        n_move = max(1, round(4 / max(scale, 1e-6))) if scale < 1 else 4
        si = hubs.index(src)
        spare = int(idle[si] - backlog[si] - fcst[si] * 0.25)
        if spare < n_move:
            await store.emit(self.r, "reposition", action="skipped", src=src, dst=dst, reason="source has no spare riders")
            return
        movers = [rid for rid, _ in idle_ids[src][-n_move:]]  # the riders farthest out from the source hub
        target = self.hubs[dst]
        p = self.r.pipeline()
        for rid in movers:
            p.hset(f"rider:{rid}", mapping={"status": "REPOSITIONING", "target_hub": dst})
            p.zrem("riders:idle", rid)
            p.srem("riders:idle_set", rid)
        p.incrby("kpi:reposition_moves", len(movers))
        await p.execute()
        for rid in movers:
            await store.push(self.r, f"rider:{rid}", {"type": "reposition", "to_hub": dst, "target": [target["lat"], target["lon"]]})
        REPOSITIONS.inc(len(movers))
        await store.emit(self.r, "reposition", action="move", src=src, dst=dst, riders=movers)

    async def run(self) -> None:
        log.info("dispatcher started, cycle %.1fs", CYCLE_S)
        while True:
            t0 = time.perf_counter()
            try:
                n = await self.cycle()
                await self.maybe_reposition()
                if n:
                    log.debug("assigned %d", n)
            except Exception:  # keep the worker alive; the next cycle retries
                log.exception("dispatch cycle failed")
            dt = time.perf_counter() - t0
            CYCLE_TIME.observe(dt)
            await asyncio.sleep(max(0.05, CYCLE_S - dt))


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    start_http_server(int(os.getenv("METRICS_PORT", "9101")))
    asyncio.run(Dispatcher().run())


if __name__ == "__main__":
    main()
