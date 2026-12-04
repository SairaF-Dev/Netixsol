# Real-time API

Service: `raftar.realtime.api` (FastAPI), port **8015**. Interactive docs with every request and response schema: `http://localhost:8015/docs`.

Start it with Docker (`docker compose up -d redis osrm api dispatcher`) or from the venv:

```bash
PYTHONPATH=src uvicorn raftar.realtime.api:app --port 8015
PYTHONPATH=src python -m raftar.realtime.dispatcher
```

There is no login: this is a demo service. Before real use, the rider and ops endpoints need authentication (see `future_enhancements.md`).

## Order lifecycle

```
POST /api/orders ──► PENDING ──(dispatcher, ≤ 2 s)──► ASSIGNED ──(rider within 100 m of hub, food ready)──► PICKED_UP ──(rider within 80 m of customer)──► DELIVERED
        │
        └─ COD risk CRITICAL ──► HELD_COD ──(customer or ops confirms)──► PENDING
```

**Pairing.** Before matching free riders, the dispatcher tries to add each waiting order to a trip that has not left its hub: the rider has one order, the two drops are at most `PAIR_KM` (default 1.0 km) apart, and waiting for the second kitchen delays the first customer by at most `PAIR_DELAY_MIN` (default 2 simulated minutes). The first customer keeps their place and is delivered first. Set `PAIR_KM=0` to turn pairing off.

## REST endpoints

| Method | Path | What it does |
| :--- | :--- | :--- |
| GET | `/health` | `{"ok": true, "sim_time": "..."}` |
| GET | `/metrics` | Prometheus metrics |
| POST | `/api/sim/start` | Set the shared clock. Body `{"start_sim": "2026-04-14T12:00:00", "speed": 6, "reset": true}`. `reset` wipes live state. |
| POST | `/api/orders` | Create an order: route, ETA range, COD risk |
| GET | `/api/orders/{id}` | One order, with its route and rider position |
| POST | `/api/orders/{id}/confirm-cod` | Release a held COD order. Body `{"mode": "cash"}` or `{"mode": "prepay"}` |
| POST | `/api/orders/{id}/chat` | Customer chat. Body `{"message": "Mera parcel kahan hai?"}` |
| GET | `/api/orders-held` | COD orders waiting for confirmation |
| GET | `/api/orders-recent?count=40` | Latest orders |
| GET | `/api/riders-online` | All riders: id, position, status |
| GET | `/api/riders/{id}` | One rider and the current job |
| GET | `/api/hubs` | The 15 hubs |
| GET | `/api/events?count=40` | Latest events: order created, assigned, paired, picked up, delivered, repositioning, COD confirmed |
| GET | `/api/kpis` | Live totals for dashboards: orders, on time, dispatch latency p50/p95/p99, ETA error, km per order, COD flagged, riders moved |

### Create an order

```bash
curl -X POST localhost:8015/api/orders -H 'Content-Type: application/json' -d '{
  "hub_id": "HUB_GUL", "drop_lat": 31.52, "drop_lon": 74.355,
  "order_value_pkr": 4200, "payment_method": "COD",
  "address_confidence": 0.55, "address_text": "Gulberg 3 main market ke peeche"}'
```

Response (shortened):

```json
{
  "order_id": "3001087", "status": "PENDING",
  "road_km": 2.66, "road_mins": 5.0, "route_source": "osrm",
  "eta_p10": 14.8, "eta_p50": 16.8, "eta_p90": 19.8, "eta_banner": "16–21 min",
  "legacy_promise_mins": 15.9,
  "cod_prob": 0.036, "cod_tier": "LOW", "cod_action": "Dispatch as normal"
}
```

- `route_source` is `straight_line` if OSRM is not reachable.
- `cod_tier` is CRITICAL (≥ 0.17, order held), HIGH (≥ 0.11), MEDIUM (≥ 0.06) or LOW. Prepaid orders are not scored.
- `legacy_promise_mins` is the old straight-line promise, kept to compare on-time rates.

### Chat

Response from the lean Docker image (template reply):

```json
{"reply": "Aap ka order #3001087: order hub par tayyar ho raha hai. Andazan 16–21 min mein pohanch jaye ga.",
 "tool": "get_order_status_and_eta", "written_by": "standard", "mode": "standard"}
```

With the full agent stack and a Gemini key, the response also carries `grounded`, `llm_verdict`, `cod_confirmed_now` and `prepay`.

`written_by` is `assistant` when Gemini wrote the reply and it passed the grounding check, `standard` for the fixed template. The lean Docker image has no agent stack, so it always answers with the template.

## WebSockets

All messages are JSON text frames.

### Rider app: `/ws/rider/{rider_id}`

Send a position every 10 seconds:

```json
{"lat": 31.5204, "lon": 74.3587, "seq": 42}
```

Messages from the server:

| `type` | Meaning |
| :--- | :--- |
| `ack` | Ping received (`seq` echoed) |
| `job` | New order: `order_id`, `hub` [lat, lon], `drop` [lat, lon] |
| `job2` | Second order added to the trip: `order_id`, `drop` [lat, lon] |
| `pickup` | Picked up (geofence): `order_id`, `path` to the first customer, `stops` (one drop, or two on a paired trip) |
| `delivered` | Delivered (geofence); `next` is the second order's id on a paired trip, else null |
| `reposition` | Move to another hub: `to_hub`, `target` [lat, lon] |
| `idle` | Back to free at `hub_id` |

Pickup and delivery are detected from positions; the rider does not press a button.

### Customer tracking: `/ws/track/{order_id}`

First message: `{"type": "order", "order": {...}}`. Then:

| `type` | Meaning |
| :--- | :--- |
| `assigned` | Rider assigned, with `p50`, `p90`, `banner` |
| `eta` | Live update while on the way: `rider` [lat, lon], `banner`, `status` |
| `status` | Status changed (`PENDING` after COD confirmation, `PICKED_UP`, `DELIVERED` with `actual_mins`) |

### Ops map: `/ws/ops`

One `snapshot` per second: `sim_time`, `riders` as `[id, lat, lon, status]`, and `kpis` (same as `/api/kpis`).

## Metrics (Prometheus)

API (`:8015/metrics`) and dispatcher (`:9101/metrics`):

| Metric | Type |
| :--- | :--- |
| `raftar_pings_total` | Rider pings received |
| `raftar_ping_handle_seconds` | Time to process one ping |
| `raftar_orders_total` | Orders, by payment method |
| `raftar_eta_pushes_total` | Live ETA updates sent to customers |
| `raftar_rider_sockets` | Riders connected now |
| `raftar_geofence_events_total` | Pickups and deliveries |
| `raftar_dispatch_latency_seconds` | Order created to rider assigned |
| `raftar_dispatch_cycle_seconds` | One dispatch cycle |
| `raftar_assigned_total` | Orders assigned |
| `raftar_paired_total` | Orders added to a trip that had not left the hub |
| `raftar_reposition_moves_total` | Riders moved by the RL policy |

Grafana (`:3001`) opens on the "RaftarExpress live" dashboard built from these.
