# RaftarExpress — AI Last-Mile Logistics Platform (Week 15 Capstone)

Production-grade monorepo for **RaftarExpress** (Lahore, ~25,000 orders/day, 800 riders, 15 dark-store hubs). Designed as **one unified platform across Week 15** (`src/raftar/` + shared **PostGIS 16** & **OSRM** Docker stack) with clean **day-by-day runnable pipelines, notebooks, and reports**.

> **Data & Privacy Policy:** Uses **OpenStreetMap** road/POI extracts and **100% synthetic operational data** only. Zero real customer PII.

---

## Capstone Daily Progress Index

| Day | Module Focus | Runnable Pipeline | Notebook & Deliverables | Status |
| :-: | :--- | :--- | :--- | :-: |
| **Day 1** | Geospatial Foundation, H3 Indexing, AI Address Intelligence & 60-Day PostGIS Simulation | `pipelines/run_day1.py` | [`notebooks/day1_geospatial_eda.ipynb`](notebooks/day1_geospatial_eda.ipynb) · [`docs/day1_submission_summary.md`](docs/day1_submission_summary.md) · [`docs/day1_simulation_assumptions.md`](docs/day1_simulation_assumptions.md) | Completed |
| **Day 2** | Demand Forecasting & ML ETA Prediction *(Upcoming)* | `pipelines/run_day2.py` | Plugs directly into `orders`, `h3_res8`, and `OSRMClient` | Planned |
| **Day 3** | Dynamic Dispatch & VRP Route Optimization *(Upcoming)* | `pipelines/run_day3.py` | Uses `OSRMClient.travel_time_matrix` & `riders` | Planned |
| **Day 4** | COD Refusal Risk & Real-Time Ops Copilot *(Upcoming)* | `pipelines/run_day4.py` | Uses `address_confidence` & `orders` risk features | Planned |
| **Day 5** | Unified FastAPI Backend, Live Dashboard & MLOps *(Upcoming)* | `pipelines/run_day5.py` | End-to-end platform serving | Planned |

---

## Day 1 Key Results Snapshot

- **Task 1 — Lahore Road Network & OSRM Routing**:
  - `111,662` drivable OSMnx nodes & `291,423` directed edges (`21,677 km` across Lahore).
  - Real OSRM road routes average **1.38x** straight-line distance (**P90 = 1.61x**) due to Canal Bank U-turns, railway crossings, Cantt barriers, and Ravi bridges.
- **Task 2 — Uber H3 Spatial Indexing**:
  - Multi-resolution trade-off (`Res 6`–`Res 10`) selects **H3 Resolution 8** (`0.81 km²` area, `557 m` edge, `724` active Lahore cells averaging `34.5` orders/day) as the primary operational grid, paired with `Res 7` for hub territories and `Res 9` for micro-hotspots.
- **Task 3 — AI Address Intelligence (200 Labeled Lahore Addresses)**:
  - Messy Pakistani/Roman-Urdu normalizer → **Gemini structured JSON parser** → **Hybrid Nominatim + 5,450-POI OSM Landmark Matcher** with calibrated confidence scores.
  - Achieves **95.0% accuracy within 100 meters** (`190 / 200` addresses) with a **40.56 m median error**.
- **Task 4 — 60-Day PostGIS Synthetic Dataset**:
  - **`1,482,411` orders**, **`800` riders**, and **`15` hubs** bulk-loaded via `COPY` into **PostgreSQL 16 + PostGIS 3.4** (`GEOGRAPHY(POINT, 4326)` + `GIST` indexes) in ~80s, modeling Lunch/Dinner rushes, **30-day Ramadan shifts** (Sehri & Pre-Iftar surges), Rain storms, Sale spikes, and COD refusals (`6.49%` COD refusal rate).
- **Task 5 — Geospatial EDA**:
  - Executed notebook ([`notebooks/day1_geospatial_eda.ipynb`](notebooks/day1_geospatial_eda.ipynb)) + **8 standalone interactive Folium HTML maps** in `reports/day1/maps/` + static summary figures in `reports/day1/figures/`.

---

## Repository Structure

```text
raftar-ai-logistics-platform/
├── docker-compose.yml                  # Shared PostGIS 16 + OSRM routing containers
├── pyproject.toml                      # Editable `raftar` package (Python 3.12 via uv)
├── .env.example                        # Environment template (GEMINI_API_KEY, DB, OSRM)
├── sql/
│   └── 01_day1_foundation.sql          # PostGIS schema, GEOGRAPHY columns & GIST indexes
├── scripts/
│   └── prepare_osrm.py                 # Downloads Pakistan OSM, clips Lahore & compiles OSRM MLD
├── src/raftar/                         # Core platform package shared across Days 1-5
│   ├── config.py & db.py               # Central settings & PostGIS/SQLAlchemy connectors
│   ├── routing/                        # OSMnx Lahore graph & OSRM route/matrix client
│   ├── spatial/                        # Uber H3 Res 7/8/9 indexing & hex GeoJSON builders
│   ├── address/                        # Normalizer, Gemini parser, Hybrid Geocoder & Evaluator
│   ├── simulation/                     # 15 hubs, 800 riders & 60-day 1.5M order generator
│   └── eda/                            # PostGIS SQL analytics & interactive Folium maps
├── pipelines/
│   └── run_day1.py                     # Day 1 CLI runner (--step all|routing|simulate|h3|address|eda)
├── notebooks/
│   └── day1_geospatial_eda.ipynb       # Executed Day 1 Geospatial EDA notebook
├── reports/day1/
│   ├── figures/                        # Publication PNG charts (circuity, H3, address eval, EDA)
│   └── maps/                           # 8 interactive HTML maps (00_circuity .. 07_peak_supply)
├── docs/
│   ├── day1_simulation_assumptions.md  # Mathematical & behavioral simulation documentation
│   └── day1_submission_summary.md      # Day 1 executive summary & grading checklist
└── tests/
    └── test_day1_foundation.py         # Automated pytest suite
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

### 3. Run Day 1 Pipeline & Tests
```powershell
# Run full Day 1 pipeline (or individual stages: routing, simulate, h3, address, eda)
.\.venv\Scripts\python.exe pipelines\run_day1.py --step all

# Run automated verification tests
.\.venv\Scripts\pytest.exe tests\test_day1_foundation.py -v
```
