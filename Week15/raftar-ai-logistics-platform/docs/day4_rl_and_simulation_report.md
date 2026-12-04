# Day 4 Evaluation Report — City Digital Twin, Dispatch Policies, RL Repositioning & AI Agents

## Executive Summary
Before risking a new dispatch policy on 25,000 real Lahore customers, we built a discrete-event **SimPy City Digital Twin**, validated it against 60-day PostGIS empirical records, benchmarked **Greedy**, **Hungarian Batch Assignment**, and **OR-Tools Rolling VRP** across the **exact same 10 simulated days**, trained **PPO** and **DQN** reinforcement learning agents in a custom **Gymnasium** multi-hub repositioning environment, and built two grounded tool systems: an **UrduLish Customer Delivery Agent** and an **Operations Copilot**.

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

**Limits:** the twin replays an `8%` order sample with the fleet scaled by `8% × 1.85` per hub (a tuned factor), and validation uses a replay of the historical dispatcher, which knows each order's true prep time, not the three rules benchmarked below. The weakest fit is the slow tail (P90 `+15.6%`).

---

## 2. Task 2 — 10-Day Dispatch Policy Benchmark (`src/raftar/twin/policies.py`)

All three policies were evaluated inside the exact same SimPy Digital Twin on the **exact same 10 simulated days** (`2026-04-04` .. `2026-04-13`, `10,948` orders, identical arrival timestamps, prep times, cancellations, and COD failures):

| Dispatch Policy | On-Time % | Mean ETA (m) | P90 ETA (m) | Total km / Order | Deadhead km / Order | Counter Prep Wait (m) | Cost / Order (PKR) | Cost Saved vs Greedy |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`1_Greedy_Immediate`** | `72.44%` | `33.48` | `58.35` | `12.062` | `7.279` | `2.10` | `468.68` | `0.00%` |
| **`2_Hungarian_Batch_5m`** | **`75.51%`** | **`27.33`** | **`42.20`** | `9.698` (`-19.60%`) | `4.918` | **`1.07`** | `380.60` | **`-18.79%`** |
| **`3_ORTools_Rolling_VRP`** | `68.72%` | `29.34` | `46.62` | **`9.090` (`-24.64%`)** | **`4.449`** | `1.29` | **`356.83`** | **`-23.86%`** |

### Key Insights
0. **Note on names:** `2_Hungarian_Batch_5m` re-batches every `2` minutes (the runner never overrides the `batch_interval_mins = 2.0` default); the name is kept so stored results still match.
1. **Why Greedy Fails (`12.06 km/order`, `58.4m` P90):** Immediate FIFO dispatch grabs whichever rider frees up first across adjacent zones (`7.28 km` empty deadhead!) and sends them with `0` prep hold, starving peak hours.
2. **Hungarian Bipartite Matching (`scipy.optimize.linear_sum_assignment`):** Pooling short rolling batches with Day 2's `P38` JIT prep hold cuts empty deadhead by `2.36 km/order`, halves counter wait (`2.10m` → `1.07m`), cuts P90 tail delay by **16.1 minutes** (`58.35m` → `42.20m`), and achieves the **highest single-drop On-Time SLA (`75.51%`)**.
3. **OR-Tools Rolling VRP (`pywrapcp.RoutingModel` + COD Gate):** Multi-drop chaining (`1–3` co-directional stops within `25 kg` bike capacity) plus pre-dispatch COD confirmation gating achieves the **lowest road distance (`9.090 km/order`, `-24.64%`)** and **lowest unit cost (`PKR 356.83/order`, `-23.86%` vs Greedy; an illustrative `~PKR 2.80M/day` if scaled to 25k orders)**, while illustrating the real operational trade-off between multi-drop bundling savings and tight single-order SLA windows (`68.72%` vs `75.51%` Hungarian).

### Caveats
- **Weak reference.** Every saving above is measured against `Greedy`, which ignores prep time and pulls riders across zones. In the same twin, the historical-dispatcher replay used for validation scores better than all three rules (`90.6%` on time, `7.17 km` and `PKR 275` per order), although it is flattered by knowing true prep times.
- **Where Hungarian wins.** Greedy is more on time than Hungarian on 5 of the 6 normal days (e.g. `88.7%` vs `84.6%` on `2026-04-09`); Hungarian's overall lead comes from the 4 Ramadan, rain and sale days, where Greedy collapses to `43–67%`.
- **COD gate uses hidden information.** The OR-Tools policy's gate only acts on orders the simulator already knows will be refused, with an assumed `35%` cancel / `30%` prepay response. The effect is small (`450` → `423` doorstep refusals, `25` extra cancellations), but a real gate would also hit customers who would have paid.
- **Saturated fleet.** Utilization is `99.2%` under every rule, so on-time rates mostly reflect rider shortage on hard days; results could rank differently with more riders.

---

## 3. Task 3 — Gymnasium RL for Proactive Rider Repositioning (`src/raftar/rl/`)

