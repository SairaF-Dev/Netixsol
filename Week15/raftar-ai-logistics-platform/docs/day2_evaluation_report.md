# Day 2 Model Evaluation Report — RaftarExpress AI Last-Mile Logistics Platform

## Executive Summary
Customers forgive a 40-minute delivery when promised **`"35–45 min"`**, but churn and refuse Cash-on-Delivery (COD) parcels when **`"15 min"`** turns into 50. Building directly on our Day 1 PostGIS geospatial database (`1,482,411` orders, `800` riders, `15` hubs) and live OSRM routing engine, Day 2 delivers the **four predictive ML pillars** (`src/raftar/ml/`) that power customer promises, proactive fleet staging, COD loss prevention, and rider dispatch timing.

### Zero-Leakage Protocol
- **Strict Chronological Split**: Models train strictly on earlier dates (`Days 1–46`: `396,544` sampled orders), calibrate early-stopping / conformal / isotonic layers on `Days 47–53` (`61,010` orders), and report all final metrics on unseen future `Days 54–60` (`61,297` orders).
- **Causal Upstream Chaining**: Ex-post realized `prep_wait_mins` and `traffic_multiplier` are never leaked into pre-dispatch models. Instead, **Task 5's Prep-Time Model** predicts `pred_prep_mins` out-of-fold, feeding **Tasks 1 & 2 (Point & Quantile ETA)**, whose `P50 / P90` predictions feed **Task 4 (COD Refusal Risk)**.

---

## Task 1: Point ETA Benchmark (`src/raftar/ml/eta_models.py`)

Evaluated across `61,297` unseen test-week deliveries using route topology (`road_distance_km`, `circuity_ratio`, `osrm_base_mins`, `address_confidence`), cyclical time & Ramadan flags, weather, historical corridor traffic index, predicted prep time, lagged rider speed/late history, and multi-drop `stops_before`:

