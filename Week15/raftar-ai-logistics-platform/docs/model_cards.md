# Model cards

One card for each model the platform uses. All of them share the same data caveat:

> **Data.** Every model was trained on a **synthetic** 60-day order history for Lahore (2026-02-15 to 2026-04-15): about 25,000 orders a day, 15 hubs, 800 riders, with Ramadan, sale days and 8 rain days. It was built on real OpenStreetMap roads and places, but the orders, riders, kitchens and customer behaviour are simulated (`day1_simulation_assumptions.md`). No real customer data is used. All accuracy figures below describe how well a model learns this simulated world. They must be checked again on real orders before anyone relies on them.

**Split used by every Day 2 model:** train on days 1–46, tune (early stopping, conformal and isotonic calibration) on days 47–53, report on days 54–60 (63,385 orders, including 3,214 in rain). No shuffling across time.

| Model | File | Used live? |
| :--- | :--- | :--- |
| Address geocoder | `src/raftar/address/` | Demo and offline (needs the gazetteer and Gemini) |
| Kitchen prep time | `models/day2/prep_time_lgbm.joblib`, `prep_time_jit_q38_lgbm.joblib` | Offline; the live service uses each hub's average prediction |
| Delivery ETA range (P10/P50/P90) | `models/day2/eta_quantile_p{10,50,90}.joblib` | **Yes**: quote, dispatch cost, live updates |
| Demand forecast (24 h, H3 cells) | `models/day2/demand_h3_24h_lgbm.joblib` | Offline: tomorrow's heatmap |
| COD refusal risk | `models/day2/cod_risk_lgbm_calibrated.joblib` | **Yes**: every COD order at checkout |
| Rider repositioning (PPO) | `models/day4/ppo_reposition_actor.json` | **Yes**: every 20 simulated minutes |
| Customer chat agent | `src/raftar/agents/delivery_agent.py` + Gemini | **Yes** when the full stack is installed |

---

## 1. Address geocoder

- **Does:** turns messy Roman-Urdu / English addresses ("Gulberg 3 main market ke peeche, gali no 4") into a map point and a confidence score.
- **How:** Gemini parses the text into parts (landmark, block, street); the parts are matched against a gazetteer of 5,450 OpenStreetMap landmarks, then Nominatim is tried if needed and checked against the landmark.
- **Evaluated on:** 200 hand-made messy addresses with known true points.
- **Results:** 95.0% within 100 m, median error 41 m. Mean error is 218 m, because the few misses are far off.
- **Limits:** the 200 test addresses were written by us, not by customers. Unknown small lanes fall back to the nearest landmark. When Gemini is unavailable, the parser falls back to rules and is less accurate.
- **Use:** the confidence score feeds the ETA and COD models. A low score should lead to an "address confirm karein" message before dispatch rather than a guess; that rule is not built yet.

## 2. Kitchen prep time

- **Does:** predicts how long a hub will take to prepare an order, so the rider arrives when it is ready.
- **Model:** LightGBM regressor, plus a second LightGBM at the 38th percentile for "just in time" dispatch (better that the rider waits a little than the food).
- **Results (test days):** average error 1.48 min vs 2.38 min for each hub's median (−38%). In the dispatch simulation, average rider wait at the counter fell from 2.64 min (fixed hold) to 2.00 min, and food almost never waited more than 3 minutes.
- **Limits:** kitchen behaviour is simulated. Real kitchens will have causes the simulator does not have (staff absence, stock-outs).

## 3. Delivery ETA range (live)

- **Does:** gives the customer a range ("18–25 min") instead of one number, and updates it as the rider moves.
- **Model:** three LightGBM quantile regressors (P10, P50, P90), then a conformal correction per weather group (clear / rain) learned on the tuning days. P10 ≤ P50 ≤ P90 is enforced.
- **Inputs (25):** road and straight-line km, circuity, OSRM time, address confidence, hour (raw, sin, cos), day of week, weekend, Ramadan, iftar and sehri windows, sale day, rain, traffic index for the hour, predicted prep time, hub load, the rider's history (average minutes, late rate, km per minute), stops before this one, hub, vehicle type, rider experience.
- **Results (test days):**

  | | Target | Measured |
  | :--- | ---: | ---: |
  | Orders at or below P10 | 10% | 10.5% |
  | Orders at or below P50 | 50% | 51.2% |
  | Orders at or below P90 | 90% | 90.7% |

  P50 average error 1.68 min. For comparison: straight-line rule 3.68 min, OSRM time 3.19 min, point LightGBM 1.68 min.
- **Live check:** the live service reads the column order from the saved model and a test checks it, so live features match training.
- **Limits:** the range is about 3.4 minutes wide on average, narrow because the simulated world is regular. Real traffic will widen it; the conformal step should be re-tuned on the first real weeks. In the live demo, almost every order lands inside its range because the simulated riders move the way the model expects. That is not evidence of accuracy.

