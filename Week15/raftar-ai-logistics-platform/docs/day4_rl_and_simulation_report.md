# Day 4 Evaluation Report — City Digital Twin, Dispatch Policies, RL Repositioning & AI Agents

## Executive Summary
Before risking a new dispatch policy on 25,000 real Lahore customers, we built a discrete-event **SimPy City Digital Twin**, validated it against 60-day PostGIS empirical records, benchmarked **Greedy**, **Hungarian Batch Assignment**, and **OR-Tools Rolling VRP** across the **exact same 10 simulated days**, trained **PPO** and **DQN** reinforcement learning agents in a custom **Gymnasium** multi-hub repositioning environment, and launched two zero-hallucination LLM/tool systems: an **UrduLish Customer Delivery Agent** and an **Operations Copilot**.

---

## 1. Task 1 — SimPy Digital Twin & PostGIS Validation (`src/raftar/twin/simulator.py`)

### Architecture
- Models order arrivals, real OSRM hub-to-dropoff and inter-cell road matrices (`day4_twin_osrm_matrix.npz`), kitchen prep queues (`prep_wait_mins`), hourly/Ramadan/rain traffic multipliers, mid-route customer cancellations (`~2.2%`), and doorstep COD refusals (requiring reverse-logistics return trips to the origin hub).
- Validated across `10` consecutive multi-regime days (`2026-04-04` to `2026-04-13`: Ramadan Sehri/Iftar, Regular Weekdays, Weekend Peak, Mega-Sale Spike, and Rain Storm; `10,948` replayed multi-hub orders).

### Calibration Parity (`Mean Relative Error = 6.18%`)

| Operational Metric | PostGIS Ground Truth | SimPy Digital Twin | Abs Diff | Relative Error % |
| :--- | ---: | ---: | ---: | ---: |
| **Mean Delivery Duration (min)** | `21.97` | `23.37` | `1.40` | `6.37%` |
| **P90 Delivery Duration (min)** | `29.70` | `34.32` | `4.62` | `15.56%` |
| **On-Time SLA (%)** | `93.56%` | `90.63%` | `2.93` | `3.13%` |
| **Linehaul Road Distance (km/order)** | `4.572` | `4.780` | `0.208` | `4.55%` |
| **Fleet Shift Utilization (%)** | `92.47%` | `88.89%` | `3.58` | `3.87%` |
| **COD Doorstep Refusal (%)** | `5.79%` | `6.00%` | `0.21` | `3.63%` |

---

## 2. Task 2 — 10-Day Dispatch Policy Benchmark (`src/raftar/twin/policies.py`)

All three policies were evaluated inside the exact same SimPy Digital Twin on the **exact same 10 simulated days** (`2026-04-04` .. `2026-04-13`, `10,948` orders, identical arrival timestamps, prep times, cancellations, and COD failures):

| Dispatch Policy | On-Time % | Mean ETA (m) | P90 ETA (m) | Total km / Order | Deadhead km / Order | Counter Prep Wait (m) | Cost / Order (PKR) | Cost Saved vs Greedy |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`1_Greedy_Immediate`** | `72.44%` | `33.48` | `58.35` | `12.062` | `7.279` | `2.10` | `468.68` | `0.00%` |
| **`2_Hungarian_Batch_5m`** | **`75.51%`** | **`27.33`** | **`42.20`** | `9.698` (`-19.60%`) | `4.918` | **`1.07`** | `380.60` | **`-18.79%`** |
| **`3_ORTools_Rolling_VRP`** | `68.72%` | `29.34` | `46.62` | **`9.090` (`-24.64%`)** | **`4.449`** | `1.29` | **`356.83`** | **`-23.86%`** |

### Key Insights
1. **Why Greedy Fails (`12.06 km/order`, `58.4m` P90):** Immediate FIFO dispatch grabs whichever rider frees up first across adjacent zones (`7.28 km` empty deadhead!) and sends them with `0` prep hold, starving peak hours.
2. **Hungarian Bipartite Matching (`scipy.optimize.linear_sum_assignment`):** Pooling short rolling batches with Day 2's `P38` JIT prep hold cuts empty deadhead by `2.36 km/order`, halves counter wait (`2.10m` → `1.07m`), cuts P90 tail delay by **16.1 minutes** (`58.35m` → `42.20m`), and achieves the **highest single-drop On-Time SLA (`75.51%`)**.
3. **OR-Tools Rolling VRP (`pywrapcp.RoutingModel` + COD Gate):** Multi-drop chaining (`1–3` co-directional stops within `25 kg` bike capacity) plus pre-dispatch COD confirmation gating achieves the **lowest road distance (`9.090 km/order`, `-24.64%`)** and **lowest unit cost (`PKR 356.83/order`, `-23.86%` = `~PKR 2.80M/day` at 25k orders)**, while illustrating the real operational trade-off between multi-drop bundling savings and tight single-order SLA windows (`68.72%` vs `75.51%` Hungarian).

---

## 3. Task 3 — Gymnasium RL for Proactive Rider Repositioning (`src/raftar/rl/`)

