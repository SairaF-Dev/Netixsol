# Day 1 Simulation Assumptions — RaftarExpress (Lahore)

## 1. Operational Scope & Privacy Guarantee
- **City & Spatial Bounds**: Greater Lahore (`74.14°E – 74.52°E`, `31.32°N – 31.66°N`), anchored strictly to **OpenStreetMap** drivable street nodes (`lahore_road_nodes.csv`) so synthetic dropoffs never fall inside rivers, canals, airport runways, or unpopulated fields.
- **Privacy Compliance**: 100% synthetic operational orders and OpenStreetMap public geographic data. **Zero real customer names, phone numbers, or private PII** are stored anywhere in the pipeline.
- **Scale**:
  - **60 consecutive days**: `2026-02-15` through `2026-04-15`
  - **Baseline volume**: ~25,000 orders/day (~1,500,000 total orders across 60 days)
  - **Fulfillment network**: 15 dark stores / hubs across Lahore
  - **Active fleet**: 800 riders (`70cc_motorbike`: 68%, `125cc_motorbike`: 25%, `electric_bike`: 7%)

---

## 2. Spatial Demand & Fleet Allocation (`lahore_hubs.py`)
- **15 Hubs**: Positioned in major commercial/residential centers (`Johar Town`, `Gulberg III`, `DHA Phase 5`, `DHA Phase 3`, `Model Town`, `Allama Iqbal Town`, `Wapda Town`, `Township`, `Garden Town`, `Shadman`, `Cantt`, `Samanabad`, `Gulshan-e-Ravi`, `Mughalpura`, `Anarkali`).
- **Demand Concentration**: Top commercial-residential hubs (`Johar Town` 13.5%, `Gulberg III` 11.5%, `DHA Phase 5` 9.2%, `DHA Phase 3` 8.5%, `Allama Iqbal Town` 8.2%) generate ~51% of citywide order volume.
- **Supply-Demand Structural Lag**: Rapidly expanding suburban zones (`Johar Town`, `Wapda Town`, `DHA Phase 5`) have a `0.82x` rider-to-demand allocation weight compared to central legacy hubs (`Gulberg`, `Model Town`, `Shadman` at `1.15x`), creating realistic peak-hour rider deficits during dinner and pre-Iftar rushes.
- **Dropoff Micro-Offset**: Customer home coordinates are sampled around real OSM street nodes with Gaussian jitter ($\sigma_{\text{lat}} \approx 24\text{ m}, \sigma_{\text{lon}} \approx 24\text{ m}$).

---

## 3. Temporal Regimes: Peaks, Ramadan, Rain & Mega-Sales

### 3.1 Intraday Demand Curves
- **Regular Days (Days 1–20 & 51–60)**:
  - **Lunch Peak (`12:00–14:59`)**: ~25.5% of daily volume.
  - **Dinner Peak (`19:00–22:59`)**: ~33.2% of daily volume.
- **Ramadan Regime (Days 21–50 — 30 Days)**:
  - **Daytime Fasting Dip (`06:00–14:59`)**: Volume drops by ~60% relative to regular daytime hours.
  - **Pre-Iftar Surge (`16:00–18:29`)**: Concentrates ~26% of the entire day's orders into a narrow 2.5-hour window, causing severe hub prep queuing and road congestion (`1.34x` extra traffic multiplier at `17:00–18:59`).
  - **Sehri Surge (`01:00–03:59`)**: Late-night orders jump `6x–12x` above regular post-midnight baselines (~18.8% of daily Ramadan orders).

### 3.2 Exogenous Shocks
- **Weekend Effect (Fri–Sun)**: `+12%` order volume multiplier.
- **Sale / Campaign Days (6 days across 60-day window)**: `+46%` order surge (`1.46x`), adding `+3.8 mins` baseline dark-store picking/packing queue delay plus nonlinear overload queueing.
- **Rain Storms (8 stratified rainy days `{2, 11, 18, 24, 32, 41, 49, 57}`, 6-hour storm windows across Regular, Ramadan, validation & test weeks)**:
  - Demand rises `+18%` (`1.18x`) as customers avoid going out.
  - Active rider turnout drops by `-18%` (`0.82x` available fleet).
  - Road travel times slow by `1.36x – 1.56x` during active rain hours.

---

## 4. Routing, Broken ETAs & Doorstep Search Penalty
- **True Road Routing**: Precomputed via **OSRM** (`/table/v1/driving`) from each hub to 3,000+ Lahore OSM road nodes, capturing real U-turns along Canal Bank Road, railway crossings, and Ravi/Cantt barriers.
- **Legacy Naive Promised ETA** (RaftarExpress's current broken formula):
  $$\text{Promised ETA (mins)} = 11.5 + 3.15 \times d_{\text{straight-line km}}$$
  Because this ignores road circuity ($d_{\text{road}} / d_{\text{straight}}$), peak traffic, hub overload, and messy addresses, promised ETAs systematically underpredict actual delivery times on high-detour and peak-hour orders.
- **Actual Delivery Duration**:
  $$\text{Actual Mins} = t_{\text{hub\_prep\_queue}} + t_{\text{osrm\_base}} \times M_{\text{traffic}} + t_{\text{doorstep\_search}}$$
  where messy addresses ($\text{address\_confidence} < 0.55$) add up to **6.5 extra minutes** of rider phone calls and lane searching ($t_{\text{doorstep\_search}} = 14.5 \times (0.60 - \text{conf})$).
- **Late SLA Definition**: An order is flagged `is_late = TRUE` when $\text{Actual Mins} - \text{Promised ETA} > 10.0\text{ mins}$.

---

## 5. Payment Split & COD Refusal Behavioral Model
- **Payment Method**: Planned high-income grid zones (`DHA`, `Gulberg`, `Model Town`) average **64% COD / 36% Prepaid**; denser cash-preferred zones (`Anarkali`, `Mughalpura`, `Samanabad`, `Township`, `Gulshan-e-Ravi`) average **79% COD / 21% Prepaid**.
- **Basket Value**: Log-normal distribution ($\mu = 7.65, \sigma = 0.58$ in log-PKR, clipped to `[350, 18,000] PKR`, median ~2,100 PKR).
- **COD Refusal Probability**: Modeled via a logistic specification for COD orders:
  $$\text{logit}(P_{\text{refuse}}) = \beta_{0,\text{zone}} + 0.058 \cdot \max(0, \text{ETA\_Error} - 8) + 0.55 \cdot \mathbb{I}(\text{Value} > 4500) + 0.85 \cdot \mathbb{I}(\text{Conf} < 0.50) + 0.38 \cdot \mathbb{I}(\text{Rain}) + 0.32 \cdot \mathbb{I}(\text{LateNight})$$
  Prepaid orders experience only a `0.2%` failed-dropoff rate. This directly links Day 1's **Address Intelligence**, **Routing/ETA error**, and **Weather/Peak congestion** to bottom-line financial losses from refused COD parcels.