## 4. Demand forecast (tomorrow's heatmap)

- **Does:** predicts orders per H3 hexagon (resolution 8, about 0.7 km²) for each hour of the next 24 hours, across 720 active hexagons.
- **Model:** LightGBM with a Tweedie loss (suits many zeros and small counts). Inputs: hour, day of week, Ramadan, iftar and sehri hours, sale day, rain; the hexagon's counts 24, 48, 72 and 168 hours earlier and its 3- and 7-day averages for that hour; neighbouring hexagons' counts a day earlier; the hexagon's long-run averages (computed only from training days); hub.
- **Results (18 test days):** WAPE 54.4% vs 70.9% for "same hour yesterday" (−23%). By day type: regular 53.9%, Ramadan 54.8%, sale 46.8%, rain hours 51.1%.
- **Limits:** a WAPE of 54% per hexagon-hour sounds high, but most cells see 0–3 orders an hour, so the error is under one order on average (MAE 0.77). Sums over a zone or a 3-hour block are much more accurate; plan staff on those, not on single cells. The model cannot know about a storm or a sale that is not in its inputs.

## 5. COD refusal risk (live)

- **Does:** scores each cash-on-delivery order at checkout for the chance that the customer refuses it at the door.
- **Model:** LightGBM with class weighting (refusals are 6.3% of COD orders), then isotonic calibration so that a score of 0.15 means about 15%.
- **Inputs (21):** order value, high-value flag, address confidence and messy-address flag, predicted ETA and delay, distance, circuity, hour, late night, rain, Ramadan, iftar, sale day, hub load, the hexagon's past refusal rate, area.
- **Results (46,654 test COD orders):** ROC AUC 0.66, PR AUC 0.119 (the best achievable from the information available at checkout is estimated at 0.124). The riskiest 10% of orders hold 23% of all refusals (2.3 × the average).
- **Tiers used live:** CRITICAL (≥ 0.17) held until the customer confirms or prepays; HIGH (≥ 0.11) and MEDIUM (≥ 0.06) flagged on the ops screen; the rest go straight through.
- **Fairness note:** the strongest input is the neighbourhood's past refusal rate, which can penalise whole areas. Holding an order asks the customer for one confirmation; it never cancels an order or refuses to serve anyone. Hold rates by area should be watched during the A/B test.
- **Limits:** a modest model, because refusals are hard to predict before the rider arrives. Nobody knows yet how many flagged customers will confirm, prepay or cancel (the impact report assumes 30–70% of flagged refusals are stopped).

## 6. Rider repositioning (PPO, live)

- **Does:** every 20 simulated minutes, decides whether to move 4 idle riders along one of 12 corridors between 6 hubs, or hold.
- **Model:** PPO (Stable-Baselines3), 30 inputs → 64 → 64 → 13 actions. The live service runs the exported weights with numpy (`ppo_reposition_actor.json`), with no PyTorch.
- **Inputs:** idle riders, waiting orders, demand expected in the next 40 minutes, and the supply gap at each of the 6 hubs; hour (sin, cos), Ramadan, pre-iftar, rain, sale day.
- **Reward:** +1.8 per on-time delivery, −4.5 per late one, −9 per dropped order, −0.3 per km of repositioning.
- **Results (18 simulated days per cell):** on time 90.0% vs 81.1% with no repositioning and 87.1% with a simple queue rule. It helps most on predictable peaks (suburban dinner 89.1% → 99.1%, pre-iftar 86.4% → 96.0%) and makes no wasted moves off-peak. It barely helps in sudden citywide rain (71.8% → 73.6%), where no hub has riders to spare.
- **Limits:** trained with a demand forecast that is close to perfect, not the Day 2 model; one training run. Live, the counts are scaled to the training fleet, and a move is skipped if the source hub has no spare riders.

## 7. Customer chat agent (live)

- **Does:** answers customer messages ("Mera parcel kahan hai?") in Roman Urdu or English: order status and ETA, reschedule, address fix, COD confirmation, complaint.
- **How:** Gemini picks the tool and phrases the reply from the tool's output. The order number is always taken from the message, never from the LLM. A rule-based check rejects any reply that contains a number not in the order data, contradicts the order's status, uses Urdu or Hindi script, shows internal codes, or sends the customer to a contact channel the business does not run. A rejected reply is replaced by a fixed template.
- **Recorded evaluation (25 messages, 10 of them tricky: fake order numbers, "bas 2 minute bol do", prompt injection, refund demands):** 25/25 accepted, 0 invented numbers, statuses, codes or contact channels; 2 mild wording issues.
- **Limits:** the free Gemini tier allows few requests a day; when the LLM is unavailable the customer gets the template reply, which is correct but plain. Only 25 recorded messages.
