# RaftarExpress — AI Last-Mile Logistics Platform (Week 15 Capstone)

**Unified Live Platform (Day 1 + Day 2 Workbench):** https://sairafatima193-raftar-ai-logistics-platform.static.hf.space  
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


---

## Day 2 Key Results Snapshot

- **Task 1 — Point ETA Benchmark (`OSRM` vs `LinearReg` vs `LightGBM` vs `XGBoost`)**:
  - Cut MAE by **43.4%** vs. static OSRM baseline (`2.974 min` → **`1.682 min`**) and lifted **% within ±5 minutes from `83.99%` to `96.73%`** across `61,297` unseen test deliveries.
- **Task 2 — Probabilistic Quantile ETA & Live Updates**:
  - Conformalized LightGBM Quantile Regression achieved **`52.23%` empirical P50 coverage** (target `50%`) and **`90.60%` empirical P90 coverage** (target `90%`), generating trustworthy customer banners (`"13–18 min"`) and live 4-stage milestone updates (`LiveETATracker`).
- **Task 3 — 24-Hour H3 Hexagon Demand Forecasting**:
  - Walk-forward Tweedie LightGBM across all `724` active H3 Res-8 hexagons reduced WAPE from **`71.09%`** (Seasonal Naive) to **`55.19%`** (`-22.4%`), including a **`-46.9%` WAPE reduction** on Ramadan-to-Regular transition days (`108.21%` → `57.47%`).
- **Task 4 — COD Failed-Delivery Risk, SHAP & Action Tiers**:
  - Imbalance-weighted + Isotonic-calibrated LightGBM achieved **`2.27x` Lift** (`22.72%` Recall @ Top 10%, `PR-AUC = 0.1045`), explained via `SHAP` (`hex_hist_cod_refusal_rate`, `address_confidence`, `order_value_pkr`, `pred_delay_p90_mins`) and mapped to 4 operational intervention tiers protecting **~PKR 5.2M/week** citywide.
- **Task 5 — Prep-Time Model & Just-in-Time (JIT) Rider Dispatch**:
  - Reduced prep-time MAE by **35.0%** (`2.34m` → **`1.52m`**) and cut rider counter waiting time by **75.5%** (`7.48m` → **`1.83m`**, saving **`5.65 min/order`** = **`2,354` fleet-hours/day** while keeping food shelf-wait at `0.10m`).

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

### 3. Run Pipelines & Tests
```powershell
# Day 1: Geospatial foundation, H3, Address AI, 60d PostGIS simulation & EDA
.\.venv\Scripts\python.exe pipelines\run_day1.py --step all

# Day 2: Prep-Time JIT, Point & Quantile ETA, 24h H3 Demand & COD Risk + SHAP
.\.venv\Scripts\python.exe pipelines\run_day2.py --step all

# Run full automated verification suite (Day 1 + Day 2: 10 tests)
.\.venv\Scripts\pytest.exe tests\ -v
```
