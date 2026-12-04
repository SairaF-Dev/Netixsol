# Day 2 Model Evaluation Report — RaftarExpress AI Last-Mile Logistics Platform

## Executive Summary
Customers forgive a 40-minute delivery when promised **`"35–45 min"`**, but churn and refuse Cash-on-Delivery (COD) parcels when **`"15 min"`** turns into 50. Building directly on our Day 1 PostGIS geospatial database (`1,479,874` orders, `800` riders, `15` hubs, with 8 rainstorm days stratified across train, validation, and test splits) and live OSRM routing engine, Day 2 delivers the **four predictive ML pillars** (`src/raftar/ml/`) that power customer promises, proactive fleet staging, COD loss prevention, and rider dispatch timing.

### Zero-Leakage Protocol
- **Strict Chronological Split (Rain & Sale Stratified)**: Models train strictly on earlier dates (`Days 1–46`: `392,629` sampled orders, 6 rain days), calibrate early-stopping / group-conditional conformal / isotonic layers on `Days 47–53` (`61,950` orders, 1 rain day), and report all final metrics on unseen future `Days 54–60` (`63,385` orders, including `3,214` unseen rainstorm deliveries).
- **Causal Upstream Chaining**: Ex-post realized `prep_wait_mins` and `traffic_multiplier` are never leaked into pre-dispatch models. Instead, **Task 5's Prep-Time Model** predicts `pred_prep_mins` out-of-fold, feeding **Tasks 1 & 2 (Point & Quantile ETA)**, whose `P50 / P90` predictions feed **Task 4 (COD Refusal Risk)**.

---

## Task 1: Point ETA Benchmark (`src/raftar/ml/eta_models.py`)

Evaluated across `63,385` unseen test-week deliveries (including `3,214` rainstorm orders) using route topology (`road_distance_km`, `circuity_ratio`, `osrm_base_mins`, `address_confidence`), cyclical time & Ramadan flags, weather, rain-aware historical corridor traffic index, predicted prep time, lagged rider speed/late history, and multi-drop `stops_before`:

