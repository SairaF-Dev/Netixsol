# RaftarExpress platform architecture

How the pieces built over five days fit together, from a rider's GPS ping to the CEO's savings number.

## The system at a glance

```mermaid
flowchart LR
    subgraph Apps
        RA[Rider app<br/>GPS every 10 s]
        CU[Customer tracking page]
        OPS[Ops live map]
        MG[Management KPIs]
    end

    subgraph Live["Real-time services (Docker)"]
        API[API<br/>FastAPI + WebSockets]
        DSP[Dispatch worker<br/>Hungarian every 2 s<br/>RL repositioning every 20 min]
        RED[(Redis<br/>rider positions, orders,<br/>event stream, pub/sub)]
        OSRM[OSRM<br/>Lahore road network]
    end

    subgraph Models["Trained models (Days 2 and 4)"]
        ETA[ETA P10/P50/P90]
        COD[COD refusal risk]
        PPO[PPO repositioning policy]
        AG[UrduLish delivery agent]
    end

    subgraph Batch["Offline (Days 1 to 4)"]
        PG[(PostGIS<br/>orders, hubs, riders,<br/>audit logs)]
        TW[Digital twin<br/>10 simulated days]
    end

    MON[Prometheus + Grafana]

    RA <-- WebSocket --> API
    CU <-- WebSocket --> API
    OPS <-- WebSocket --> API
    MG --> API
    API <--> RED
    DSP <--> RED
    API --> OSRM
    API --> ETA
    API --> COD
    API --> AG
    DSP --> ETA
    DSP --> PPO
    AG -.-> PG
    TW --> PG
    MON --> API
    MON --> DSP
```

## One order, start to finish

1. **Order arrives** (`POST /api/orders`). The API gets the road route from OSRM, the ETA range from the Day 2 quantile model and, for cash orders, the refusal risk from the Day 2 COD model. A *critical*-risk COD order is held until the customer confirms or prepays; everything else joins the waiting list in Redis.
2. **Dispatch** (worker, every 2 seconds). Free riders within 5 km of the hub (10 km once an order has waited 20 s) are found with a Redis geo search. Every order–rider pair is scored with the ETA model, using that rider's own history, plus any extra time the rider needs to reach the hub. The Hungarian method picks the best assignment per hub. The rider gets the job over their socket; the customer page gets the ETA.
3. **Pickup.** The rider's pings move them toward the hub. Once they are within 100 m and the kitchen is done, the order is marked picked up, and the rider receives the road route to the customer.
4. **On the way.** Each ping updates the customer's ETA range from the rider's live position.
5. **Delivery.** Within 80 m of the customer, the order is delivered; on-time, ETA error and km are recorded, and the rider is free again.
6. **Repositioning** (every 20 simulated minutes). The Day 4 PPO policy looks at free riders, waiting orders and expected demand at six hubs, and may move a group of riders toward a hub about to run short. A move is skipped if the source hub has no riders to spare.

## Services

| Service | Code | What it does | Scales by |
| :--- | :--- | :--- | :--- |
| API | `raftar.realtime.api` | Pings, geofences, ETA pushes, orders, chat, dashboards, `/metrics` | More API containers behind a load balancer; state is in Redis |
| Dispatch worker | `raftar.realtime.dispatcher` | Assignment and repositioning | One worker per group of hubs |
| Fleet simulator | `raftar.realtime.fleet_sim` | 800 simulated riders and a day's orders, for demos and load tests | Not used in production |
| Redis | `redis:7-alpine` | Live state, event stream, pub/sub | Memory: about 2.4 KB per order (mostly its route), 0.25 KB per rider; a full day of 25,000 orders is about 60 MB |
| OSRM | `osrm-backend` | Road routes and travel times on the Lahore network | Read-only, can be replicated |
| PostGIS | `postgis/postgis` | History, training data, audit logs | Not on the live path |
| Prometheus, Grafana | `prom/prometheus`, `grafana/grafana` | Pings per second, dispatch latency, geofence events, repositioning | |

## Why these choices

- **Redis, not Kafka.** At 800 riders and 80 pings a second, Redis handles positions (geo sets), state (hashes), an event log (streams) and fan-out (pub/sub) in one process; during the 800-rider test it used 8 MB. Kafka would add a broker and ZooKeeper/KRaft for throughput this fleet doesn't need. If the fleet grows tenfold, the event stream is the piece to move to Kafka; the rest stays.
- **WebSockets** for riders, customers and the ops map: one open connection each, server pushes the moment something changes.
- **Batch dispatch every 2 seconds** instead of one order at a time, so orders that arrive together at a hub are matched to riders together (Hungarian method) rather than first come, first served. It keeps order-to-rider time under about 2 seconds at the 800-rider load. It is not where the money comes from: in the Day 4 simulator, free-rider matching of any kind (greedy or Hungarian) does worse than today's dispatchers, who know the kitchens. The saving measured in `day5_impact_report.md` comes from pairing same-direction orders and the COD check, so the dispatcher pairs first: a waiting order joins a trip that has not left its hub when the drops are at most 1 km apart and the first customer waits at most 2 extra minutes.
- **The same models online and offline.** The live service loads the exact Day 2 model files and builds features the way training did (checked by a test), so live ETAs match the evaluated ones.
- **A lean live image.** The real-time image carries only what the live path imports (FastAPI, Redis client, LightGBM, scikit-learn, h3), not the research stack (osmnx, geopandas, PyTorch).

## Simulated time

Demos can run a day faster than real time. The simulator sets a shared clock in Redis (`sim:clock`: start time and speed), and every service reads it, so ETAs, kitchen times and the model's hour-of-day features agree. At speed 1 the system runs in real time.