| Model | MAE (mins) | RMSE (mins) | Median AE (mins) | % Within ±5 min | % Within ±3 min | Messy Addr MAE | Multi-Stop MAE |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Legacy_StraightLine` (Day 1) | 3.459 | 4.580 | 2.600 | 76.37% | 56.14% | 3.943 | 3.652 |
| `OSRM_Baseline` (Road + Static Prep) | 2.974 | 3.899 | 2.400 | 83.99% | 60.44% | 3.293 | 3.120 |
| `Linear_Regression` (`Ridge`) | 1.964 | 2.542 | 1.609 | 94.96% | 79.42% | 2.034 | 1.974 |
| `LightGBM` | 1.684 | 2.228 | **1.344** | 96.51% | 85.91% | 1.684 | 1.701 |
| **`XGBoost` (`hist`)** | **1.682** | **2.208** | 1.371 | **96.73%** | **86.31%** | **1.680** | **1.697** |

- **Key Finding**: Gradient-boosted trees (`XGBoost` & `LightGBM`) cut MAE by **43.4%** vs. the static OSRM baseline (`2.97m` → `1.68m`) and lift **% within ±5 minutes from `83.99%` to `96.73%`**, eliminating severe underestimation on low-confidence addresses (`3.94m` → `1.68m`).

---

## Task 2: Probabilistic ETA, Calibration & Live Updates (`src/raftar/ml/eta_quantile.py`)

Trained **LightGBM Quantile Regressors** (`P10`, `P50`, `P90`) with **Conformalized Validation Calibration** and strict monotonicity ($P10 \le P50 \le P90$):

| Test Subgroup | Orders | Empirical P10 (Target 10%) | Empirical P50 (Target 50%) | Empirical P90 (Target 90%) | Mean `P50–P90` Buffer |
| :--- | ---: | :---: | :---: | :---: | :---: |
| **Overall Test Set** | 61,297 | 12.88% | **52.23%** | **90.60%** | 3.28 min |
| Sale Surge Days | 12,682 | 23.63% | 60.56% | 92.67% | 3.29 min |
| Messy Addresses (`conf < 0.50`) | 10,756 | 12.30% | **50.95%** | **90.12%** | 3.27 min |

- **Customer Range Promises**: Formats `(P50, P90)` into clean banners (e.g., `"13–18 min"` in Gulberg III where actual was `16.0m`; `"16–21 min"` in Cantt where actual was `18.2m`), ensuring **90.6%** of orders arrive at or before the upper bound.
- **Stateful Live ETA Tracker (`LiveETATracker`)**: Progressively collapses remaining uncertainty across `1_ORDER_PLACED` → `2_PREP_READY_RIDER_PICKUP` → `3_EN_ROUTE_HALFWAY` → `4_ARRIVING_AT_STREET` (adapting doorstep search buffer based on `address_confidence`).

---

## Task 3: 24-Hour H3 Hexagon Demand Forecasting (`src/raftar/ml/demand_forecast.py`)

Evaluated walk-forward 24-hour ahead forecasts across all **`724` active H3 Res-8 hexagons** (`397,440` hex-hours, `556,843` orders) using strictly $\ge 24\text{h}$ causal lags (`lag_24h`, `lag_48h`, `lag_72h`, `lag_168h`), H3 1-ring spatial neighbor lags, and historical hex-regime-hour priors with a **LightGBM Tweedie (`p=1.25`)** forecaster:

| Operational Regime | Hex-Hours | Actual Orders | Seasonal Naive (24h) WAPE | Weekly Naive (168h) WAPE | LightGBM 24h WAPE | Relative WAPE Reduction |
| :--- | ---: | ---: | :---: | :---: | :---: | :---: |
| **Overall (All Test Folds)** | 397,440 | 556,843 | 71.09% | 80.54% | **55.19%** | **-22.4%** |
| Regular Days | 172,800 | 243,586 | 72.92% | 92.73% | **54.57%** | **-25.2%** |
| Ramadan Days (Sehri & Pre-Iftar) | 224,640 | 313,257 | 69.68% | 71.05% | **55.67%** | **-20.1%** |
| Sale Surge Days | 34,560 | 68,377 | 60.59% | 75.51% | **46.99%** | **-22.4%** |
| Rainy Storm Hours | 8,640 | 18,828 | 58.59% | 64.05% | **47.44%** | **-19.0%** |
| **Ramadan ↔ Regular Transition** | 17,280 | 22,165 | 108.21% | 102.58% | **57.47%** | **-46.9%** |

- **Key Finding**: Seasonal Naive breaks down severely during calendar regime shifts (`108.21%` WAPE when Ramadan ends) and misses Sale/Rain demand surges. LightGBM cuts regime-transition error nearly in half (`-46.9%`).

---

## Task 4: COD Failed-Delivery Risk, SHAP & Action Policy (`src/raftar/ml/cod_risk.py`)

Trained on imbalanced COD checkouts (`~5.9%` test refusal rate, `scale_pos_weight = 14.12`) with **Isotonic Regression probability calibration** on the validation split:
- **PR-AUC**: **`0.1045`** (approaching the pre-dispatch Bayes-optimal ceiling for stochastic Bernoulli cash refusals vs `0.059` random baseline)
- **Recall @ Top 10% Riskiest COD Orders**: **`22.72%`** (**`2.27x` Lift**)
- **Top SHAP Risk Drivers (`TreeExplainer`)**:
  1. `hex_hist_cod_refusal_rate` (`0.0500` mean |SHAP|) — local cash-refusal propensity
  2. `address_confidence` (`0.0447`) — messy/unverified customer address pins
  3. `order_value_pkr` & `is_high_value_cod` (`0.0122` combined) — high-ticket cash exposure (`> PKR 4,500`)
  4. `is_late_night` (`0.0046`) & `is_rain` (`0.0038`)
  5. `pred_delay_p90_mins` & `eta_uncertainty_mins` (`0.0071` combined) — predicted tail delay over promised ETA

### Actionable Risk Tiers (Unseen Test Week — `45,000` Sampled COD Orders)

| Risk Tier | Cutoff | Recommended Operational Action | Orders | Mean Pred Risk | Actual Refusal Rate | Share of All Refusals | Est. Protected GMV / Week (Sample) |
| :--- | :---: | :--- | ---: | :---: | :---: | :---: | ---: |
| **CRITICAL** | `P >= 17%` | Require Partial/Full Digital Prepayment or Call-Center Verification | 1,028 | 18.62% | **17.61%** | 6.75% | PKR 502,130 |
| **HIGH** | `11%–17%` | Offer PKR 100 Instant Prepayment Discount or Better Off-Peak Slot | 5,238 | 12.19% | **12.12%** | 23.69% | PKR 692,118 |
| **MEDIUM** | `6%–11%` | Automated WhatsApp OTP Confirmation + Live GPS Pin Check | 16,479 | 6.98% | **6.36%** | 39.10% | PKR 635,224 |
| **LOW** | `P < 6%` | Standard Frictionless COD Dispatch | 22,255 | 3.86% | **3.67%** | 30.45% | PKR 0 |

*(At 100% citywide volume of ~25,000 orders/day, these tiered interventions protect **~PKR 5.2M/week** in refused GMV while keeping `49.5%` of COD checkouts completely frictionless.)*

---

## Task 5: Prep-Time Model & Just-in-Time Rider Dispatch (`src/raftar/ml/prep_time.py`)

Predicted dark-store/restaurant preparation time (`prep_wait_mins`) using real-time hub queue depth (`hub_orders_hour`, `hub_load_ratio`), basket size, Ramadan pre-Iftar wave, and sale flags:
- **Prep-Time Accuracy**: MAE improved by **35.02%** (`2.336 min` Hub Median Baseline → **`1.518 min`** LightGBM).
- **Dispatch Policy Simulation (`25,000` daily orders)**:
  - **Naive Immediate Dispatch**: Rider arrives early and waits idle **`7.48 min/order`** at the counter.
  - **Static Median Hold**: Cuts rider wait to **`2.49 min/order`**.
  - **LightGBM Just-in-Time (`P38` quantile - `1.0m` safety buffer)**: Cuts rider counter wait to **`1.83 min/order`** — **saving `5.65 minutes per order` (`-75.5%`)**, unlocking **`2,353.6` active fleet-hours/day** (`~294` FTE rider-equivalents) while keeping average food shelf-wait at just **`0.10 min` (`6 seconds`)**!