| Model | MAE (mins) | RMSE (mins) | Median AE (mins) | % Within ±5 min | % Within ±3 min | Rain MAE | Messy Addr MAE | Multi-Stop MAE |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Legacy_StraightLine` (Day 1) | 3.676 | 4.879 | 2.800 | 73.94% | 53.64% | 6.331 | 4.086 | 3.890 |
| `OSRM_Baseline` (Road + Static Prep) | 3.192 | 4.260 | 2.500 | 81.51% | 58.26% | 5.870 | 3.502 | 3.389 |
| `Linear_Regression` (`Ridge`) | 1.982 | 2.607 | 1.595 | 94.32% | 79.29% | 3.335 | 2.045 | 1.992 |
| `LightGBM` | 1.678 | 2.259 | **1.307** | 96.04% | 85.93% | **2.162** | 1.667 | 1.682 |
| **`XGBoost` (`hist`)** | **1.677** | **2.239** | 1.331 | **96.27%** | **86.22%** | 2.201 | **1.658** | **1.680** |

- **Key Finding**: Gradient-boosted trees (`XGBoost` & `LightGBM`) cut overall MAE by **47.5%** vs. the static OSRM baseline (`3.192m` → `1.677m`), lift **% within ±5 minutes from `81.51%` to `96.27%`**, and slash **Rain MAE by 63.2%** (`5.870m` → `2.162m`) while eliminating underestimation on messy addresses (`4.086m` → `1.658m`).

---

## Task 2: Probabilistic ETA, Calibration & Live Updates (`src/raftar/ml/eta_quantile.py`)

Trained **LightGBM Quantile Regressors** (`P10`, `P50`, `P90`) with **Group-Conditional (Mondrian) Conformal Calibration** across clear and rainy validation windows and strict monotonicity ($P10 \le P50 \le P90$):

| Test Subgroup | Orders | Empirical P10 (Target 10%) | Empirical P50 (Target 50%) | Empirical P90 (Target 90%) | Mean `P50–P90` Buffer |
| :--- | ---: | :---: | :---: | :---: | :---: |
| **Overall Test Set** | 63,385 | **10.51%** | **51.17%** | **90.68%** | 3.40 min |
| Clear Weather | 60,171 | 10.28% | **50.99%** | **90.56%** | 3.36 min |
| **Rainy Weather** | 3,214 | 14.78% | **54.60%** | **93.03%** | **4.28 min** |
| Sale Surge Days | 12,781 | 9.54% | **49.02%** | **90.85%** | 3.47 min |
| Messy Addresses (`conf < 0.50`) | 11,150 | 10.33% | **51.17%** | **90.78%** | 3.39 min |

- **Weather-Aware Customer Range Promises**: Automatically widens the `P50–P90` uncertainty buffer during storms (`3.36 min` → `4.28 min`) and formats `(P50, P90)` into clean banners (e.g., `"13–18 min"` in Allama Iqbal Town where actual was `13.4m`; `"20–30 min (Rain)"` & `"15–20 min (Rain)"` in Shadman during storm windows), ensuring **90.68%** overall and **93.03%** of rainstorm deliveries arrive at or before the upper bound.
- **Stateful Live ETA Tracker (`LiveETATracker`)**: Progressively collapses remaining uncertainty across `1_ORDER_PLACED` → `2_PREP_READY_RIDER_PICKUP` → `3_EN_ROUTE_HALFWAY` → `4_ARRIVING_AT_STREET` (adapting doorstep search buffer based on `address_confidence`).

---

## Task 3: 24-Hour H3 Hexagon Demand Forecasting (`src/raftar/ml/demand_forecast.py`)

Evaluated walk-forward 24-hour ahead forecasts across all **`720` active H3 Res-8 hexagons** (`397,440` hex-hours, `565,494` orders) using strictly $\ge 24\text{h}$ causal lags (`lag_24h`, `lag_48h`, `lag_72h`, `lag_168h`), H3 1-ring spatial neighbor lags, and historical hex-regime-hour priors with a **LightGBM Tweedie (`p=1.25`)** forecaster:

| Operational Regime | Hex-Hours | Actual Orders | Seasonal Naive (24h) WAPE | Weekly Naive (168h) WAPE | LightGBM 24h WAPE | Relative WAPE Reduction |
| :--- | ---: | ---: | :---: | :---: | :---: | :---: |
| **Overall (All Test Folds)** | 397,440 | 565,494 | 70.92% | 80.02% | **54.40%** | **-23.3%** |
| Regular Days | 172,800 | 249,534 | 73.42% | 91.67% | **53.93%** | **-26.5%** |
| Ramadan Days (Sehri & Pre-Iftar) | 224,640 | 315,960 | 68.94% | 70.83% | **54.78%** | **-20.5%** |
| Sale Surge Days | 34,560 | 68,336 | 59.39% | 75.58% | **46.78%** | **-21.2%** |
| Rainy Storm Hours | 12,960 | 25,766 | 62.97% | 65.33% | **51.12%** | **-18.8%** |
| **Ramadan ↔ Regular Transition** | 17,280 | 23,373 | 111.86% | 100.30% | **55.95%** | **-50.0%** |

- **Key Finding**: Seasonal Naive breaks down severely during calendar regime shifts (`111.86%` WAPE when Ramadan ends) and misses Sale/Rain demand surges. LightGBM cuts regime-transition error in half (`-50.0%`).

---

## Task 4: COD Failed-Delivery Risk, SHAP & Action Policy (`src/raftar/ml/cod_risk.py`)

Trained on imbalanced COD checkouts (`6.29%` test refusal rate, `scale_pos_weight = 14.34`, `108` trees early-stopped strictly on validation `average_precision` via `first_metric_only=True`) with **Isotonic Regression probability calibration** on the validation split:
- **Imbalance-Weighted LightGBM PR-AUC**: **`0.1191`** — beats Unweighted LightGBM (`0.1182`) and captures **92.0% of the theoretical pre-dispatch Bayes-optimal ceiling (`0.1240` PR-AUC)** achievable under the stochastic Bernoulli refusal DGP (vs `0.0629` random baseline).
- **Reading this honestly**: the absolute signal is weak. Refusals in this data are mostly chance, so even a perfect pre-dispatch model reaches only `0.124`, and on real data the ceiling is unknown. Class weighting barely changes ranking quality (`0.1182` → `0.1191`); what it changes is the scale of the scores, which is why `F1 @ 0.50` moves off zero. The model is useful as a ranking of which COD orders to confirm first, not as a yes/no refusal predictor.
- **Threshold Sensitivity (`F1 @ 0.50`)**: Unweighted LightGBM collapses to **`F1 = 0.0000`** (predicts zero refusals at standard threshold), whereas `scale_pos_weight = 14.34` lifts **`F1 = 0.1798`**.
- **Recall @ Top 10% Riskiest COD Orders**: **`23.00%`** (**`2.30x` Lift**)
- **Top SHAP Risk Drivers (`TreeExplainer`)**:
  1. `hex_hist_cod_refusal_rate` (`0.2746` mean |SHAP|) — local cash-refusal propensity
  2. `is_messy_address` & `address_confidence` (`0.2785` combined) — messy/unverified customer address pins
  3. `order_value_pkr` & `is_high_value_cod` (`0.0823` combined) — high-ticket cash exposure (`> PKR 4,500`)
  4. `area_name` (`0.0616`), `is_late_night` (`0.0341`) & `is_rain` (`0.0224`)
  5. `eta_uncertainty_mins`, `pred_delay_p90_mins` & `pred_delay_p50_mins` (`0.0442` combined) — predicted tail delay & spread

### Actionable Risk Tiers (Unseen Test Week — `46,654` Sampled COD Orders)

| Risk Tier | Cutoff | Recommended Operational Action | Orders | Mean Pred Risk | Actual Refusal Rate | Share of All Refusals | Est. Protected GMV / Week (Sample) |
| :--- | :---: | :--- | ---: | :---: | :---: | :---: | ---: |
| **CRITICAL** | `P >= 17%` | Require Partial/Full Digital Prepayment or Call-Center Verification | 1,181 | 19.30% | **19.39%** | 7.80% | PKR 590,914 |
| **HIGH** | `11%–17%` | Offer PKR 100 Instant Prepayment Discount or Better Off-Peak Slot | 3,998 | 13.63% | **12.81%** | 17.44% | PKR 554,592 |
| **MEDIUM** | `6%–11%` | Automated WhatsApp OTP Confirmation + Live GPS Pin Check | 14,697 | 7.74% | **7.72%** | 38.64% | PKR 703,259 |
| **LOW** | `P < 6%` | Standard Frictionless COD Dispatch | 26,778 | 3.77% | **3.96%** | 36.12% | PKR 0 |

*(Scaled from the test week (PKR `1.85M`) to 100% citywide volume (÷ the `35%` training sample), these tiered interventions are estimated to avoid **~PKR 5.3M/week** of refused order value while keeping `57.4%` of COD checkouts completely frictionless.)*

**Limits of this estimate**: the per-tier prevention rates (`65%` Critical, `42%` High, `22%` Medium) are assumptions, not measured outcomes. Refused order value is not money lost, since the parcel returns to stock; the real loss is the wasted trip, return handling and margin. Intervention costs are not netted out: the PKR `100` prepayment discount alone could cost up to ~PKR `1.1M/week` if every High-tier customer took it, and extra confirmation steps may lose some sales. Treat PKR 5.3M as an upper bound to be checked with an A/B test.

---

## Task 5: Prep-Time Model & Just-in-Time Rider Dispatch (`src/raftar/ml/prep_time.py`)

Predicted dark-store/restaurant preparation time (`prep_wait_mins`) using real-time hub queue depth (`hub_orders_hour`, `hub_load_ratio`), basket size, Ramadan pre-Iftar wave, rain, and sale flags:
- **Prep-Time Accuracy**: MAE improved by **37.66%** (`2.379 min` Hub Median Baseline → **`1.483 min`** LightGBM).
- **Dispatch Policy Simulation (`25,000` daily orders — Honest Baseline Attribution)**:
  - **Policy A — Naive Immediate Dispatch (0-hold legacy)**: Rider arrives early and waits idle **`7.64 min/order`** (`0.00 min` food shelf-wait).
  - **Policy B — Simple Static Hub-Median Hold**: Cuts rider wait to **`2.64 min/order`** (`0.17 min` food shelf-wait) — capturing the easy `5.00 min/order` static offset.
  - **Policy C — LightGBM Just-in-Time (`P38` quantile - `1.0m` safety buffer)**: Cuts rider counter wait further to **`2.00 min/order`** while reducing food shelf-wait by **3.4x** (`0.17m` → **`0.05 min` / `3 seconds`**):
    - **Incremental ML Gain vs. Simple Static Hold (`Policy B → C`)**: Saves **`0.64 min/order` (`-24.3%` rider wait)** = **`267.7` fleet-hours/day (`33.5` FTE riders unlocked strictly by dynamic ML queue prediction)**.
    - **Total Gain vs. Legacy Immediate Dispatch (`Policy A → C`)**: Saves **`5.64 min/order` (`-73.8%`)** = **`2,348.3` fleet-hours/day (`293.5` FTE rider-equivalents)**. This compares against a naive baseline: `5.00` of the `5.64 min` come from any fixed hold (Policy B), so only the B → C line above is attributable to ML.
    - **On FTEs**: both FTE figures are saved idle minutes divided by 8-hour shifts. They are an upper bound on staffing impact, since a few minutes saved per order do not free whole riders one-for-one.
