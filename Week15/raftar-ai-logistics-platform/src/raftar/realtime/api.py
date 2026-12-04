"""Real-time API: rider GPS pings, geofencing, live ETA pushes, order intake and ops feeds.

Run:  uvicorn raftar.realtime.api:app --host 0.0.0.0 --port 8015

The dispatch worker (`raftar.realtime.dispatcher`) assigns riders; this process ingests
pings, moves orders through pickup and delivery by geofence, and pushes updates to the
rider, customer and ops sockets through Redis pub/sub.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import ClassVar

import httpx
import psutil
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, Field

from raftar.ml.eta_range import format_customer_eta_range
from raftar.realtime import osrm_async, store
from raftar.realtime.live_agent import LiveAgentBridge, to_agent_record
from raftar.realtime.predictor import LivePredictor, haversine_km

PINGS = Counter("raftar_pings_total", "GPS pings received")
PING_HANDLE = Histogram("raftar_ping_handle_seconds", "Time to process one ping",
                        buckets=(0.0005, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.25))
ORDERS = Counter("raftar_orders_total", "Orders received", ["payment"])
GEOFENCE = Counter("raftar_geofence_events_total", "Geofence transitions", ["kind"])
ETA_PUSHES = Counter("raftar_eta_pushes_total", "Live ETA updates pushed to customers")
RIDER_SOCKETS = Gauge("raftar_rider_sockets", "Connected rider sockets")

STATIC_DIR = Path(__file__).resolve().parent / "static"


class OrderIn(BaseModel):
    hub_id: str
    drop_lat: float
    drop_lon: float
    order_value_pkr: int = Field(ge=0)
    payment_method: str = "COD"
    address_confidence: float = Field(0.8, ge=0, le=1)
    address_text: str = ""
    for_rider: str = ""  # a phone rider who asked for this order: the dispatcher gives it to them


class CodConfirm(BaseModel):
    mode: str = "cash"  # cash | prepay


class SimStart(BaseModel):
    start_sim: str = "2026-04-14T12:00:00"
    speed: float = 1.0
    reset: bool = True


class State:
    r = None
    http: httpx.AsyncClient | None = None
    clock = store.SimClock()
    predictor: LivePredictor | None = None
    hubs: ClassVar[dict] = {}
    riders: ClassVar[dict] = {}
    rider_sockets: ClassVar[dict[str, WebSocket]] = {}
    track_sockets: ClassVar[dict[str, set[WebSocket]]] = {}
    ops_sockets: ClassVar[set[WebSocket]] = set()
    agent: LiveAgentBridge | None = None


S = State()


def _f(h: dict, k: str, d: float = 0.0) -> float:
    try:
        return float(h.get(k, d))
    except (TypeError, ValueError):
        return d


def _leave_ts(o: dict) -> float:
    """When the order can leave the hub: its kitchen time, or later if a paired order is still cooking."""
    return max(_f(o, "ready_ts"), _f(o, "leave_ts"))


# ----------------------------------------------------------------------------- lifecycle
async def _pubsub_router() -> None:
    """Forward Redis pub/sub messages to whichever sockets are connected to this process."""
    ps = S.r.pubsub()
    await ps.psubscribe("rider:*", "track:*")
    async for msg in ps.listen():
        if msg.get("type") != "pmessage":
            continue
        ch, data = msg["channel"], msg["data"]
        if ch.startswith("rider:"):
            ws = S.rider_sockets.get(ch[6:])
            if ws is not None:
                with contextlib.suppress(Exception):
                    await ws.send_text(data)
        else:
            for ws in list(S.track_sockets.get(ch[6:], ())):
                with contextlib.suppress(Exception):
                    await ws.send_text(data)


async def _ops_broadcast() -> None:
    """One compact snapshot a second for every open ops map."""
    while True:
        await asyncio.sleep(1.0)
        if not S.ops_sockets:
            continue
        with contextlib.suppress(Exception):
            snap = json.dumps(await snapshot())
            for ws in list(S.ops_sockets):
                try:
                    await ws.send_text(snap)
                except Exception:  # noqa: BLE001 - any send failure means the socket is gone
                    S.ops_sockets.discard(ws)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    S.r = store.connect()
    S.http = httpx.AsyncClient()
    await S.clock.refresh(S.r, force=True)
    S.predictor = LivePredictor()
    S.hubs = S.predictor.lk["hubs"]
    S.riders = {rid: {"home_hub_id": m[0], "vehicle_type": m[1], "experience_tier": m[2]}
                for rid, m in S.predictor.lk["rider_meta"].items()}
    tasks = [asyncio.create_task(_pubsub_router()), asyncio.create_task(_ops_broadcast())]
    yield
    for t in tasks:
        t.cancel()
    await S.http.aclose()
    await S.r.aclose()


app = FastAPI(title="RaftarExpress Real-time API", version="1.0", lifespan=lifespan,
              description="Rider GPS pings, live dispatch state, ETA pushes and ops feeds for the RaftarExpress platform.")
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ----------------------------------------------------------------------------- helpers
async def hub_orders_last_hour(hub_id: str) -> int:
    window = S.clock.real_seconds_for(60.0)
    return int(await S.r.zcount(f"hub:{hub_id}:recent", time.time() - window, "+inf"))


def rider_speed_km_min(rider_id: str) -> float:
    return 0.40  # ~24 km/h moving speed on Lahore roads; the simulator uses the same


async def live_eta(order: dict, rider: dict, lat: float, lon: float) -> tuple[float, float, str]:
    """Remaining minutes (P50, P90) from the rider's current position."""
    hub = S.hubs[order["hub_id"]]
    speed = rider_speed_km_min(order.get("rider_id", ""))
    p50_0, p90_0 = _f(order, "eta_p50", 20), _f(order, "eta_p90", 28)
    spread = max(1.15, p90_0 / max(p50_0, 1.0))
    leg = _f(order, "road_km") / speed
    status = order.get("status")
    if status == "PICKED_UP":
        rem = haversine_km(lat, lon, _f(order, "drop_lat"), _f(order, "drop_lon")) * hub["circuity"] / speed
    else:
        to_hub = haversine_km(lat, lon, hub["lat"], hub["lon"]) * 1.35 / speed
        kitchen = max(0.0, (_leave_ts(order) - time.time()) * S.clock.speed / 60.0)
        rem = max(to_hub, kitchen) + leg
    p50 = max(1.0, rem)
    p90 = max(p50 + 2.0, p50 * spread)
    return round(p50, 1), round(p90, 1), format_customer_eta_range(p50, p90)