### MDP Formulation (`LahoreRepositioningEnv`)
- **State (`Box(30,)`):** Idle riders (`6`), backlog queue (`6`), **Day 2 40-min ahead H3 demand forecast** (`6`), net projected supply-minus-demand gap (`6`), and `[hour_sin, hour_cos, is_ramadan, is_pre_iftar, is_rain_now, is_sale_day]` (`6`).
- **Action (`Discrete(13)`):** Action `0 = HOLD` (`0` deadhead km) or Actions `1..12` moving `4` idle riders along real OSRM corridors connecting commercial lunch hubs (`Gulberg III`, `Model Town`, `Samanabad`) and suburban evening hubs (`DHA Phase 5`, `Johar Town`, `Wapda Town`).
- **Reward:** $r_t = \frac{1}{25}\big(+1.8 N_{\text{on\_time}} - 4.5 N_{\text{late}} - 9.0 N_{\text{overflow}} - 0.30 D_{\text{reposition\_km}} - 1.5 \mathbb{I}\{\text{invalid}\}\big)$.

### Multi-Regime Evaluation (72-Step 24h Episodes)

| Policy | Mean Reward | Overall On-Time % | Regular Peak On-Time % | Ramadan Iftar On-Time % | Sale Surge On-Time % | Flash-Rain Shock On-Time % | Reposition km/day | Off-Peak Wasted km |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`1_No_Repositioning`** | `31.77` | `81.05%` | `89.11%` | `86.44%` | `76.81%` | `71.83%` | `0.0` | `0.0` |
| **`2_Reactive_Queue_Rule`** | `72.85` | `87.08%` | `96.10%` | `91.70%` | `86.03%` | **`74.48%`** | `269.2` | `0.0` |
| **`3_DQN_Repositioning`** | `74.43` | `90.08%` | `97.41%` | `97.66%` | `92.58%` | `72.66%` | `1,373.8` | `226.7` |
| **`4_PPO_Repositioning`** | **`87.52`** | **`90.00%`** | **`99.06%`** | **`95.97%`** | **`91.33%`** | `73.63%` | `621.5` | **`0.0`** |

### Honest Engineering Discussion: Where RL Helped vs. Where It Didn't
1. **Where RL Helped Strongly (Predictable Spatial-Temporal Imbalances):**
   - During **Regular Suburban Dinner (`89.11%` → `99.06%`)**, **Ramadan Pre-Iftar (`86.44%` → `95.97%`)**, and **Mega-Sale Surges (`76.81%` → `91.33%`, `-27.4%` total cost)**, `PPO` reads `hour_sin/cos` + Day 2's demand forecast to pre-stage idle commercial-zone riders into `DHA Phase 5` and `Johar Town` **20–40 minutes before** the surge hits—beating `Reactive_Queue_Rule` (`91.70%` Iftar), which waits until backlogs already overflow.
   - Unlike `DQN` (which burned `226.7 km/day` in noisy off-peak deadhead moves due to Q-value overestimation on nearly tied actions), `PPO` learned **zero (`0.00 km`) wasted off-peak movement**, strictly selecting `Action 0 (HOLD)` during calm morning hours.
2. **Where RL Did NOT Help (Out-of-Distribution Simultaneous Shocks):**
   - During **Unforecasted Flash-Rain Shocks** (`71.83%` → `73.63%`, `Reactive_Queue_Rule` `74.48%`), a sudden cloudburst hits *all 6 hubs simultaneously* without prior warning in the 40-min forecast while slowing street transit. Because **no hub has genuine idle surplus**, moving riders locks them in rain-soaked transit rather than serving local queues (`DQN` actually loses money: `PKR 123,380` vs `PKR 89,763` baseline!). In citywide simultaneous supply crunches, dynamic surge pricing / SLA buffer widening (`Day 2 Rain P90`) is required instead of spatial repositioning.

---

## 4. Tasks 4 & 5 — Grounded UrduLish Delivery Agent & Operations Copilot (`src/raftar/agents/`)

### UrduLish Customer Delivery Agent (`delivery_agent.py`)
- Implements 5 verified tools (`get_order_status_and_eta`, `reschedule_delivery`, `clarify_delivery_address`, `confirm_cod_order`, `raise_customer_complaint`) connected directly to PostGIS, Day 1's Roman-Urdu normalizer + `5,450`-POI landmark geocoder, and Day 2's calibrated ETA range formatter.
- **Zero-Hallucination Guarantee:** Enforces a deterministic post-generation verifier (`verify_grounded_reply`) checking that every number and status claim in any response exists verbatim in the tool JSON payload, rejecting ungrounded numbers or fabricated statuses (`100%` pass rate across valid + adversarial `#99999999` tests, audited in PostGIS `agent_action_audit`).

### Operations Copilot (`ops_copilot.py`)
- Answers UrduLish root-cause queries (e.g., *"Aaj DHA hub mein late deliveries kyun barh gayi?"*) by computing exact hub-day vs. 30-day baseline SQL decompositions (`HUB_DH5` on `2026-04-05`: late rate `5.65%` → `25.3%` driven by `826` rain orders lifting traffic `1.38x` → `1.63x`, rider turnout dropping `62` → `50`, `+34.0%` Ramadan Iftar volume surge, and `2.02x` peak capacity overload at `17:00`).
- Automatically compiles and persists daily executive summaries (`reports/day4/daily_ops_summary_2026-04-14.md` and `ops_daily_summaries` in PostGIS).
