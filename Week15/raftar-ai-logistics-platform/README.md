# RaftarExpress — AI Last-Mile Logistics Platform (Week 15 Capstone)

**Unified Live Platform (Days 1–5 Workbench):** https://sairafatima193-raftar-ai-logistics-platform.static.hf.space  
**Live Real-time System (Day 5, GitHub Codespaces):** https://raftar-live-69rj995jx6vphr6xx-8015.app.github.dev/ (press Continue on GitHub's notice; see [docs/deployment.md](docs/deployment.md))  
**Hugging Face Space Repository:** https://huggingface.co/spaces/sairafatima193/raftar-ai-logistics-platform  
**Day 1 Standalone Archive Link:** https://sairafatima193-raftar-ai-logistics-day1.static.hf.space

Production-grade monorepo for **RaftarExpress** (Lahore, ~25,000 orders/day, 800 riders, 15 dark-store hubs). Designed as **one unified platform across Week 15** (`src/raftar/` + shared **PostGIS 16** & **OSRM** Docker stack) with clean **day-by-day runnable pipelines, notebooks, and reports**.

> **Data & Privacy Policy:** Uses **OpenStreetMap** road/POI extracts and **100% synthetic operational data** only. Zero real customer PII.

---

## Capstone Daily Progress Index

| Day | Module Focus | Runnable Pipeline | Notebook & Deliverables | Status |
| :-: | :--- | :--- | :--- | :-: |
| **Day 1** | Geospatial Foundation, H3 Indexing, AI Address Intelligence & 60-Day PostGIS Simulation | `pipelines/run_day1.py` | [`notebooks/day1_geospatial_eda.ipynb`](notebooks/day1_geospatial_eda.ipynb) · [`docs/day1_submission_summary.md`](docs/day1_submission_summary.md) · [`docs/day1_simulation_assumptions.md`](docs/day1_simulation_assumptions.md) | Completed |
| **Day 2** | ETA Prediction, Quantile ETA, 24h H3 Demand Forecasting, COD Risk & Prep-Time JIT | `pipelines/run_day2.py` | [`notebooks/day2_ml_predictions.ipynb`](notebooks/day2_ml_predictions.ipynb) · [`docs/day2_evaluation_report.md`](docs/day2_evaluation_report.md) | Completed |
| **Day 3** | Operations Research VRP (`MD-PDPTW`), 5-Min Rolling-Horizon Dispatch, Fairness, Prayer Breaks & COD Gate | `pipelines/run_day3.py` | [`notebooks/day3_vrp_optimization.ipynb`](notebooks/day3_vrp_optimization.ipynb) · [`docs/day3_vrp_formulation.md`](docs/day3_vrp_formulation.md) · [`docs/day3_evaluation_report.md`](docs/day3_evaluation_report.md) | Completed |
| **Day 4** | SimPy City Digital Twin, 10-Day Policy Benchmark, Gymnasium PPO/DQN RL, UrduLish Delivery Agent & Ops Copilot | `pipelines/run_day4.py` | [`notebooks/day4_simulation_rl_agents.ipynb`](notebooks/day4_simulation_rl_agents.ipynb) · [`docs/day4_rl_and_simulation_report.md`](docs/day4_rl_and_simulation_report.md) · [`reports/day4/daily_ops_summary_2026-04-14.md`](reports/day4/daily_ops_summary_2026-04-14.md) | Completed |
| **Day 5** | Real-time tracking & dispatch (WebSockets + Redis), load test, dashboards, impact evaluation & A/B design, Docker Compose, monitoring & CI | `python -m raftar.realtime.api` · `python -m raftar.realtime.dispatcher` · `python -m raftar.impact.evaluate` | [`docs/architecture.md`](docs/architecture.md) · [`docs/day5_impact_report.md`](docs/day5_impact_report.md) · [`docs/day5_ab_test_design.md`](docs/day5_ab_test_design.md) · [`docs/model_cards.md`](docs/model_cards.md) · [`docs/api.md`](docs/api.md) · [`docs/user_guides.md`](docs/user_guides.md) · [`docs/future_enhancements.md`](docs/future_enhancements.md) | Completed |


---

## Day 5 Key Results Snapshot

