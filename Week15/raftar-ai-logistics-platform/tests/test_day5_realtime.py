"""Day 5 real-time service: predictor, agent bridge, RL actor, and one order end to end through Redis."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime

import numpy as np
import pytest

# Use a separate Redis database so the tests never touch a running simulation.
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")

from raftar.realtime.live_agent import standard_reply, to_agent_record
from raftar.realtime.predictor import LivePredictor, cod_tier


@pytest.fixture(scope="module")
def predictor() -> LivePredictor:
    return LivePredictor()


def _job(**kw) -> dict:
    j = {"hub_id": "HUB_GUL", "rider_id": "RDR_0001", "drop_lat": 31.52, "drop_lon": 74.36, "address_confidence": 0.9,
         "hub_orders_hour": 60, "order_value_pkr": 1200}
    j.update(kw)
    return j


def test_live_eta_is_ordered_and_readable(predictor):
    est = predictor.predict_eta([_job(), _job(drop_lat=31.56, drop_lon=74.40)], datetime(2026, 4, 14, 19, 0))
    for e in est:
        assert e.p10 <= e.p50 <= e.p90
        assert e.banner.endswith("min") and "–" in e.banner
    assert est[1].p50 > est[0].p50  # a customer farther from the hub waits longer


def test_live_features_match_training_columns(predictor):
    X = predictor.eta_rows([_job()], datetime(2026, 4, 14, 19, 0))
    assert list(X.columns) == predictor.eta_features
    assert X["day_of_week"].iat[0] == 2  # Tuesday in Postgres DOW, as in training


def test_cod_risk_rises_with_risky_order(predictor):
    now = datetime(2026, 4, 14, 23, 0)
    safe, risky = _job(address_confidence=0.95, order_value_pkr=800), _job(address_confidence=0.3, order_value_pkr=7000, hub_orders_hour=260)
    scores = []
    for j in (safe, risky):
        e = predictor.predict_eta([j], now)[0]
        scores.append(predictor.cod_risk(j, e, predictor.eta_rows([j], now).iloc[0])[0])
    assert 0 <= scores[0] < scores[1] <= 1
    assert cod_tier(0.2)[0] == "CRITICAL" and cod_tier(0.12)[0] == "HIGH" and cod_tier(0.07)[0] == "MEDIUM" and cod_tier(0.01)[0] == "LOW"


def test_agent_record_mapping_and_plain_reply():
    o = {"order_id": "3000042", "status": "PICKED_UP", "hub_id": "HUB_GUL", "rider_id": "RDR_0007", "live_p50": "11.2",
         "live_p90": "15.0", "live_banner": "10–16 min", "payment_method": "COD", "order_value_pkr": "1450", "road_km": "4.1"}
    rec = to_agent_record(o, "Gulberg III")
    assert rec["status_code"] == "EN_ROUTE_WITH_RIDER" and rec["eta_range_banner"] == "10–16 min"
    reply = standard_reply(rec)
    assert "#3000042" in reply and "10–16 min" in reply
    assert "EN_ROUTE" not in reply and "RDR" not in reply
    held = to_agent_record({**o, "status": "HELD_COD"}, "Gulberg III")
    assert "confirmation" in standard_reply(held) and held["cod_confirmed"] is False


def test_ppo_actor_runs_and_maps_corridors():
    from raftar.realtime.dispatcher import PpoActor

    actor = PpoActor()
    assert len(actor.corridors) == 13 and actor.corridors[0] is None
    assert all(src in actor.hub_ids and dst in actor.hub_ids for src, dst in actor.corridors[1:])
    a = actor.act(np.zeros(30, dtype=np.float32))
    assert 0 <= a < 13


def _redis_up() -> bool:
    import redis

    try:
        return bool(redis.Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=1).ping())
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _redis_up(), reason="needs Redis (docker compose up -d redis)")
def test_order_dispatch_pickup_and_delivery_end_to_end():
    from fastapi.testclient import TestClient

    from raftar.realtime.api import app
    from raftar.realtime.dispatcher import Dispatcher

    with TestClient(app) as client:
        client.post("/api/sim/start", json={"start_sim": "2026-04-14T13:00:00", "speed": 600, "reset": True})
        hubs = client.get("/api/hubs").json()
        hub = hubs["HUB_GUL"]
        with client.websocket_connect("/ws/rider/RDR_0001") as ws:
            ws.send_text(json.dumps({"lat": hub["lat"] + 0.002, "lon": hub["lon"], "seq": 1}))
            assert json.loads(ws.receive_text())["type"] == "ack"

            o = client.post("/api/orders", json={"hub_id": "HUB_GUL", "drop_lat": 31.52, "drop_lon": 74.36,
                                                 "order_value_pkr": 900, "payment_method": "PREPAID",
                                                 "address_confidence": 0.9}).json()
            oid = o["order_id"]
            assert o["status"] == "PENDING" and o["eta_banner"]

            assigned = asyncio.run(Dispatcher().cycle())
            assert assigned == 1
            job = json.loads(ws.receive_text())
            assert job["type"] == "job" and job["order_id"] == oid

            # At the hub, kitchen already done at 600x speed: pickup by geofence.
            import time as _t
            _t.sleep(1.2)
            ws.send_text(json.dumps({"lat": hub["lat"], "lon": hub["lon"], "seq": 2}))
            msgs = [json.loads(ws.receive_text()) for _ in range(2)]
            assert any(m["type"] == "pickup" for m in msgs)
            assert client.get(f"/api/orders/{oid}").json()["status"] == "PICKED_UP"

            ws.send_text(json.dumps({"lat": 31.52, "lon": 74.36, "seq": 3}))
            msgs = [json.loads(ws.receive_text()) for _ in range(2)]
            assert any(m["type"] == "delivered" for m in msgs)
        final = client.get(f"/api/orders/{oid}").json()
        assert final["status"] == "DELIVERED" and float(final["actual_mins"]) > 0
        k = client.get("/api/kpis").json()
        assert k["delivered"] == 1 and k["dispatch_ms_p50"] is not None


@pytest.mark.skipif(not _redis_up(), reason="needs Redis (docker compose up -d redis)")
def test_paired_trip_two_orders_one_rider():
    """A second order going the same way joins a trip that has not left the hub; both are delivered in turn."""
    import time as _t

    from fastapi.testclient import TestClient

    from raftar.realtime.api import app
    from raftar.realtime.dispatcher import Dispatcher

    with TestClient(app) as client:
        client.post("/api/sim/start", json={"start_sim": "2026-04-14T13:00:00", "speed": 120, "reset": True})
        hub = client.get("/api/hubs").json()["HUB_GUL"]
        body = {"hub_id": "HUB_GUL", "order_value_pkr": 900, "payment_method": "PREPAID", "address_confidence": 0.9}
        # Load the models before the orders: at 120x the 2-minute pairing window is only 1 real second.
        d1, d2 = Dispatcher(), Dispatcher()  # one per asyncio.run (each binds its Redis client to that loop)
        with client.websocket_connect("/ws/rider/RDR_0001") as ws:
            ws.send_text(json.dumps({"lat": hub["lat"] + 0.002, "lon": hub["lon"], "seq": 1}))
            assert json.loads(ws.receive_text())["type"] == "ack"

            a = client.post("/api/orders", json={**body, "drop_lat": 31.52, "drop_lon": 74.36}).json()["order_id"]
            assert asyncio.run(d1.cycle()) == 1
            assert json.loads(ws.receive_text())["type"] == "job"

            # About 250 m from the first drop, same kitchen: joins the trip instead of waiting for a free rider.
            b = client.post("/api/orders", json={**body, "drop_lat": 31.522, "drop_lon": 74.361}).json()["order_id"]
            assert asyncio.run(d2.cycle()) == 1
            job2 = json.loads(ws.receive_text())
            assert job2["type"] == "job2" and job2["order_id"] == b
            ob = client.get(f"/api/orders/{b}").json()
            assert ob["status"] == "ASSIGNED" and ob["rider_id"] == "RDR_0001" and ob["paired_with"] == a
            assert client.get("/api/riders/RDR_0001").json()["order_id2"] == b

            # At 120x a 2-minute pairing window is 1 real second; wait until both kitchens are done.
            ready = max(float(client.get(f"/api/orders/{x}").json().get(k) or 0) for x in (a, b) for k in ("ready_ts", "leave_ts"))
            _t.sleep(max(0.0, ready - _t.time()) + 0.3)
            ws.send_text(json.dumps({"lat": hub["lat"], "lon": hub["lon"], "seq": 2}))
            msgs = [json.loads(ws.receive_text()) for _ in range(2)]
            pickup = next(m for m in msgs if m["type"] == "pickup")
            assert len(pickup["stops"]) == 2
            assert all(client.get(f"/api/orders/{x}").json()["status"] == "PICKED_UP" for x in (a, b))

            ws.send_text(json.dumps({"lat": 31.52, "lon": 74.36, "seq": 3}))
            msgs = [json.loads(ws.receive_text()) for _ in range(2)]
            assert next(m for m in msgs if m["type"] == "delivered")["next"] == b
            r = client.get("/api/riders/RDR_0001").json()
            assert r["status"] == "TO_CUSTOMER" and r["order_id"] == b

            ws.send_text(json.dumps({"lat": 31.522, "lon": 74.361, "seq": 4}))
            msgs = [json.loads(ws.receive_text()) for _ in range(2)]
            assert next(m for m in msgs if m["type"] == "delivered")["next"] is None
            assert client.get("/api/riders/RDR_0001").json()["status"] == "IDLE"
        k = client.get("/api/kpis").json()
        assert k["delivered"] == 2 and k["paired"] == 1


@pytest.mark.skipif(not _redis_up(), reason="needs Redis (docker compose up -d redis)")
def test_phone_rider_asks_for_an_order_and_delivers_it():
    """A phone rider (real GPS from the phone page) gets the order they asked for, even with a closer free rider,
    and confirms pickup and delivery by hand."""
    import time as _t

    from fastapi.testclient import TestClient

    from raftar.realtime.api import app
    from raftar.realtime.dispatcher import Dispatcher

    with TestClient(app) as client:
        client.post("/api/sim/start", json={"start_sim": "2026-04-14T13:00:00", "speed": 120, "reset": True})
        hub = client.get("/api/hubs").json()["HUB_GUL"]
        assert client.post("/api/phone/RDR_0001/order").status_code == 403  # simulated riders cannot use it
        assert client.post("/api/phone/PHONE_TEST/order").status_code == 409  # not online yet
        with client.websocket_connect("/ws/rider/RDR_0001") as sim, client.websocket_connect("/ws/rider/PHONE_TEST") as ph:
            sim.send_text(json.dumps({"lat": hub["lat"], "lon": hub["lon"], "seq": 1}))
            assert json.loads(sim.receive_text())["type"] == "ack"
            ph.send_text(json.dumps({"lat": hub["lat"] + 0.01, "lon": hub["lon"], "seq": 1}))  # about 1 km out
            assert json.loads(ph.receive_text())["type"] == "ack"
            assert client.get("/api/riders/PHONE_TEST").json()["hub_id"] == "HUB_GUL"  # nearest hub

            r = client.post("/api/phone/PHONE_TEST/order")
            assert r.status_code == 200
            oid = r.json()["order_id"]
            assert asyncio.run(Dispatcher().cycle()) == 1
            job = json.loads(ph.receive_text())
            assert job["type"] == "job" and job["order_id"] == oid
            assert client.get("/api/riders/RDR_0001").json()["status"] == "IDLE"  # the closer rider was not used

            o = client.get(f"/api/orders/{oid}").json()
            if float(o["ready_ts"]) > _t.time() + 0.5:
                assert client.post("/api/phone/PHONE_TEST/pickup").status_code == 409  # kitchen not done
            _t.sleep(max(0.0, float(o["ready_ts"]) - _t.time()) + 0.3)
            assert client.post("/api/phone/PHONE_TEST/pickup").status_code == 200
            assert json.loads(ph.receive_text())["type"] == "pickup"
            assert client.post("/api/phone/PHONE_TEST/deliver").status_code == 200
            assert json.loads(ph.receive_text())["type"] == "delivered"
            assert client.get(f"/api/orders/{oid}").json()["status"] == "DELIVERED"
            assert client.get("/api/riders/PHONE_TEST").json()["status"] == "IDLE"