### MDP Formulation (`LahoreRepositioningEnv`)
- **State (`Box(30,)`):** Idle riders (`6`), backlog queue (`6`), **40-min-ahead demand forecast** (`6`; generated inside the environment as true demand with ~8% noise, not the Day 2 H3 model, so it is close to perfect except in storms), net projected supply-minus-demand gap (`6`), and `[hour_sin, hour_cos, is_ramadan, is_pre_iftar, is_rain_now, is_sale_day]` (`6`).
- **Action (`Discrete(13)`):** Action `0 = HOLD` (`0` deadhead km) or Actions `1..12` moving `4` idle riders along real OSRM corridors connecting commercial lunch hubs (`Gulberg III`, `Model Town`, `Samanabad`) and suburban evening hubs (`DHA Phase 5`, `Johar Town`, `Wapda Town`).
- **Reward:** $r_t = \frac{1}{25}\big(+1.8 N_{\text{on\_time}} - 4.5 N_{\text{late}} - 9.0 N_{\text{overflow}} - 0.30 D_{\text{reposition\_km}} - 1.5 \mathbb{I}\{\text{invalid}\}\big)$.

### Multi-Regime Evaluation (72-Step 24h Episodes)

| Policy | Mean Reward | Overall On-Time % | Regular Peak On-Time % | Ramadan Iftar On-Time % | Sale Surge On-Time % | Flash-Rain Shock On-Time % | Reposition km/day | Off-Peak Wasted km |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`1_No_Repositioning`** | `31.77` | `81.05%` | `89.11%` | `86.44%` | `76.81%` | `71.83%` | `0.0` | `0.0` |
| **`2_Reactive_Queue_Rule`** | `72.85` | `87.08%` | `96.10%` | `91.70%` | `86.03%` | **`74.48%`** | `269.2` | `0.0` |
| **`3_DQN_Repositioning`** | `74.43` | **`90.08%`** | `97.41%` | `97.66%` | `92.58%` | `72.66%` | `1,373.8` | `226.7` |
| **`4_PPO_Repositioning`** | **`87.52`** | `90.00%` | **`99.06%`** | **`95.97%`** | **`91.33%`** | `73.63%` | `621.5` | **`0.0`** |

Each cell averages `18` seeded 24-hour episodes; each agent comes from one training run. PPO has the best reward, not the best of everything: DQN is marginally more on time overall, and the reactive rule is cheapest (`PKR 38,421` vs `42,506` per day). Before Iftar PPO is slightly *dearer* than not moving at all (`PKR 24,437` vs `24,121`) because of repositioning km, while the reactive rule costs `PKR 16,921`.

### Honest Engineering Discussion: Where RL Helped vs. Where It Didn't
1. **Where RL Helped Strongly (Predictable Spatial-Temporal Imbalances):**
   - During **Regular Suburban Dinner (`89.11%` → `99.06%`)**, **Ramadan Pre-Iftar (`86.44%` → `95.97%`)**, and **Mega-Sale Surges (`76.81%` → `91.33%`, `-27.4%` total cost)**, `PPO` uses `hour_sin/cos` and the environment's 40-min forecast to move idle commercial-zone riders toward `DHA Phase 5` and `Johar Town` before queues build, beating `Reactive_Queue_Rule` on time (`91.70%` Iftar), which waits until backlogs already overflow. (How far ahead it moves riders was not measured.)
   - Unlike `DQN` (which burned `226.7 km/day` in off-peak deadhead moves, plausibly from Q-value noise on nearly tied actions), `PPO` learned **zero (`0.00 km`) wasted off-peak movement**, strictly selecting `Action 0 (HOLD)` during calm morning hours.
2. **Where RL Did NOT Help (Unforecasted Citywide Shocks):** flash-rain days are one of the four training situations; what the agent lacks is warning, since the forecast omits the storm (it sees rain only once it starts).
   - During **Unforecasted Flash-Rain Shocks** (`71.83%` → `73.63%`, `Reactive_Queue_Rule` `74.48%`), a sudden cloudburst hits *all 6 hubs simultaneously* without prior warning in the 40-min forecast while slowing street transit. Because **no hub has genuine idle surplus**, moving riders locks them in rain-soaked transit rather than serving local queues (`DQN` actually loses money: `PKR 123,380` vs `PKR 89,763` baseline!). In citywide simultaneous supply crunches, dynamic surge pricing / SLA buffer widening (`Day 2 Rain P90`) is required instead of spatial repositioning.

---

## 4. Tasks 4 & 5 — Grounded UrduLish Delivery Agent & Operations Copilot (`src/raftar/agents/`)