async def snapshot() -> dict:
    await S.clock.refresh(S.r)
    ids = list(S.rider_sockets) or []
    p = S.r.pipeline()
    for rid in ids:
        p.hmget(f"rider:{rid}", "lat", "lon", "status", "order_id")
    vals = await p.execute()
    riders = [[rid, float(v[0]), float(v[1]), v[2], v[3] or ""] for rid, v in zip(ids, vals) if v[0]]
    return {
        "type": "snapshot",
        "sim_time": S.clock.now().isoformat(timespec="seconds"),
        "riders": riders,
        "kpis": await kpis(),
    }


# ----------------------------------------------------------------------------- REST
@app.get("/health")
async def health() -> dict:
    return {"ok": bool(await S.r.ping()), "sim_time": S.clock.now().isoformat(timespec="seconds")}


@app.get("/metrics")
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/api/sim/start")
async def sim_start(body: SimStart) -> dict:
    """Start (or restart) the simulated clock. reset=True clears all live riders and orders."""
    if body.reset:
        cursor = 0
        while True:
            cursor, keys = await S.r.scan(cursor, match="*", count=2000)
            keep = [k for k in keys if not k.startswith("order:seq")]
            if keep:
                await S.r.delete(*keep)
            if cursor == 0:
                break
    await store.set_clock(S.r, datetime.fromisoformat(body.start_sim), body.speed)
    await S.clock.refresh(S.r, force=True)
    return {"sim_time": S.clock.now().isoformat(timespec="seconds"), "speed": S.clock.speed}