- **Real-time system** (`src/raftar/realtime/`): FastAPI + WebSockets for riders, customers and the ops map; Redis for live state (GEO sets, hashes, streams, pub/sub); a dispatcher that first adds waiting orders to same-direction trips that have not left the hub (drops ≤ 1 km apart, first customer waits ≤ 2 min), then matches the rest to free riders every 2 s (Hungarian method, cost = Day 2 P50 ETA + time to reach the hub); geofenced pickup (100 m) and delivery (80 m); live ETA ranges pushed to the customer; COD risk scored at checkout (CRITICAL orders held until confirmed); the Day 4 PPO policy repositions riders every 20 simulated minutes; the Day 4 delivery agent answers "Mera parcel kahan hai?" from the live order. Redis was chosen over Kafka: at this fleet size it does the job in one process (reasons in `docs/architecture.md`).
- **Load test at the brief's scale** (800 riders pinging every 10 s, 25,000 orders/day, 10 real minutes): 49,761 pings, 0 errors; ping round trip p50 29 ms / p95 79 ms / p99 139 ms; order to rider assigned p50 1.1 s / p95 2.1 s; a dispatch cycle averages 38 ms; Redis used 8 MB. (`data/processed/day5_load_test_realtime_800.json`)
- **Impact** (same 10 simulated days, current operations = the validated historical replay): cost per delivered order PKR 275.9 → 266.9 (−3.3%), km per order 7.19 → 6.96, on time 89.3% → 89.6%, failed COD 450 → 402, about 25 of 800 riders freed. **About PKR 6.8 million a month** at 25,000 orders a day (range 5.3–8.5 million). ETA error 3.7 → 1.7 min (Day 2 test set). An earlier version compared against Day 4's Greedy rule, which is far worse than today's dispatchers; that comparison is not used. (`docs/day5_impact_report.md`)
- **A/B test design:** switchback by hub × 2-hour slot for 21 days; primary metric cost per delivered order; powered for the km and cost saving, with a non-inferiority check on delivery time. (`docs/day5_ab_test_design.md`)
- **Dashboards** (`/static/`): ops live map, rider view, customer tracking with chat, management KPIs with tomorrow's demand heatmap and the savings summary; Grafana for system health.
- **Deployment:** `docker compose up -d` runs PostGIS, OSRM, Redis, API, dispatcher, Prometheus and Grafana; `--profile sim` adds the simulated fleet. CI (`.github/workflows/week15-raftar-ci.yml` at the repo root): lint, real-time tests against Redis, Docker build and smoke test.

---

## Day 4 Key Results Snapshot

- **Task 1 — SimPy City Digital Twin & PostGIS Calibration**:
  - Discrete-event `SimPy` simulator modeling real OSRM road matrices, hub prep queues, traffic/rain multipliers, mid-route cancellations, and doorstep COD return trips achieved **`6.18%` mean relative error** across 6 ground-truth PostGIS KPIs (`10,948` orders across 10 multi-regime days, an `8%` sample with the fleet scaled to match). The worst fit is the slow tail: P90 delivery time is `15.6%` too high.
- **Task 2 — 10-Day Dispatch Policy Benchmark (`Greedy` vs `Hungarian` vs `OR-Tools`)**:
  - Evaluated identically across `2026-04-04` to `2026-04-13`: **`2_Hungarian_Batch_5m`** (`linear_sum_assignment` + JIT hold, re-batching every `2` min despite the name) cut road distance by **`19.60%`** (`12.06` → `9.70 km/order`) and achieved the fastest delivery (`27.3m` mean, `75.51%` On-Time); **`3_ORTools_Rolling_VRP`** (multi-drop chaining `<= 25 kg` + COD gate) achieved the lowest distance (**`9.09 km/order`, `-24.64%`**) and lowest cost (**`PKR 356.83/order`, `-23.86%`**; an illustrative `~PKR 2.80M/day` at 25k orders) but the lowest on-time rate (`68.72%`). All three gains are against `Greedy`, a weak reference that ignores prep time and zones: replaying the historical dispatcher (which knows true prep times) in the same twin scores better than all three (`90.6%` on time, `PKR 275/order`). Greedy is also more on time than Hungarian on 5 of the 6 normal days; Hungarian's lead comes from the 4 Ramadan, rain and sale days. OR-Tools' COD gate acts only on orders the simulator knows will be refused (`27` fewer refusals of `450`, a small effect).
