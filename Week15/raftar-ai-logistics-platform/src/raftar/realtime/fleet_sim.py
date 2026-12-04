"""Fleet simulator and load generator for the real-time API.

Opens one WebSocket per rider (default 800), pings GPS every 10 real seconds, and moves each
rider the way the server tells it to: to the hub for a job, along the OSRM route to the
customer after pickup, or to another hub when repositioned. A second loop places orders at
a day's rate (default 25,000/day) following the historical hourly profile, at real hubs and
real customer H3 cells.

Run:  python -m raftar.realtime.fleet_sim --riders 800 --orders-per-day 25000 --minutes 15
Writes a JSON report with ping round-trip latency and the server's dispatch and delivery KPIs.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import random
import time
from datetime import datetime

import h3
import httpx
import websockets

from raftar.config import settings
from raftar.realtime.predictor import haversine_km

SPEED_KM_MIN = 0.40


class SimRider:
    def __init__(self, rid: str, lat: float, lon: float, speed_scale: float) -> None:
        self.rid = rid
        self.lat, self.lon = lat, lon
        self.path: list[list[float]] = []
        self.speed = SPEED_KM_MIN * random.uniform(0.85, 1.15)
        self.speed_scale = speed_scale  # simulated seconds per real second
        self.mode = "idle"
        self.drop: list[float] = [lat, lon]
        self.last_move = time.time()

    def set_path(self, path: list[list[float]], mode: str) -> None:
        self.path = [list(p) for p in path]
        self.mode = mode

    def move(self) -> None:
        now = time.time()
        sim_min = (now - self.last_move) * self.speed_scale / 60.0
        self.last_move = now
        budget = self.speed * sim_min
        while self.path and budget > 0:
            tlat, tlon = self.path[0]
            d = haversine_km(self.lat, self.lon, tlat, tlon)
            if d <= budget:
                self.lat, self.lon = tlat, tlon
                budget -= d
                self.path.pop(0)
            else:
                f = budget / d
                self.lat += (tlat - self.lat) * f
                self.lon += (tlon - self.lon) * f
                budget = 0
        if not self.path and self.mode == "idle":
            # parked: a few metres of GPS jitter
            self.lat += random.uniform(-2e-5, 2e-5)
            self.lon += random.uniform(-2e-5, 2e-5)


class Stats:
    def __init__(self) -> None:
        self.sent = 0
        self.acked = 0
        self.rtt_ms: list[float] = []
        self.errors = 0
        self.orders_posted = 0
        self.order_post_ms: list[float] = []
        self.connected = 0


async def run_rider(uri: str, r: SimRider, st: Stats, ping_s: float, stop: asyncio.Event) -> None:
    pending: dict[int, float] = {}
    seq = 0
    await asyncio.sleep(random.uniform(0, ping_s))  # spread the pings evenly over the 10 s window
    try:
        async with websockets.connect(f"{uri}/ws/rider/{r.rid}", ping_interval=30, max_queue=64) as ws:
            st.connected += 1

            async def reader() -> None:
                async for raw in ws:
                    m = json.loads(raw)
                    t = m.get("type")
                    if t == "ack":
                        t0 = pending.pop(m.get("seq"), None)
                        if t0 is not None:
                            st.acked += 1
                            st.rtt_ms.append((time.perf_counter() - t0) * 1000)
                    elif t == "job":
                        r.drop = m["drop"]
                        r.set_path([m["hub"]], "to_hub")
                    elif t == "pickup":
                        # OSRM snaps the route end to the road; finish at each customer's exact pin
                        # (two stops on a paired trip).
                        r.set_path(list(m.get("path") or []) + list(m.get("stops") or [r.drop]), "to_customer")
                    elif t == "delivered":
                        if not m.get("next"):  # a paired trip keeps riding to the second customer
                            r.set_path([], "idle")
                    elif t == "reposition":
                        r.set_path([m["target"]], "repositioning")
                    elif t == "idle":
                        r.set_path([], "idle")

            rt = asyncio.create_task(reader())
            while not stop.is_set():
                r.move()
                seq += 1
                pending[seq] = time.perf_counter()
                await ws.send(json.dumps({"lat": round(r.lat, 6), "lon": round(r.lon, 6), "seq": seq}))
                st.sent += 1
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=ping_s)
            rt.cancel()
    except Exception:  # noqa: BLE001 - count any rider failure as an error in the load-test report
        st.errors += 1


async def run_orders(api: str, per_day: float, speed: float, lk: dict, st: Stats, stop: asyncio.Event,
                     clock_start: datetime) -> None:
    hubs = lk["hubs"]
    hub_ids = list(hubs)
    weights = [hubs[h]["demand_weight"] for h in hub_ids]
    vq, aq = lk["order_value_quantiles"], lk["address_conf_quantiles"]
    t_start = time.time()
    async with httpx.AsyncClient(base_url=api, timeout=10) as client:
        while not stop.is_set():
            sim_now = clock_start.timestamp() + (time.time() - t_start) * speed
            hour = datetime.fromtimestamp(sim_now).hour
            rate_per_real_s = per_day * lk["hourly_share"].get(str(hour), 1 / 24) * speed / 3600.0
            await asyncio.sleep(random.expovariate(max(rate_per_real_s, 1e-3)))
            hid = random.choices(hub_ids, weights)[0]
            h = hubs[hid]
            cell = random.choices(h["dropoff_cells"], h["dropoff_weights"])[0] if h["dropoff_cells"] else None
            lat, lon = h3.cell_to_latlng(cell) if cell else (h["lat"], h["lon"])
            lat += random.uniform(-0.002, 0.002)
            lon += random.uniform(-0.002, 0.002)
            body = {"hub_id": hid, "drop_lat": round(lat, 6), "drop_lon": round(lon, 6),
                    "order_value_pkr": int(random.choice(vq)), "address_confidence": float(random.choice(aq)),
                    "payment_method": "COD" if random.random() < lk["cod_share"] else "PREPAID"}
            t0 = time.perf_counter()
            try:
                resp = await client.post("/api/orders", json=body)
                if resp.status_code == 200:
                    st.orders_posted += 1
                    st.order_post_ms.append((time.perf_counter() - t0) * 1000)
            except httpx.HTTPError:
                st.errors += 1


def pct(v: list[float], q: float) -> float | None:
    if not v:
        return None
    v = sorted(v)
    return round(v[min(len(v) - 1, int(q * len(v)))], 1)


async def main_async(a: argparse.Namespace) -> dict:
    lk = json.loads((settings.processed_dir / "day5_live_lookups.json").read_text(encoding="utf-8"))
    ws_uri = a.api.replace("http", "ws", 1)
    async with httpx.AsyncClient(base_url=a.api, timeout=30) as c:
        await c.post("/api/sim/start", json={"start_sim": a.start, "speed": a.speed, "reset": True})
    st = Stats()
    stop = asyncio.Event()
    meta = list(lk["rider_meta"].items())[: a.riders]
    sims = [SimRider(rid, m[3], m[4], a.speed) for rid, m in meta]
    tasks = [asyncio.create_task(run_rider(ws_uri, r, st, a.ping_s, stop)) for r in sims]
    await asyncio.sleep(a.ping_s + 2)  # let every rider connect and send a first ping before orders start
    tasks.append(asyncio.create_task(run_orders(a.api, a.orders_per_day, a.speed, lk, st, stop,
                                                datetime.fromisoformat(a.start))))
    t0 = time.time()
    while time.time() - t0 < a.minutes * 60:
        await asyncio.sleep(15)
        async with httpx.AsyncClient(base_url=a.api, timeout=10) as c:
            k = (await c.get("/api/kpis")).json()
        print(f"[{(time.time() - t0) / 60:5.1f} min] riders {st.connected} pings {st.sent} acked {st.acked} "
              f"rtt p95 {pct(st.rtt_ms[-5000:], .95)} ms | orders {k['orders']} assigned {k['assigned']} "
              f"delivered {k['delivered']} pending {k['pending']} dispatch p95 {k['dispatch_ms_p95']} ms", flush=True)
    stop.set()
    await asyncio.sleep(1)
    for t in tasks:
        t.cancel()
    async with httpx.AsyncClient(base_url=a.api, timeout=10) as c:
        k = (await c.get("/api/kpis")).json()
    elapsed = a.minutes * 60
    return {
        "config": {"riders": a.riders, "ping_every_s": a.ping_s, "orders_per_day": a.orders_per_day,
                   "sim_speed": a.speed, "minutes": a.minutes, "sim_start": a.start},
        "load": {
            "riders_connected": st.connected,
            "pings_sent": st.sent, "pings_acked": st.acked,
            "pings_per_s": round(st.sent / elapsed, 1),
            "ping_rtt_ms_p50": pct(st.rtt_ms, .5), "ping_rtt_ms_p95": pct(st.rtt_ms, .95), "ping_rtt_ms_p99": pct(st.rtt_ms, .99),
            "orders_posted": st.orders_posted,
            "order_post_ms_p50": pct(st.order_post_ms, .5), "order_post_ms_p95": pct(st.order_post_ms, .95),
            "client_errors": st.errors,
        },
        "server_kpis": k,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8015")
    ap.add_argument("--riders", type=int, default=800)
    ap.add_argument("--orders-per-day", type=float, default=25000)
    ap.add_argument("--ping-s", type=float, default=10.0)
    ap.add_argument("--speed", type=float, default=1.0, help="simulated seconds per real second")
    ap.add_argument("--minutes", type=float, default=15.0)
    ap.add_argument("--start", default="2026-04-14T12:00:00")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    rep = asyncio.run(main_async(a))
    print(json.dumps(rep, indent=2))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2)


if __name__ == "__main__":
    main()