@app.post("/api/orders")
async def create_order(body: OrderIn) -> dict:
    if body.hub_id not in S.hubs:
        raise HTTPException(404, f"unknown hub {body.hub_id}")
    await S.clock.refresh(S.r)
    hub = S.hubs[body.hub_id]
    now_real = time.time()
    oid = str(await S.r.incr("order:seq") + 3_000_000)
    rt = await osrm_async.route(S.http, (hub["lat"], hub["lon"]), (body.drop_lat, body.drop_lon), hub["circuity"])
    load = await hub_orders_last_hour(body.hub_id)
    job = {"hub_id": body.hub_id, "rider_id": "", "drop_lat": body.drop_lat, "drop_lon": body.drop_lon,
           "address_confidence": body.address_confidence, "road_km": rt["km"], "road_mins": rt["mins"],
           "hub_orders_hour": load, "order_value_pkr": body.order_value_pkr}
    now_sim = S.clock.now()
    eta = S.predictor.predict_eta([job], now_sim)[0]  # before a rider is chosen: rider-average history
    straight = haversine_km(hub["lat"], hub["lon"], body.drop_lat, body.drop_lon)
    order = {
        "order_id": oid, "hub_id": body.hub_id, "drop_lat": body.drop_lat, "drop_lon": body.drop_lon,
        "order_value_pkr": body.order_value_pkr, "payment_method": body.payment_method,
        "address_confidence": body.address_confidence, "address_text": body.address_text,
        "road_km": rt["km"], "road_mins": rt["mins"], "route_source": rt["source"], "path": json.dumps(rt["path"]),
        "created_ts": f"{now_real:.3f}", "created_sim": now_sim.isoformat(timespec="seconds"),
        "ready_ts": f"{now_real + S.clock.real_seconds_for(hub['pred_prep_mins']):.3f}",
        "eta_p10": eta.p10, "eta_p50": eta.p50, "eta_p90": eta.p90, "eta_banner": eta.banner,
        "quoted_p50": eta.p50, "quoted_p90": eta.p90, "quoted_banner": eta.banner,
        "legacy_promise_mins": round(11.5 + straight * 3.15, 1),
        "cod_prob": "", "cod_tier": "", "cod_action": "", "status": "PENDING", "rider_id": "",
        "for_rider": body.for_rider,
    }
    if body.payment_method.upper() == "COD":
        X = S.predictor.eta_rows([job], now_sim).iloc[0]
        prob, tier, action = S.predictor.cod_risk(job, eta, X)
        order.update(cod_prob=prob, cod_tier=tier, cod_action=action)
        if tier == "CRITICAL":
            order["status"] = "HELD_COD"  # not dispatched until the customer confirms or prepays
    p = S.r.pipeline()
    p.hset(f"order:{oid}", mapping={k: str(v) for k, v in order.items()})
    p.zadd(f"hub:{body.hub_id}:recent", {oid: now_real})
    p.zremrangebyscore(f"hub:{body.hub_id}:recent", 0, now_real - S.clock.real_seconds_for(120))
    if order["status"] == "PENDING":
        p.zadd("orders:pending", {oid: now_real})
    else:
        p.sadd("orders:held", oid)
    p.incr("kpi:orders")
    if order["cod_tier"] in ("HIGH", "CRITICAL"):
        p.incr("kpi:cod_flagged")
    await p.execute()
    ORDERS.labels(body.payment_method.upper()).inc()
    await store.emit(S.r, "order_created", order_id=oid, hub_id=body.hub_id, status=order["status"],
                     cod_tier=order["cod_tier"], eta=eta.banner)
    order["path"] = rt["path"]
    return order


@app.post("/api/orders/{oid}/confirm-cod")
async def confirm_cod(oid: str, body: CodConfirm) -> dict:
    o = await S.r.hgetall(f"order:{oid}")
    if not o:
        raise HTTPException(404, "order not found")
    if o["status"] != "HELD_COD":
        return {"order_id": oid, "status": o["status"], "changed": False}
    upd = {"status": "PENDING"}
    if body.mode == "prepay":
        upd.update(payment_method="JAZZCASH_PREPAID", order_value_pkr=str(max(0, int(o["order_value_pkr"]) - 100)))
    p = S.r.pipeline()
    p.hset(f"order:{oid}", mapping=upd)
    p.srem("orders:held", oid)
    p.zadd("orders:pending", {oid: time.time()})
    await p.execute()
    await store.emit(S.r, "cod_confirmed", order_id=oid, mode=body.mode)
    await store.push(S.r, f"track:{oid}", {"type": "status", "order_id": oid, "status": "PENDING"})
    return {"order_id": oid, "status": "PENDING", "changed": True}