- **Task 3 — Gymnasium RL (`PPO` & `DQN`) for Proactive Rider Repositioning**:
  - `PPO` lifted **Ramadan Pre-Iftar On-Time SLA from `86.44%` to `95.97%`** and **Regular Dinner SLA from `89.11%` to `99.06%`** with **`0.00 km` of wasted off-peak deadhead** (vs `226.7 km/day` noisy off-peak moves in `DQN`), while honestly showing minimal gain (`71.83%` → `73.63%`) during unforecasted citywide `Flash_Rain_Shock` events where zero hubs hold idle surplus (the simple reactive rule does better there, `74.48%`). PPO has the best reward but is not best at everything: DQN is marginally more on time overall (`90.08%` vs `90.00%`) and the reactive rule is cheapest (`PKR 38,421` vs `42,506`/day). The 40-min forecast the agents see is generated inside the environment (true demand ±8% noise), not the Day 2 model. Evaluated on `18` episodes per situation, one training run per algorithm.
- **Tasks 4 & 5 — Grounded UrduLish Delivery Agent & Operations Copilot**:
  - 5-tool UrduLish support agent (`status+ETA`, `reschedule`, `clarify_address`, `confirm_cod`, `raise_complaint`) driven by **Gemini**: the LLM picks the tool (structured JSON output; keyword rules as fallback) and writes the reply, and a deterministic **grounding verifier** sends the fixed template instead whenever a reply uses a number or status not in the tool output. On a recorded run of `26` messages (`10` built to bait an invented ETA, status, discount or refund; `scripts/eval_llm_agent.py`, `gemini-3.5-flash-lite`), the LLM chose the right tool for `25/25` messages with an order number (keyword rules: `76%`), `25/25` LLM replies passed the check and `26/26` replies sent were grounded; a hand review found `0` invented numbers or statuses, `0` system codes and `0` invented contact channels, with `2` mild issues (one address reply that doesn't confirm the update, one refund refusal that gives its own reason). The LLM only sees a customer-facing view of each order (plain status text, no hub/rider IDs, codes or scores), and replies that still show a code, or send the customer to a helpline, phone number, website or other channel the business doesn't run, are rejected. The verifier checks numbers and status words only, so it is a safety net, not proof. Paired with an SQL-grounded **Operations Copilot** (*"Aaj DHA hub mein late deliveries kyun barh gayi?"*), whose Gemini answers passed the number check `4/4` (numbers also checked by hand against the SQL fields), and automatic daily executive summaries.


---

## Day 3 Key Results Snapshot

- **Task 1 — Mathematical MILP Formulation & Complexity ([`docs/day3_vrp_formulation.md`](docs/day3_vrp_formulation.md))**:
  - Formal Mixed-Integer Linear Programming (`MILP`) specification for `CVRP`, `VRPTW`, `PDPTW`, and Multi-Depot `MD-PDPTW-B` over Lahore's asymmetric OSRM travel matrices (`c_ij != c_ji`), plus polynomial `NP-hardness` proof ($18! \approx 6.40 \times 10^{15}$ single-rider permutations).
- **Tasks 2 & 3 — Baselines vs. Google OR-Tools VRP (`>= 15%` Hard Target Exceeded by `3.5x–4.2x`)**:
  - **Scenario A (`18` Parcels, Single Rider, `3` Pre-1:00 PM Express, `25 kg` Limit)**: `Rider_Chosen_Order` requires `152.67 km` (`61.1%` On-Time, `33.3%` Express). `Nearest_Neighbour` (`67.07 km`) and `2-Opt` (`64.11 km`) violate pre-1:00 PM Express promises (`66.7%` Express SLA). `ORTools_GuidedLocalSearch` & `ORTools_TabuSearch` achieve **`72.34 km` (`-52.61%` km vs the rider's own order)** with **`100.0%` overall & `100.0%` Express On-Time SLA** (`22.79 kg <= 25 kg`). Against the best deadline-blind heuristic (`2-Opt`, `64.11 km`) OR-Tools drives `8.2 km` *more*: that is the price of keeping all three 1 PM promises. The shortest benchmark runs, `ORTools_CheapestArc_Greedy` and `ORTools_SimulatedAnnealing` at `59.52 km`, leave `1` of `18` parcels undelivered; their `100%` on-time counts only the `17` they serve.
  - **Scenario B (`16` Riders, `4` Hubs, `128` Deliveries + `8` `PDPTW` Pairs = `144` Stops)**: `ORTools_GuidedLocalSearch` slashes fleet distance from `935.02 km` to **`346.46 km` (`-62.95%`)** (`ORTools_TabuSearch`: **`339.83 km` / `-63.66%`**) with **`100.0%` On-Time SLA** and `8/8` valid pickup-before-delivery precedence. Note the baseline keeps every rider's pre-assigned stops (`16` riders), while OR-Tools also re-splits stops between riders and hubs (`10` bikes used); `2-Opt` on the same assignments reaches `572.82 km` (`-38.74%`). A linear scale-up of this one wave to `800` riders gives an *illustrative* `~102,180 km/day` (`~PKR 2.86M/day`); it is not a measured citywide result, and the saving would be smaller against a stronger baseline than the rider's own order.
- **Task 4 — Directional Batching & 5-Minute Rolling-Horizon Stability**:
  - Polar angular corridor clustering cuts batch road distance by **`30.63%`** (`513.41 km` → **`356.15 km`**), narrowing the mean bundle spread from `183.8°` (FIFO) to `66.1°` of compass (smallest arc holding every stop).
  - Across `12` rolling 5-minute epochs (`64` dynamic orders, `5` mid-route cancellations, `3` failed doorstep holds retained in bike capacity), our two-tier freeze lock (`VehicleVar` next-stop lock + `+1,800 m` switching inertia) cuts rider reassignment churn by **`95.0%`** (`56.04%` / `167` switches → **`2.83%` / `8` switches**).
- **Task 5 — Workload Fairness (`Gini`), Prayer/Meal Breaks & Day 2 COD Gate**:
  - Linearized workload span & route caps plus mandatory **25-minute Zuhr prayer + lunch breaks** (`FixedDurationIntervalVar` inside `[13:05, 14:15]`) cut fleet stop `Gini` from `0.5804` (`0–20` stops/rider, express-priority policy) to **`0.2763`** (`4–11` stops/rider) at `539.0 km` (policy 5, Fair + Breaks). Only policies 4 and 5 give every rider work; policies 3 and 6 lower `Gini` but still leave a rider with `0` stops. Policy 4 → 5 changes three things at once (breaks added, workload-span penalty weight `55` → `28`, max stops `10` → `11`), so its extra `94.5 km` is not the cost of the break alone.
  - The **full production policy** adds the Day 2 COD gate on top, holding `6` unconfirmed High/Critical COD orders pre-dispatch via the calibrated classifier: **`473.64 km`** for `138` of the `144` stops (the `935.02 km` baseline serves all `144`): `-49.3%` total km, or `-47.1%` per stop served (`3.43` vs `6.49 km/stop`). `Gini` rises back to `0.3777` (`0–11` stops/rider), `100.0%` SLA on dispatched stops.


---

## Day 2 Key Results Snapshot

- **Task 1 — Point ETA Benchmark (`OSRM` vs `LinearReg` vs `LightGBM` vs `XGBoost`)**:
  - Cut overall MAE by **47.5%** vs. static OSRM baseline (`3.192 min` → **`1.677 min`**), slashed **Rain MAE by 63.2%** (`5.870 min` → **`2.162 min`** across `3,214` unseen rainstorm deliveries), and lifted **% within ±5 minutes from `81.51%` to `96.27%`** across `63,385` unseen test deliveries.
- **Task 2 — Probabilistic Quantile ETA & Live Updates**:
  - Group-conditional Conformalized LightGBM Quantile Regression achieved **`51.17%` empirical P50 coverage** (target `50%`) and **`90.68%` empirical P90 coverage** overall (**`93.03%` P90 coverage in rain**, automatically widening the `P50–P90` buffer from `3.36m` to `4.28m`), generating trustworthy customer banners (`"13–18 min"`, `"20–30 min (Rain)"`) and live 4-stage milestone updates (`LiveETATracker`).
- **Task 3 — 24-Hour H3 Hexagon Demand Forecasting**:
  - Walk-forward Tweedie LightGBM across all `720` active H3 Res-8 hexagons reduced WAPE from **`70.92%`** (Seasonal Naive) to **`54.40%`** (`-23.3%`), including a **`-50.0%` WAPE reduction** on Ramadan-to-Regular transition days (`111.86%` → `55.95%`).
- **Task 4 — COD Failed-Delivery Risk, SHAP & Action Tiers**:
  - Imbalance-weighted + Isotonic-calibrated LightGBM (`108` trees) achieved **`PR-AUC = 0.1191`** (beating unweighted `0.1182`, lifting `F1 @ 0.50` from `0.00` to `0.18`, and capturing **92.0% of the `0.1240` pre-dispatch Bayes ceiling**) with **`2.30x` Lift** (`23.00%` Recall @ Top 10%). In absolute terms this is a weak signal: PR-AUC is `0.119` against `0.063` for random, refusals are mostly chance in this data, and class weighting adds only `+0.001` PR-AUC; its real effect is shifting scores so a `0.50` threshold flags anything. Treat the model as a ranking for who to confirm first, not a refusal predictor, explained via `SHAP` and mapped to 4 intervention tiers. The tier table estimates **~PKR 5.3M/week** of refused order value avoided citywide (PKR `1.85M` on the test week ÷ the `35%` training sample). That rests on *assumed* prevention rates (`65` / `42` / `22%` of refusals per tier), counts the full value of a refused parcel although it returns to stock, and is before costs such as the PKR `100` High-tier discount (up to ~PKR `1.1M/week` if every High-tier customer takes it).
- **Task 5 — Prep-Time Model & Just-in-Time (JIT) Rider Dispatch**:
  - Reduced prep-time MAE by **37.7%** (`2.38m` → **`1.48m`**); vs. a **Simple Static Hub-Median Hold** (`2.64m` wait, `0.17m` shelf-wait), dynamic ML JIT cuts rider wait by **24.3%** (`2.64m` → **`2.00m`**, saving **`0.64 min/order` = `268` fleet-hours/day / `33.5` FTEs** strictly from ML, and `5.64 min/order` / `2,348` fleet-hours/day vs. legacy immediate dispatch, but `5.00` of those `5.64` min come from any fixed hold, not from ML. The `33.5` (and `293.5`) FTE figures are idle minutes divided by 8-hour shifts, an upper bound: spare minutes spread across orders do not free whole riders) while cutting food shelf-wait to `0.05m`.

---

## Day 1 Key Results Snapshot

- **Task 1 — Lahore Road Network & OSRM Routing**:
  - `111,662` drivable OSMnx nodes & `291,423` directed edges (`21,677 km` across Lahore).
  - Real OSRM road routes average **1.38x** straight-line distance (**P90 = 1.61x**) due to Canal Bank U-turns, railway crossings, Cantt barriers, and Ravi bridges.
- **Task 2 — Uber H3 Spatial Indexing**:
  - Multi-resolution trade-off (`Res 6`–`Res 10`) selects **H3 Resolution 8** (`0.81 km²` area, `557 m` edge, `731` active Lahore cells averaging `34.2` orders/day) as the primary operational grid, paired with `Res 7` for hub territories and `Res 9` for micro-hotspots.
- **Task 3 — AI Address Intelligence (200 Labeled Lahore Addresses)**:
  - Messy Pakistani/Roman-Urdu normalizer → **Gemini structured JSON parser** → **Hybrid Nominatim + 5,450-POI OSM Landmark Matcher** with calibrated confidence scores.
  - Achieves **95.0% accuracy within 100 meters** (`190 / 200` addresses) with a **40.56 m median error**.
- **Task 4 — 60-Day PostGIS Synthetic Dataset**:
  - **`1,479,874` orders**, **`800` riders**, and **`15` hubs** bulk-loaded via `COPY` into **PostgreSQL 16 + PostGIS 3.4** (`GEOGRAPHY(POINT, 4326)` + `GIST` indexes), modeling Lunch/Dinner rushes, **30-day Ramadan shifts** (Sehri & Pre-Iftar surges), **8 stratified Rain storms** (across Regular, Ramadan, validation & test weeks), Sale spikes, and COD refusals (`6.43%` COD refusal rate).
- **Task 5 — Geospatial EDA**:
  - Executed notebook ([`notebooks/day1_geospatial_eda.ipynb`](notebooks/day1_geospatial_eda.ipynb)) + **8 standalone interactive Folium HTML maps** in `reports/day1/maps/` + static summary figures in `reports/day1/figures/`.

---

## Repository Structure

```text
raftar-ai-logistics-platform/
├── docker-compose.yml                  # PostGIS, OSRM, Redis, real-time API + dispatcher, Prometheus, Grafana (+ simulator profile)
├── docker/                             # Real-time Dockerfile, pinned requirements, Prometheus & Grafana provisioning
├── pyproject.toml                      # Editable `raftar` package (Python 3.12 via uv)
├── .env.example                        # Environment template (GEMINI_API_KEY, DB, OSRM)
├── sql/
│   ├── 01_day1_foundation.sql          # PostGIS schema, GEOGRAPHY columns & GIST indexes
│   └── 03_day3_dispatch_routes.sql     # Dispatch benchmarks & route-stop PostGIS tables
├── scripts/
│   ├── prepare_osrm.py                 # Downloads Pakistan OSM, clips Lahore & compiles OSRM MLD
│   └── build_live_portal.py            # Builds unified Day 1-3 static HF Space workbench
├── src/raftar/                         # Core platform package shared across Days 1-5
│   ├── config.py & db.py               # Central settings & PostGIS/SQLAlchemy connectors
│   ├── routing/                        # OSMnx Lahore graph & OSRM route/matrix client
│   ├── spatial/                        # Uber H3 Res 7/8/9 indexing & hex GeoJSON builders
│   ├── address/                        # Normalizer, Gemini parser, Hybrid Geocoder & Evaluator
│   ├── simulation/                     # 15 hubs, 800 riders & 60-day 1.5M order generator
│   ├── eda/                            # PostGIS SQL analytics & interactive Folium maps
│   ├── ml/                             # Day 2 Point/Quantile ETA, H3 Demand, COD Risk & Prep JIT
│   ├── dispatch/                       # Day 3 Baselines, OR-Tools VRP, Rolling Horizon & Fairness
│   ├── twin/ rl/ agents/               # Day 4 SimPy twin, PPO/DQN repositioning, delivery agent & ops copilot
│   ├── realtime/                       # Day 5 API, dispatcher, fleet simulator, live predictor, dashboards (static/)
│   └── impact/                         # Day 5 platform vs current operations evaluation
├── pipelines/
│   ├── run_day1.py                     # Day 1 CLI runner
│   ├── run_day2.py                     # Day 2 CLI runner
│   └── run_day3.py                     # Day 3 CLI runner (--step all|vrp|rolling|fairness)
├── notebooks/
│   ├── day1_geospatial_eda.ipynb       # Executed Day 1 Geospatial EDA notebook
│   ├── day2_ml_predictions.ipynb       # Executed Day 2 Predictive ML notebook
│   └── day3_vrp_optimization.ipynb     # Executed Day 3 OR-Tools VRP & Pareto notebook
├── reports/
│   ├── day1/ (figures/, maps/)         # Day 1 PNG charts & 8 interactive HTML maps
│   ├── day2/ (figures/)                # Day 2 ETA, Demand, COD SHAP & Prep JIT charts
│   └── day3/ (figures/, maps/)         # Day 3 VRP route maps, rolling churn & Pareto charts
├── docs/
│   ├── day1_simulation_assumptions.md  # Mathematical & behavioral simulation documentation
│   ├── day1_submission_summary.md      # Day 1 executive summary & grading checklist
│   ├── day2_evaluation_report.md       # Day 2 ML evaluation & calibration report
│   ├── day3_vrp_formulation.md         # Day 3 MILP VRP formulation & NP-hardness proof
│   ├── day3_evaluation_report.md       # Day 3 OR-Tools benchmark & Pareto trade-off report
│   ├── day4_rl_and_simulation_report.md # Day 4 twin validation, policies, RL, agent & copilot
│   ├── architecture.md                 # Day 5 system architecture, services, design choices
│   ├── day5_impact_report.md           # Platform vs current operations, savings, assumptions
│   ├── day5_ab_test_design.md          # Switchback A/B test design and power
│   ├── model_cards.md                  # One card per model: data, results, limits
│   ├── api.md                          # REST, WebSocket and metrics reference
│   ├── user_guides.md                  # Ops, rider, customer and management screens
│   └── future_enhancements.md          # What to build next, in order
└── tests/
    ├── test_day1_foundation.py         # Day 1 automated pytest suite
    ├── test_day2_models.py             # Day 2 automated pytest suite (+ live GBDT parity)
    └── test_day3_vrp.py                # Day 3 automated pytest suite (VRP, churn & breaks)
```

---

## Quickstart & Reproduction

### 1. Environment Setup
```powershell
uv venv --python 3.12 .venv
uv sync
Copy-Item .env.example .env
# Add your GEMINI_API_KEY in .env
```

### 2. Prepare Lahore OSRM Graph & Start Docker Services
```powershell
.\.venv\Scripts\python.exe scripts\prepare_osrm.py
docker compose up -d postgis osrm
```

### 3. Run Pipelines & Tests
```powershell
# Day 1: Geospatial foundation, H3, Address AI, 60d PostGIS simulation & EDA
.\.venv\Scripts\python.exe pipelines\run_day1.py --step all

# Day 2: Prep-Time JIT, Point & Quantile ETA, 24h H3 Demand & COD Risk + SHAP
.\.venv\Scripts\python.exe pipelines\run_day2.py --step all

# Day 3: OR-Tools VRP, 5-Min Rolling Horizon, Fairness, Breaks & COD Pareto
.\.venv\Scripts\python.exe pipelines\run_day3.py --step all

# Day 4: SimPy Digital Twin, 10-Day Policies, PPO/DQN RL, UrduLish Agent & Ops Copilot
.\.venv\Scripts\python.exe pipelines\run_day4.py --step all

# Day 4: recorded LLM run of the agent + copilot (needs GEMINI_API_KEY in .env; ~60 calls)
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"; .\.venv\Scripts\python.exe scripts\eval_llm_agent.py

# Run full automated verification suite (Days 1–5: 30 tests; needs PostGIS, OSRM and Redis running)
.\.venv\Scripts\pytest.exe tests\ -v
```

### 4. Day 5: live platform
```powershell
# Everything in containers (API on :8015, Grafana on :3001, Prometheus on :9090)
docker compose up -d redis osrm api dispatcher prometheus grafana
# Simulated fleet: 800 riders, 6x speed, 4 simulated hours
docker compose --profile sim up -d simulator
# Open http://localhost:8015/ for the ops map, rider view, customer tracking and KPIs

# Or from the venv (chat then uses the full Day 4 agent with Gemini)
$env:PYTHONPATH = "src"; $env:GEMINI_MODEL = "gemini-3.5-flash-lite"
.\.venv\Scripts\python.exe -m uvicorn raftar.realtime.api:app --port 8015
.\.venv\Scripts\python.exe -m raftar.realtime.dispatcher
.\.venv\Scripts\python.exe -m raftar.realtime.fleet_sim --riders 800 --orders-per-day 25000 --speed 6 --minutes 30

# Load test at real speed (800 riders, 25,000 orders/day, 10 minutes)
.\.venv\Scripts\python.exe -m raftar.realtime.fleet_sim --riders 800 --orders-per-day 25000 --speed 1 --minutes 10 --out data\processed\day5_load_test_realtime_800.json

# Tomorrow's demand heatmap for the KPI page (reads the Day 2 forecasts from PostGIS)
.\.venv\Scripts\python.exe -m raftar.realtime.demand_export

# Impact evaluation (10 simulated days, about 10 minutes)
.\.venv\Scripts\python.exe -m raftar.impact.evaluate
```
