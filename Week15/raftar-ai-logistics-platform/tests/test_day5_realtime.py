"""Day 5 real-time service: predictor, agent bridge, RL actor, and one order end to end through Redis."""

from __future__ import annotations

import asyncio
from datetime import datetime
import json
import os

import numpy as np
import pytest

# Use a separate Redis database so the tests never touch a running simulation.
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")

from raftar.realtime.live_agent import standard_reply, to_agent_record  # noqa: E402
from raftar.realtime.predictor import LivePredictor, cod_tier  # noqa: E402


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
    except Exception:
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