@app.get("/api/orders/{oid}")
async def get_order(oid: str) -> dict:
    o = await S.r.hgetall(f"order:{oid}")
    if not o:
        raise HTTPException(404, "order not found")
    o["path"] = json.loads(o.get("path") or "[]")
    if o.get("rider_id"):
        o["rider"] = await S.r.hgetall(f"rider:{o['rider_id']}")
    return o


@app.get("/api/orders-held")
async def orders_held() -> list[dict]:
    """COD orders the risk model held back until the customer confirms."""
    ids = await S.r.smembers("orders:held")
    p = S.r.pipeline()
    for oid in ids:
        p.hmget(f"order:{oid}", "order_id", "hub_id", "order_value_pkr", "cod_prob", "cod_tier", "created_ts")
    rows = [dict(zip(("order_id", "hub_id", "order_value_pkr", "cod_prob", "cod_tier", "created_ts"), v)) for v in await p.execute()]
    rows = [r for r in rows if r["order_id"]]
    return sorted(rows, key=lambda r: -float(r["created_ts"] or 0))


@app.get("/api/orders-recent")
async def orders_recent(count: int = 30) -> list[dict]:
    """The newest orders, for picking one to track."""
    seq = int(await S.r.get("order:seq") or 0)
    ids = [str(3_000_000 + i) for i in range(seq, max(0, seq - 300), -1)]
    p = S.r.pipeline()
    for oid in ids:
        p.hmget(f"order:{oid}", "order_id", "hub_id", "status", "payment_method", "cod_tier")
    out = []
    for v in await p.execute():
        if v[0]:
            out.append(dict(zip(("order_id", "hub_id", "status", "payment_method", "cod_tier"), v)))
        if len(out) >= count:
            break
    return out


@app.get("/api/riders-online")
async def riders_online() -> list[list[str]]:
    ids = sorted(S.rider_sockets)
    p = S.r.pipeline()
    for rid in ids:
        p.hget(f"rider:{rid}", "status")
    return [[rid, st or "IDLE"] for rid, st in zip(ids, await p.execute())]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)


@app.post("/api/orders/{oid}/chat")
async def order_chat(oid: str, body: ChatIn) -> dict:
    """Customer chat on the tracking page, answered by the Day 4 delivery agent from the live order."""
    o = await S.r.hgetall(f"order:{oid}")
    if not o:
        raise HTTPException(404, "order not found")
    rec = to_agent_record(o, S.hubs[o["hub_id"]]["area_name"])
    if S.agent is None:
        S.agent = await asyncio.to_thread(LiveAgentBridge)
    res = await asyncio.to_thread(S.agent.answer, body.message, rec)
    if res.get("cod_confirmed_now"):
        await confirm_cod(oid, CodConfirm(mode="prepay" if res.get("prepay") else "cash"))
    await store.emit(S.r, "chat", order_id=oid, tool=res["tool"], written_by=res["written_by"])
    return {**res, "mode": S.agent.mode}


@app.get("/api/riders/{rid}")
async def get_rider(rid: str) -> dict:
    h = await S.r.hgetall(f"rider:{rid}")
    if not h:
        raise HTTPException(404, "rider not online")
    if h.get("order_id"):
        o = await S.r.hgetall(f"order:{h['order_id']}")
        o["path"] = json.loads(o.get("path") or "[]")
        h["order"] = o
    if h.get("order_id2"):
        h["order2"] = await S.r.hgetall(f"order:{h['order_id2']}")
    h["hub"] = S.hubs.get(h.get("hub_id", ""), {})
    return h


@app.get("/api/hubs")
async def hubs() -> dict:
    out = {}
    for hid, h in S.hubs.items():
        out[hid] = {k: h[k] for k in ("name", "zone", "lat", "lon", "capacity_orders_hr")}
        out[hid]["orders_last_hour"] = await hub_orders_last_hour(hid)
    return out


@app.get("/api/events")
async def events(count: int = 50) -> list[dict]:
    rows = await S.r.xrevrange("events", count=min(count, 500))
    return [{"id": i, **f} for i, f in rows]


