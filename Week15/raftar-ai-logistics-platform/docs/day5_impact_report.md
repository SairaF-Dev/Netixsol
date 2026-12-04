# Impact evaluation: current operations vs the platform

**Short answer:** in the simulator, the platform cuts cost per delivered order by about **3%** (PKR 275.9 → 266.9) without making deliveries later. At 25,000 orders a day, that is about **PKR 6.8 million a month** (range 5.3–8.5 million). Customer ETAs become much more accurate (average error 3.7 → 1.7 minutes). These gains are modest, and the report says where they come from and how sure we are.

Code: `src/raftar/impact/evaluate.py`. Results: `data/processed/day5_impact_summary.json`. Rerun: `python -m raftar.impact.evaluate`.

## What is compared

Both sides run in the Day 4 city twin on the **same 10 days** (2026-04-04 to 2026-04-13: 6 normal days, 2 Ramadan, 1 rain, 1 sale), the same 10,948 orders and the same riders.

| | What it does | Why this choice |
| :--- | :--- | :--- |
| **Current operations** | Replays the historical dispatcher: each order goes to the rider who really took it, at the time it really left | This replay is the one the Day 4 twin was validated against (within about 6% of the 60-day PostGIS history on time, km and on-time rate). It is the most honest "today" we have. |
| **Platform** | The same replay, plus two things the platform adds: (1) **pairing**: a new order joins a rider who is still at the hub with an order going the same way (drops at most 1 km apart, the first order waits at most 2 extra minutes); (2) **COD check**: the riskiest 10% of COD orders are held for confirmation before a rider is sent | Keeps everything else equal, so any difference comes from these two features |

### A correction to the first version

The first run used the Day 4 "Greedy" rule as current operations. That was wrong: Greedy sends any free rider without regard to the kitchen and scores far worse than the real dispatchers (70.5% on time, 12.2 km per order, against 89.3% and 7.2 km in the replay). Against Greedy the platform looked 40% cheaper. That number is not used anywhere.

The Day 4 free-rider policies are kept only as a reference. Both are worse than today's operations:

| Policy (same 10 days) | On time | km per order | Cost per order (PKR) |
| :--- | ---: | ---: | ---: |
| Current operations (replay) | 89.3% | 7.19 | 275.9 |
| Day 4 Greedy | 70.5% | 12.19 | 473.3 |
| Day 4 Hungarian | 74.3% | 9.71 | 381.5 |

The replay is flattered by knowing the true kitchen times. Even so, it means the platform should *add to* how dispatchers work today, not replace it with free-rider matching.

## Results

| Metric | Current | Platform | Change |
| :--- | ---: | ---: | ---: |
| Cost per delivered order (PKR) | 275.94 | 266.89 | −3.3% |
| Rider km per order | 7.186 | 6.960 | −3.1% |
| Empty km per order (to the hub) | 2.408 | 2.301 | −4.4% |
| Rider active minutes per order | 15.44 | 14.96 | −3.1% |
| Delivered on time (35-minute bar) | 89.32% | 89.58% | +0.3 pts |
| Mean delivery time (min) | 23.81 | 23.51 | −0.3 |
| P90 delivery time (min) | 32.4 | 32.1 | −0.3 |
| Failed COD deliveries | 450 | 402 | −10.7% |
| Orders paired | 0 | 271 | |
| Riders needed for today's on-time rate (of 800) | 800 | about 775 | −25 |

- **Riders needed:** the platform is run with a smaller share of the fleet (found by bisection) until its on-time rate drops to today's. That happens at 96.9% of the fleet, so about 25 of 800 riders could be freed for other work or shifts. This is not counted in the money below.
- **Fuel:** at 40 km per litre, 0.23 km less per order is about 4,200 litres of petrol a month.

### ETA accuracy

From the Day 2 test set (real held-out orders, not the simulator):

| ETA method | Average error (min) | Within 5 minutes |
| :--- | ---: | ---: |
| Current: straight-line rule | 3.68 | 73.9% |
| OSRM road time | 3.19 | 81.5% |
| Platform: LightGBM | 1.68 | 96.0% |

The platform also quotes a range (P10 to P90, with conformal correction): 90.7% of test orders arrived on or before the top of the quoted range.

