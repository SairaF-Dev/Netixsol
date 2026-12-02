# Day 1 Submission Summary — RaftarExpress AI Last-Mile Logistics Platform

## Scenario Recap
**Client:** RaftarExpress (Lahore, ~25,000 orders/day, 800 riders, 15 fulfillment hubs)  
**Core Problems Addressed Today:** Long detour routes, naive straight-line ETAs, messy Pakistani/Roman-Urdu addresses, and unmodeled peak/Ramadan/rain/COD refusal bottlenecks.

---

## Task-by-Task Deliverables & Results

### 1. Road Network & Routing Engine (`src/raftar/routing/`)
- **OSMnx Lahore Drivable Graph**: `111,662` road nodes, `291,423` directed edges, `21,677.2 km` of mapped roads across Lahore.
- **Dockerized OSRM Engine**: Clipped Greater Lahore `.osm.pbf` (`390,911` nodes, `454,129` edges, compiled with Multi-Level Dijkstra in <210 MB RAM) serving `/route/v1/driving` and `/table/v1/driving` matrices on port `5000`.
- **Straight-Line vs. Real Road Distance (`2,992` OD pairs)**:
  - **Mean Circuity Ratio**: **1.38x** (Median **1.34x**, P90 **1.61x**).
  - Structural barriers (Canal Bank U-turns, Railway/Cantt crossings, Ravi River bridges, Walled City lanes) cause straight-line formulas to underestimate true road travel by **34%–61%+**.
  - **Visuals**: `reports/day1/figures/01_straight_vs_road_distance.png` & `reports/day1/maps/00_circuity_detours.html`.

### 2. Uber H3 Spatial Indexing (`src/raftar/spatial/h3_grid.py`)
- Indexed all `15` hubs, `800` riders, and `1,479,874` orders across **H3 Resolutions 7, 8, and 9**.
- **Quantitative Resolution Justification (at Lahore WGS84 latitude)**:
  | H3 Res | Hex Area ($\text{km}^2$) | Edge Length (m) | Active Lahore Cells | Mean Daily Orders / Cell | Operational Role |
  | :---: | :---: | :---: | :---: | :---: | :--- |
  | 6 | 39.45 | 3,897 m | 26 | 961.5 | Too coarse (merges multiple towns) |
  | **7** | **5.64** | **1,473 m** | **137** | **182.5** | **Macro hub catchment & zone SLA** |
  | **8 (Primary)** | **0.81** | **557 m** | **731** | **34.2** | **Optimal dispatch & demand grid (~2 min bike radius)** |
  | **9** | **0.12** | **211 m** | **2,519** | **9.9** | **Micro-hotspot COD refusal & gate pins** |
  | 10 | 0.016 | 80 m | 4,757 | 5.1 | Too sparse (>90% empty hourly cells) |
- **Visuals**: `reports/day1/figures/02_h3_resolution_tradeoff.png` & `reports/day1/maps/01_h3_resolution_comparison.html`.

### 3. AI Address Intelligence Pipeline (`src/raftar/address/`)
- **Normalizer**: Expands Pakistani postal shorthand (`H#`, `St#`, `Blk`, `Ph`, `Opp`) and Roman-Urdu spatial phrases (`ke samne`, `wali gali`, `k pas`) plus Lahore locality typos (`Jhr Twn` -> `Johar Town`, `AIT` -> `Allama Iqbal Town`).
- **Gemini Structured Parser**: Batched Pydantic JSON extraction (`house`, `street`, `block`, `area`, `landmark`) with multi-model Flash cascade + local JSON cache.
- **Hybrid Geocoder + Confidence**: Fuses bounded **Nominatim** lookups with a `5,450`-POI **Lahore OpenStreetMap Landmark Gazetteer** (`TF-IDF` + spatial distance gating) and outputs calibrated `[0.0, 1.0]` confidence scores.
- **200-Address Benchmark Evaluation (`address_eval_results` in PostGIS)**:
  - **Accuracy within 100 m**: **95.0%** (`190 / 200` addresses)
  - **Accuracy within 250 m**: **95.5%**
  - **Median Geocoding Error**: **40.56 meters**
  - **Visuals**: `reports/day1/figures/03_address_accuracy_eval.png` & `reports/day1/maps/02_address_accuracy_map.html`.

### 4. 60-Day Synthetic Data Generator & PostGIS (`src/raftar/simulation/`)
- Bulk-loaded **`1,479,874` orders** (`60` days, avg `24,665/day`), `800` riders, `15` hubs, and daily rider shift records into **PostgreSQL 16 + PostGIS 3.4** (`GEOGRAPHY(POINT, 4326)` + `GIST` indexes).
- Simulates regular Lunch/Dinner peaks, **30-day Ramadan regime** (daytime dip, sharp Pre-Iftar & Sehri surges), **8 stratified Rain days** (spanning Regular, Ramadan, validation, and test weeks), **6 Mega-Sale spikes**, traffic multipliers, broken straight-line ETAs, and **COD refusal** (`73.50%` COD share, `6.43%` COD refusal rate).
- Full equations & parameters documented in `docs/day1_simulation_assumptions.md`.

### 5. Geospatial EDA & Operational Insights (`notebooks/day1_geospatial_eda.ipynb`)
1. **Order Density Heatmap (`03_order_density_heatmap.html`)**: Top **20%** of active H3 Res-8 hexagons (`144` cells) generate **62.2%** of Lahore's order volume (Johar Town, Gulberg III, DHA Ph 3/5).
2. **Delivery Time by Area (`04_delivery_time_by_area.html`)**: **DHA Phase 5** experiences the longest mean delivery duration (**26.0 min**, P90 **35.6 min**) vs **Samanabad** (**17.1 min**), exacerbated by straight-line ETAs underpredicting road + queue delays.
3. **Late & COD Refusal Hotspots (`05_late_and_cod_refusal_hotspots.html`)**: COD refusals cost **PKR 190.4M** in lost GMV over 60 days—orders arriving `>25 min` late with messy addresses (`conf < 0.50`) refuse at **35.8%** vs **4.9%** for on-time clear addresses (**7.2x spike**).
4. **Rider Utilization (`06_rider_utilization.html`)**: **Wapda Town** riders hit **99.8%** shift utilization (severe queue/burnout risk), while **Garden Town** runs at **80.8%** (`97` idle mins/shift)—reallocating ~45 riders immediately relieves suburban bottlenecks.
5. **Supply vs. Demand at Peaks (`07_peak_supply_vs_demand.html`)**: During **Ramadan Pre-Iftar (`16:00–18:00`)** and Dinner peaks, **418 H3 Res-8 hexagons** breach `3.2` orders/rider-hour, pinpointing exact staging pockets in Johar Town, Wapda Town, and DHA Phase 5.