def _pct(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    return round(vals[min(len(vals) - 1, int(q * len(vals)))], 1)


@app.get("/api/kpis")
async def kpis() -> dict:
    p = S.r.pipeline()
    for k in ("kpi:orders", "kpi:assigned", "kpi:delivered", "kpi:on_time", "kpi:on_time_legacy",
              "kpi:cod_flagged", "kpi:reposition_moves", "kpi:delivered_km", "kpi:paired"):
        p.get(k)
    p.lrange("kpi:dispatch_ms", 0, 4999)
    p.lrange("kpi:eta_abs_err", 0, 4999)
    p.zcard("orders:pending")
    p.scard("orders:active")
    p.scard("orders:held")
    p.scard("riders:idle_set")
    *c, disp, err, pending, active, held, idle = await p.execute()
    c = [int(float(x)) if x else 0 for x in c]
    disp = [float(x) for x in disp]
    err = [float(x) for x in err]
    delivered = c[2]
    proc = psutil.Process(os.getpid())
    return {
        "orders": c[0], "assigned": c[1], "delivered": delivered, "pending": pending, "active": active, "held_cod": held,
        "on_time_pct": round(100 * c[3] / delivered, 1) if delivered else None,
        "legacy_promise_on_time_pct": round(100 * c[4] / delivered, 1) if delivered else None,
        "cod_flagged": c[5], "reposition_moves": c[6], "paired": c[8],
        "km_per_order": round(c[7] / 1000 / delivered, 2) if delivered else None,
        "dispatch_ms_p50": _pct(disp, 0.5), "dispatch_ms_p95": _pct(disp, 0.95), "dispatch_ms_p99": _pct(disp, 0.99),
        "eta_mae_mins": round(sum(err) / len(err), 2) if err else None,
        "riders_online": len(S.rider_sockets), "riders_idle": idle,
        "api_cpu_pct": proc.cpu_percent(interval=None), "api_rss_mb": round(proc.memory_info().rss / 2**20, 1),
    }


# ----------------------------------------------------------------------------- pings and geofence
async def _ensure_rider(rid: str, lat: float, lon: float) -> dict:
    h = await S.r.hgetall(f"rider:{rid}")
    if h:
        return h
    meta = S.riders.get(rid, {})
    # A rider who is not in the fleet list (a phone rider) belongs to the nearest hub.
    hub_id = meta.get("home_hub_id") or min(S.hubs, key=lambda k: haversine_km(lat, lon, S.hubs[k]["lat"], S.hubs[k]["lon"]))
    h = {"rider_id": rid, "status": "IDLE", "lat": lat, "lon": lon, "hub_id": hub_id,
         "vehicle_type": meta.get("vehicle_type", "125cc_motorbike"),
         "experience_tier": meta.get("experience_tier", "standard"), "order_id": ""}
    await S.r.hset(f"rider:{rid}", mapping={k: str(v) for k, v in h.items()})
    return h


async def handle_ping(rid: str, lat: float, lon: float) -> None:
    t0 = time.perf_counter()
    PINGS.inc()
    h = await S.r.hgetall(f"rider:{rid}")
    if not h:
        h = await _ensure_rider(rid, lat, lon)
    status = h.get("status", "IDLE")
    p = S.r.pipeline()
    p.hset(f"rider:{rid}", mapping={"lat": lat, "lon": lon, "last_ping": f"{time.time():.3f}"})
    p.geoadd("riders:geo", (lon, lat, rid))
    if status == "IDLE":
        p.geoadd("riders:idle", (lon, lat, rid))
    await p.execute()

    if status in ("TO_HUB", "AT_HUB", "TO_CUSTOMER") and h.get("order_id"):
        await _geofence_order(rid, h, lat, lon)
    elif status == "REPOSITIONING":
        hub = S.hubs.get(h.get("target_hub", ""), None)
        if hub and haversine_km(lat, lon, hub["lat"], hub["lon"]) * 1000 <= store.PICKUP_RADIUS_M:
            p = S.r.pipeline()
            p.hset(f"rider:{rid}", mapping={"status": "IDLE", "hub_id": h["target_hub"], "target_hub": ""})
            p.geoadd("riders:idle", (lon, lat, rid))
            p.sadd("riders:idle_set", rid)
            await p.execute()
            GEOFENCE.labels("reposition_arrived").inc()
            await store.emit(S.r, "reposition_arrived", rider_id=rid, hub_id=h["target_hub"])
            await store.push(S.r, f"rider:{rid}", {"type": "idle", "hub_id": h["target_hub"]})
    PING_HANDLE.observe(time.perf_counter() - t0)


async def _geofence_order(rid: str, h: dict, lat: float, lon: float) -> None:
    oid = h["order_id"]
    o = await S.r.hgetall(f"order:{oid}")
    if not o:
        return
    hub = S.hubs[o["hub_id"]]
    status = h["status"]
    now = time.time()
    if status in ("TO_HUB", "AT_HUB"):
        at_hub = haversine_km(lat, lon, hub["lat"], hub["lon"]) * 1000 <= store.PICKUP_RADIUS_M
        if at_hub and now >= _leave_ts(o):
            await _pickup(rid, h, o, now)
        elif at_hub and status == "TO_HUB":
            await S.r.hset(f"rider:{rid}", "status", "AT_HUB")
            GEOFENCE.labels("arrived_hub").inc()
    elif status == "TO_CUSTOMER":
        dist_m = haversine_km(lat, lon, _f(o, "drop_lat"), _f(o, "drop_lon")) * 1000
        if dist_m <= store.DROPOFF_RADIUS_M:
            await _deliver(rid, o, lat, lon, now, next_oid=h.get("order_id2") or "")
            return
    p50, p90, banner = await live_eta(o, h, lat, lon)
    await S.r.hset(f"order:{oid}", mapping={"live_p50": p50, "live_p90": p90, "live_banner": banner})
    ETA_PUSHES.inc()
    await store.push(S.r, f"track:{oid}", {"type": "eta", "order_id": oid, "status": o["status"], "rider": [lat, lon],
                                           "p50": p50, "p90": p90, "banner": banner})
    oid2 = h.get("order_id2") or ""
    if oid2:  # the second stop of a paired trip: first customer's remaining time plus the hop
        o2 = await S.r.hgetall(f"order:{oid2}")
        if o2:
            hop = _f(o2, "kpi_leg_km") / rider_speed_km_min(rid)
            q50, q90 = round(p50 + hop, 1), round(p90 + hop * 1.3, 1)
            b2 = format_customer_eta_range(q50, q90)
            await S.r.hset(f"order:{oid2}", mapping={"live_p50": q50, "live_p90": q90, "live_banner": b2})
            ETA_PUSHES.inc()
            await store.push(S.r, f"track:{oid2}", {"type": "eta", "order_id": oid2, "status": o2.get("status"),
                                                    "rider": [lat, lon], "p50": q50, "p90": q90, "banner": b2})


async def _pickup(rid: str, h: dict, o: dict, now: float) -> None:
    """The rider leaves the hub with the order (and the paired second order, if any)."""
    oid = o["order_id"]
    oid2 = h.get("order_id2") or ""
    o2 = await S.r.hgetall(f"order:{oid2}") if oid2 else {}
    if o2 and now < _leave_ts(o2):
        oid2 = ""  # cannot happen with the dispatcher's leave_ts, but never leave an order behind silently
        o2 = {}
    p = S.r.pipeline()
    p.hset(f"order:{oid}", mapping={"status": "PICKED_UP", "picked_ts": f"{now:.3f}"})
    if o2:
        p.hset(f"order:{oid2}", mapping={"status": "PICKED_UP", "picked_ts": f"{now:.3f}"})
    p.hset(f"rider:{rid}", "status", "TO_CUSTOMER")
    p.srem(f"hub:{o['hub_id']}:open_trips", rid)  # the trip has left: no more pairing
    await p.execute()
    stops = [[_f(o, "drop_lat"), _f(o, "drop_lon")]]
    GEOFENCE.labels("pickup").inc()
    await store.emit(S.r, "picked_up", order_id=oid, rider_id=rid)
    if o2:
        stops.append([_f(o2, "drop_lat"), _f(o2, "drop_lon")])
        GEOFENCE.labels("pickup").inc()
        await store.emit(S.r, "picked_up", order_id=oid2, rider_id=rid)
        await store.push(S.r, f"track:{oid2}", {"type": "status", "order_id": oid2, "status": "PICKED_UP"})
    await store.push(S.r, f"rider:{rid}", {"type": "pickup", "order_id": oid, "path": json.loads(o["path"]),
                                           "stops": stops})
    o["status"] = "PICKED_UP"


async def _deliver(rid: str, o: dict, lat: float, lon: float, now: float, next_oid: str = "") -> None:
    oid = o["order_id"]
    actual = S.clock.sim_minutes_since(_f(o, "created_ts"))
    quoted_hi = _f(o, "quoted_p90")
    on_time = actual <= max(quoted_hi, 1.0)
    legacy_on_time = actual <= _f(o, "legacy_promise_mins")
    p = S.r.pipeline()
    p.hset(f"order:{oid}", mapping={"status": "DELIVERED", "delivered_ts": f"{now:.3f}", "actual_mins": round(actual, 1),
                                    "on_time": int(on_time)})
    if next_oid:  # paired trip: ride on to the second customer
        p.hset(f"rider:{rid}", mapping={"status": "TO_CUSTOMER", "order_id": next_oid, "order_id2": ""})
    else:
        p.hset(f"rider:{rid}", mapping={"status": "IDLE", "order_id": "", "order_id2": ""})
        p.geoadd("riders:idle", (lon, lat, rid))
        p.sadd("riders:idle_set", rid)
    p.srem("orders:active", oid)
    p.incr("kpi:delivered")
    p.incrby("kpi:on_time", int(on_time))
    p.incrby("kpi:on_time_legacy", int(legacy_on_time))
    # Deadhead to the hub plus the delivery leg, in metres. A paired second stop only adds the hop.
    to_hub_km = _f(o, "pickup_km", 0.0)
    leg_km = _f(o, "kpi_leg_km") if o.get("kpi_leg_km") else _f(o, "road_km")
    p.incrby("kpi:delivered_km", int((to_hub_km + leg_km) * 1000))
    p.lpush("kpi:eta_abs_err", f"{abs(actual - _f(o, 'quoted_p50')):.2f}")
    p.ltrim("kpi:eta_abs_err", 0, 4999)
    await p.execute()
    GEOFENCE.labels("delivered").inc()
    await store.emit(S.r, "delivered", order_id=oid, rider_id=rid, actual_mins=round(actual, 1), on_time=on_time,
                     hub_id=o["hub_id"])
    await store.push(S.r, f"track:{oid}", {"type": "status", "order_id": oid, "status": "DELIVERED",
                                           "actual_mins": round(actual, 1)})
    await store.push(S.r, f"rider:{rid}", {"type": "delivered", "order_id": oid, "next": next_oid or None})


# ----------------------------------------------------------------------------- phone riders
# A real person can ride with the phone page (/static/phone.html): it sends the phone's GPS over the same rider
# WebSocket. These three calls add what a rider app has besides GPS: ask for a job, and confirm pickup or delivery
# by hand (the geofences still work when the rider really is at the hub or the door).
PHONE_RID = re.compile(r"^PHONE_[A-Z0-9]{4,8}$")


async def _phone_rider(rid: str) -> dict:
    if not PHONE_RID.match(rid):
        raise HTTPException(403, "only phone riders (PHONE_xxxx) can do this")
    h = await S.r.hgetall(f"rider:{rid}")
    if not h or rid not in S.rider_sockets:
        raise HTTPException(409, "start your shift first: the phone must be sending its position")
    return h


@app.post("/api/phone/{rid}/order")
async def phone_order(rid: str) -> dict:
    """A demo order from the rider's hub to a customer 1.5-3 km away; the dispatcher gives it to this rider."""
    h = await _phone_rider(rid)
    if h.get("status") != "IDLE":
        raise HTTPException(409, "finish the current job first")
    hub = S.hubs[h["hub_id"]]
    km, bearing = random.uniform(1.5, 3.0), random.uniform(0, 2 * math.pi)
    drop_lat = hub["lat"] + km * math.cos(bearing) / 111.0
    drop_lon = hub["lon"] + km * math.sin(bearing) / (111.0 * math.cos(math.radians(hub["lat"])))
    cod = random.random() < 0.6
    order = await create_order(OrderIn(
        hub_id=h["hub_id"], drop_lat=round(drop_lat, 6), drop_lon=round(drop_lon, 6),
        order_value_pkr=random.randint(900, 3500), payment_method="COD" if cod else "PREPAID",
        address_confidence=0.85, address_text="Phone rider demo order", for_rider=rid))
    return {"order_id": order["order_id"], "status": order["status"], "eta_banner": order["eta_banner"]}


@app.post("/api/phone/{rid}/pickup")
async def phone_pickup(rid: str) -> dict:
    h = await _phone_rider(rid)
    if h.get("status") not in ("TO_HUB", "AT_HUB") or not h.get("order_id"):
        raise HTTPException(409, "no parcel to collect")
    o = await S.r.hgetall(f"order:{h['order_id']}")
    now = time.time()
    wait_s = _leave_ts(o) - now
    if wait_s > 0:
        mins = wait_s * S.clock.speed / 60
        raise HTTPException(409, f"the parcel is not ready yet: about {max(1, round(mins))} min (simulated time)")
    await _pickup(rid, h, o, now)
    return {"order_id": o["order_id"], "status": "PICKED_UP"}


@app.post("/api/phone/{rid}/deliver")
async def phone_deliver(rid: str) -> dict:
    h = await _phone_rider(rid)
    if h.get("status") != "TO_CUSTOMER" or not h.get("order_id"):
        raise HTTPException(409, "collect the parcel at the hub first")
    o = await S.r.hgetall(f"order:{h['order_id']}")
    await _deliver(rid, o, _f(h, "lat"), _f(h, "lon"), time.time(), next_oid=h.get("order_id2") or "")
    return {"order_id": o["order_id"], "status": "DELIVERED", "next": h.get("order_id2") or None}


# ----------------------------------------------------------------------------- sockets
@app.websocket("/ws/rider/{rid}")
async def rider_socket(ws: WebSocket, rid: str) -> None:
    """Rider app: send {"lat", "lon", "seq"} every 10 s; receive acks, jobs, pickup/delivery and reposition orders."""
    await ws.accept()
    S.rider_sockets[rid] = ws
    RIDER_SOCKETS.set(len(S.rider_sockets))
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            lat, lon = float(msg["lat"]), float(msg["lon"])
            first = not await S.r.exists(f"rider:{rid}")
            if first:
                await _ensure_rider(rid, lat, lon)
                await S.r.sadd("riders:idle_set", rid)
            await handle_ping(rid, lat, lon)
            await ws.send_text(json.dumps({"type": "ack", "seq": msg.get("seq")}))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if S.rider_sockets.get(rid) is ws:
            S.rider_sockets.pop(rid, None)
            RIDER_SOCKETS.set(len(S.rider_sockets))
            p = S.r.pipeline()
            p.zrem("riders:idle", rid)
            p.srem("riders:idle_set", rid)
            p.zrem("riders:geo", rid)
            p.hset(f"rider:{rid}", "status", "OFFLINE")
            await p.execute()


@app.websocket("/ws/track/{oid}")
async def track_socket(ws: WebSocket, oid: str) -> None:
    """Customer tracking page: current order state, then live ETA and status pushes."""
    await ws.accept()
    S.track_sockets.setdefault(oid, set()).add(ws)
    try:
        o = await S.r.hgetall(f"order:{oid}")
        await ws.send_text(json.dumps({"type": "order", "order": {**o, "path": json.loads(o.get("path") or "[]")}}))
        while True:
            await ws.receive_text()  # keepalive; the page sends nothing important
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        S.track_sockets.get(oid, set()).discard(ws)


@app.websocket("/ws/ops")
async def ops_socket(ws: WebSocket) -> None:
    await ws.accept()
    S.ops_sockets.add(ws)
    try:
        await ws.send_text(json.dumps(await snapshot()))
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        S.ops_sockets.discard(ws)


@app.get("/")
async def index() -> FileResponse:
    f = STATIC_DIR / "index.html"
    if not f.exists():
        raise HTTPException(404, "dashboards not built")
    return FileResponse(f)