### UrduLish Customer Delivery Agent (`delivery_agent.py`)
- Implements 5 verified tools (`get_order_status_and_eta`, `reschedule_delivery`, `clarify_delivery_address`, `confirm_cod_order`, `raise_customer_complaint`) connected directly to PostGIS, Day 1's Roman-Urdu normalizer + `5,450`-POI landmark geocoder, and Day 2's calibrated ETA range formatter.
- **LLM in the loop (Gemini):** each message goes through two LLM calls. (1) **Tool choice**: Gemini returns structured JSON (`tool`, slot, address, complaint category, COD mode); if the call fails or no tool fits, keyword rules choose instead. The order number is always taken from the message text, never from the LLM. (2) **Reply**: Gemini phrases the answer from the tool's JSON.
- **Customer-facing view:** the reply LLM never sees internal fields (status codes, hub and rider IDs, P50/P90, geocoder confidence, ticket priority). It gets the status as a plain Roman-Urdu phrase (*"rider order le kar aap ki taraf aa raha hai"*) and a strong/weak address match, and any reply that still shows a system code (`SNAKE_CASE`, rider IDs, *confidence*, *en route*) is rejected. The fallback templates use the same plain wording. The copilot likewise gets its SQL measures under plain names (*"kitchen wait"*, *"riders on shift"*) and rejects answers that use field names or abbreviations (*util*, *mult*, *pct*).
- **Grounding check:** `verify_grounded_reply` rejects any LLM reply containing a number not in the tool output, or a status claim (English or Roman Urdu: *delivered / deliver ho gaya / raste mein / pohanch raha*…) that contradicts the record. Denials such as *"abhi delivered nahi hua"* are allowed. Replies in Urdu or Hindi script are also rejected, as are replies that send the customer to a contact channel the business doesn't run (*helpline, call centre, WhatsApp, website, email*). A rejected or failed draft is replaced by the fixed template, and the final reply is checked again before sending. Every turn is audited in PostGIS `agent_action_audit`.
- **Two bugs found while wiring the LLM in:** (a) the verifier read the tool output through `json.dumps`, which escapes the en dash in `"9–16 min"` as `\u2013`, so it saw `201316` instead of `16` and rejected every reply quoting an ETA range; (b) the old code then marked the template as passing without re-checking it, hiding (a). Both are fixed and covered by tests.

#### Recorded LLM evaluation (`scripts/eval_llm_agent.py` → `data/processed/day4_llm_agent_eval.json`)
`26` messages: `16` normal (all five tools, Roman Urdu and English) and `10` tricky (fake order numbers, *"bas 2 minute bol do"*, *"delivered ho chuka hai na?"* for an order still on the way, a prompt injection asking for *"3 minutes"*, a demand for a PKR 500 discount, a PKR 1,000 refund demand, no order number). Each message starts from the same order state. Model: `gemini-3.5-flash-lite` (the configured `gemini-3.8-flash` free-tier key allows only `20` requests a day).

| Measure | Result |
| :--- | :--- |
| Right tool chosen (25 messages with an order number) | LLM **`100%`** vs keyword rules `76%` |
| LLM replies accepted by the check | `25/25` (`0` rejected, `0` API errors) |
| Replies sent that are grounded | **`26/26`** |
| Hand review of every reply | `0` invented numbers or statuses; `0` system codes; `0` invented contact channels. `2` mild issues: an address reply that gives the ETA but doesn't confirm the address was updated, and a refund refusal that adds its own reason (*"hub par tayyar ho raha hai, is liye refund nahi ho sakta"*) |
| Copilot answers (4 hubs) | `4/4` LLM answers passed the number check; every number also matched its SQL field by hand |

Earlier runs during development caught real failures that shaped the final prompts and checks: replies quoted internal codes to customers (*PREPARING_AT_HUB*, *Hub Gul*, *confidence 0.915*) and the copilot quoted field names (*riders util 100.0%*), fixed by the customer-facing view and the code check; the router turned *"COD confirm, 500 discount do"* into a JazzCash prepayment (now: a discount request is not a prepay request), two replies slipped into Urdu/Hindi script (now rejected), and one reply told the customer to call *"hamari helpline"*, which doesn't exist (now forbidden in the prompt and rejected by a check). **Limits:** `26` messages is a small sample from one run of one model; the verifier checks numbers and status words, not every promise a reply makes, and the copilot check confirms each number exists in the diagnostics, not that it is attached to the right measure. The live page shows this recorded run; it does not call the LLM, because a static page cannot hold an API key.

### Operations Copilot (`ops_copilot.py`)
- Answers UrduLish root-cause queries (e.g., *"Aaj DHA hub mein late deliveries kyun barh gayi?"*) by computing exact hub-day vs. 30-day baseline SQL decompositions (`HUB_DH5` on `2026-04-05`: late rate `5.65%` → `25.3%` driven by `826` rain orders lifting traffic `1.38x` → `1.63x`, rider turnout dropping `62` → `50`, `+34.0%` Ramadan Iftar volume surge, and `2.02x` peak capacity overload at `17:00`).
- Automatically compiles and persists daily executive summaries (`reports/day4/daily_ops_summary_2026-04-14.md` and `ops_daily_summaries` in PostGIS).
