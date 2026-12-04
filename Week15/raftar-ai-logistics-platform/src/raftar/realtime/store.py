"""Redis state layout shared by the API, the dispatch worker and the simulator.

Keys
  rider:{id}           hash  status, lat, lon, hub_id, order_id, last_ping, vehicle_type, experience_tier
  riders:geo           geo   every online rider's last position (ops map)
  riders:idle          geo   riders free for a new job (dispatch searches this around a hub)
  order:{id}           hash  the order, its COD score, assignment, ETA and route
  orders:pending       zset  orders waiting for a rider, scored by creation time
  orders:active        set   assigned or picked-up orders
  hub:{id}:recent      zset  order creation times, for live hub load (orders in the last hour)
  events               stream every state change (order created, assigned, picked up, delivered, repositioned)
  kpi:*                counters and capped latency lists for the dashboards
  sim:clock            hash  start_real, start_sim (ISO), speed: the shared simulated clock
Pub/sub
  rider:{id}           jobs and status pushed to a rider's socket
  track:{order_id}     ETA and status pushes for the customer page
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
import time

import redis.asyncio as aioredis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

PICKUP_RADIUS_M = 100.0   # geofence around the hub
DROPOFF_RADIUS_M = 80.0   # geofence around the customer
EVENTS_MAXLEN = 20_000


def connect(max_connections: int = 128) -> aioredis.Redis:
    """A pool that waits for a free connection instead of failing when many pings arrive at once."""
    pool = aioredis.BlockingConnectionPool.from_url(REDIS_URL, decode_responses=True,
                                                    max_connections=max_connections, timeout=10)
    return aioredis.Redis(connection_pool=pool)


class SimClock:
    """Simulated time shared through Redis, so a demo day can run faster than real time.

    speed = simulated seconds per real second. Every service reads the same start point,
    so ETAs, kitchen waits and the model's hour-of-day features agree.
    """

    def __init__(self) -> None:
        self.start_real = time.time()
        self.start_sim = datetime.now()
        self.speed = 1.0
        self._checked = 0.0

    async def refresh(self, r: aioredis.Redis, force: bool = False) -> None:
        if not force and time.time() - self._checked < 5:
            return
        self._checked = time.time()
        h = await r.hgetall("sim:clock")
        if h:
            self.start_real = float(h["start_real"])
            self.start_sim = datetime.fromisoformat(h["start_sim"])
            self.speed = float(h["speed"])

    def now(self) -> datetime:
        return self.start_sim + timedelta(seconds=(time.time() - self.start_real) * self.speed)

    def sim_minutes_since(self, real_ts: float) -> float:
        return (time.time() - real_ts) * self.speed / 60.0

    def real_seconds_for(self, sim_minutes: float) -> float:
        return sim_minutes * 60.0 / self.speed


async def set_clock(r: aioredis.Redis, start_sim: datetime, speed: float) -> None:
    await r.hset("sim:clock", mapping={"start_real": time.time(), "start_sim": start_sim.isoformat(), "speed": speed})


async def emit(r: aioredis.Redis, kind: str, **data) -> None:
    """Append to the event stream (audit trail and ops feed)."""
    fields = {"kind": kind, "ts": f"{time.time():.3f}"}
    fields.update({k: v if isinstance(v, str) else json.dumps(v) for k, v in data.items()})
    await r.xadd("events", fields, maxlen=EVENTS_MAXLEN, approximate=True)


async def push(r: aioredis.Redis, channel: str, payload: dict) -> None:
    await r.publish(channel, json.dumps(payload))


async def record_latency(r: aioredis.Redis, key: str, ms: float, keep: int = 5000) -> None:
    p = r.pipeline()
    p.lpush(key, f"{ms:.1f}")
    p.ltrim(key, 0, keep - 1)
    await p.execute()