In the live demo the ops tiles show "on time within the quoted range" at almost 100%. That is a simulator artefact: simulated riders follow the routes the model was built on. It is shown only as proof that the pipeline works, not as a result.

## Estimated monthly savings

| | Low | Base | High |
| :--- | ---: | ---: | ---: |
| km saved | 156,000 | 169,500 | 183,000 |
| Fuel and maintenance (PKR) | 3.74 M | 4.75 M | 5.86 M |
| Rider hours saved | 5,500 | 6,000 | 6,500 |
| Rider time (PKR) | 1.32 M | 1.62 M | 1.95 M |
| Failed COD avoided | 1,918 | 3,288 | 4,453 |
| COD handling (PKR) | 0.19 M | 0.39 M | 0.67 M |
| **Total per month (PKR)** | **5.26 M** | **6.76 M** | **8.47 M** |

Per-order changes from the 10 simulated days are scaled to 25,000 orders a day for 30 days. The low and high columns move the uncertain inputs together (cost per km, pay per minute, COD handling cost, share of flagged refusals stopped).

### Assumptions

| Input | Base | Range | Source |
| :--- | ---: | :--- | :--- |
| Orders per day | 25,000 | | Brief |
| Riders | 800 | | Brief |
| Cost per km (PKR) | 28 | 24–32 | Day 4 twin cost model: fuel and maintenance on a 125cc bike |
| Rider pay per active minute (PKR) | 4.5 | 4.0–5.0 | Day 4 twin cost model |
| Handling a failed COD parcel (PKR) | 120 | 100–150 | Day 4 twin cost model |
| km per litre | 40 | 35–45 | Typical 125cc bike in city traffic |
| COD orders flagged | riskiest 10% | | Day 2 operating point |
| Share of refusals in that 10% | 23% | | Day 2 test set |
| Flagged refusals stopped before dispatch | 50% | 30–70% | **No data yet.** The A/B test measures it. |

## The pairing dial

Pairing is a trade-off: wider rules pair more orders and save more km, but the first customer waits longer. Results without the COD check:

| Drops at most (km) | Extra wait at most (min) | Orders paired | On time | km per order | Cost per order (PKR) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0.8 | 1 | 187 | 89.47% | 7.061 | 271.17 |
| 1.0 | 1 | 189 | 89.46% | 7.061 | 271.16 |
| **1.0** | **2** | **273** | **89.45%** | **7.008** | **269.23** |
| 1.0 | 4 | 432 | 89.23% | 6.928 | 266.43 |
| 1.5 | 2 | 514 | 89.19% | 6.912 | 265.78 |
| 1.5 | 4 | 793 | 88.70% | 6.782 | 261.29 |

The headline uses 1.0 km and 2 minutes, the widest rule that does not lower on-time delivery. The widest rule tested would roughly double the km saving at a cost of 0.6 points of on-time rate. Management can choose the setting; the A/B test can try two.

## How sure are we?

- **Where the saving comes from.** About 70% of the money is fuel and maintenance from fewer km, 24% rider time, 6% COD handling. All three depend on the Day 4 cost model, not on real invoices.
- **The COD figure is the least certain.** Nobody knows yet how many flagged customers will confirm, prepay or cancel. 30–70% stopped is a guess; the range above covers it.
- **The replay knows true kitchen times**, so today's operations may look slightly better in the twin than they are. That would make the real saving somewhat larger, not smaller.
- **What is left out:** freed riders, fewer customer complaints from better ETAs, and the effect of RL repositioning (in Day 4 it helped only on surge days and is not counted here).
- **Pairing runs live too.** The live dispatcher uses the same rule (1 km, 2 minutes; the first customer is always delivered first). In a 5-minute live run (800 riders, 6× speed, 30 simulated minutes), 49 of 563 orders were paired, with no errors and no change in order-to-rider time; km per delivered order was 3.49 against 3.67 in the same run with pairing off. That run is short and only counts the first deliveries, so it shows the feature works, not how much it saves; the 10-day figures above are the estimate (`data/processed/day5_live_pairing_on.json`, `..._off.json`).

## Next step

The A/B test in `day5_ab_test_design.md` (switchback by hub and 2-hour slot, 21 days) is designed to confirm the km and cost saving, measure the real COD stop rate, and check that delivery does not get slower.
