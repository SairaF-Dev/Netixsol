# Day 3 Evaluation Report — Route Optimization with Operations Research

## Executive Summary
A single RaftarExpress rider departing with **18 parcels**, **3 strict pre-1:00 PM Express deadlines**, and a **25 kg motorbike load limit** faces $18! \approx 6.4 \times 10^{15}$ possible delivery sequences—multiplied across **800 riders and 15 hubs** in Lahore.

Building directly on Day 1's asymmetric **OSRM** road network (`1.38x` mean circuity) and Day 2's **Prep-Time & COD Risk** models, Day 3 delivers a full **Google OR-Tools (`9.15`) Operations Research & Dynamic Dispatch Engine** (`src/raftar/dispatch/`):
- **Target Exceeded ($\ge 15\%$ Fewer Km vs the rider's own order)**: Achieves **52.61% fewer road km** on the 18-parcel single-rider benchmark (`152.67 km` → `72.34 km`, lifting Express pre-1 PM SLA from `33.3%` to **`100.0%`**) and **62.95% fewer road km** on the Multi-Hub Fleet `MD-PDPTW` wave (`935.02 km` → `346.46 km`). Caveats: the baseline is the rider's own (FIFO) order, which every planner clears; deadline-blind `2-Opt` is shorter on the single-rider case (`64.11 km`) but misses a 1 PM delivery; on the fleet wave OR-Tools also reassigns stops between riders (`10` bikes vs `16`). Scaling this one wave linearly to 800 riders gives an *illustrative* ~102,180 km/day (`~PKR 2.86M/day`), not a measured citywide figure.

---

## Task 1: Mathematical Formulation & NP-Hardness
Full MILP specification (`x_{ijk}`, `t_{ik}`, `q_{ik}`), `CVRP`/`VRPTW`/`PDPTW`/`MDVRP` variant taxonomy, and formal polynomial-time reduction from Metric TSP / Hamiltonian Cycle are documented in [day3_vrp_formulation.md](day3_vrp_formulation.md).

---

## Tasks 2 & 3: Baselines vs. Google OR-Tools VRP (`src/raftar/dispatch/ortools_vrp.py`)

### Scenario A — Canonical Single-Rider Problem (`18` Parcels, `3` Pre-1:00 PM Deadlines, `25 kg` Limit)

| Method | Total OSRM Road Km | Km Saved vs. Baseline | Route Duration (min) | Overall On-Time % | Express Pre-1PM % | Max Bike Load (kg) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `Rider_Chosen_Order` (FIFO / Bag Order) | 152.67 km | 0.00% | 294.1 min | 61.11% | 33.33% | 22.79 kg |
| `Nearest_Neighbour` (Greedy OSRM) | 67.07 km | 56.07% | 168.0 min | 94.44% | 66.67% | 22.79 kg |
| `Two_Opt_Local_Search` | 64.11 km | 58.01% | 163.9 min | 94.44% | 66.67% | 22.79 kg |
| `ORTools_Savings_Greedy` | 72.51 km | 52.51% | 174.9 min | **100.00%** | **100.00%** | 22.79 kg |
| **`ORTools_GuidedLocalSearch`** | **72.34 km** | **52.61%** | **175.1 min** | **100.00%** | **100.00%** | **22.79 kg** |

> **Key OR Insight:** Pure distance heuristics (`Nearest_Neighbour` and `2-Opt`) achieve `64.11 km` only by **violating 1 of the 3 hard pre-1:00 PM Express deadlines** (`66.67%` Express SLA). OR-Tools `GUIDED_LOCAL_SEARCH` routes `72.34 km` (**-52.61% vs. Rider-Chosen**) to satisfy **100% of hard pre-1:00 PM windows** within the `25.0 kg` bike limit.
> Two OR-Tools runs not in this table, `CheapestArc_Greedy` and `SimulatedAnnealing`, report a shorter `59.52 km`, but only by leaving `1` of `18` parcels undelivered (`17` stops served); their `100%` on-time is over those `17`. They are excluded as invalid.

### Scenario B — Multi-Hub Fleet Wave (`16` Riders, `4` Lahore Hubs, `128` Deliveries + `8` Pickup–Delivery `PDPTW` Pairs)

| Method / Search Strategy | Fleet Road Km | Km Saved vs. Baseline | Fleet Time (min) | On-Time % | Express On-Time % | Solve Time (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `Rider_Chosen_Order` | 935.02 km | 0.00% | 1,967.5 min | 91.67% | 81.82% | 0.9 ms |
| `Nearest_Neighbour` | 620.27 km | 33.66% | 1,508.9 min | 100.00% | 100.00% | 1.5 ms |
| `Two_Opt_Local_Search` | 572.82 km | 38.74% | 1,454.0 min | 100.00% | 100.00% | 15.1 ms |
| `ORTools_Savings/LocalInsert_Greedy` | 356.97 km | 61.82% | 1,066.7 min | 100.00% | 100.00% | 1,682 ms |
| `ORTools_ParallelInsert_Greedy` | 349.92 km | 62.58% | 1,068.5 min | 100.00% | 100.00% | 2,191 ms |
| **`ORTools_GuidedLocalSearch`** | **346.46 km** | **62.95%** | **1,061.6 min** | **100.00%** | **100.00%** | **2,503 ms** |
| **`ORTools_TabuSearch`** | **339.83 km** | **63.66%** | **1,057.2 min** | **100.00%** | **100.00%** | **2,503 ms** |

- Jointly optimizing **cross-rider partitioning + multi-depot assignment + pickup-before-delivery precedence** beats even intra-route `2-Opt` by an additional **39.5% fewer km** (`572.8 km` → `346.5 km`).

---

## Task 4: Directional Batching & Rolling-Horizon Stability (`src/raftar/dispatch/rolling_horizon.py`)
1. **Directional Polar Corridor Batching**: Grouping departing orders into angular compass wedges (`atan2`) around each hub reduces bundle travel distance from **`513.41 km`** (FIFO bundles) to **`356.15 km`** (**`-30.63%` km saved**). Mean bundle spread (smallest compass arc holding every stop) narrows from `183.8°` to `66.1°`. *An earlier version measured spread as max − min angle folded at 180°, which scored bundles spread all around the hub as narrow; fixed, km figures unchanged.*
2. **5-Minute Rolling-Horizon Re-Optimization (`60-min` Dynamic Wave, `64` Streaming Orders, `5` Cancellations, `3` Doorstep Failures)**:
   - **Unconstrained Re-Solve**: Causes **`167` rider stop switches (`56.04%` route churn)** as new arrivals reshuffle routes every 5 minutes.
   - **Stability-Locked Rolling OR-Tools** (freezing each rider's committed next stop + `2.2 km` vehicle-switching inertia penalty): Cuts rider route churn to **`8` switches (`2.83%` churn — `-95.0%` reduction)** while stripping mid-route cancellations immediately and reserving return bag capacity for failed doorstep parcels.

---

## Task 5: Fairness, Breaks, COD Gate & Pareto Trade-Offs (`src/raftar/dispatch/fairness_constraints.py`)

| Operational Policy | Fleet Road Km | Cost / Stop (PKR) | On-Time % | Express SLA % | Workload Gini | Rider Stops (Min–Max) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `1. Pure Min-Km (No Fairness)` | 337.54 km | 98.4 PKR | 99.31% | 100.0% | 0.5724 | 0 – 21 |
| `2. Express Priority Enforced` | 346.46 km | 100.5 PKR | 100.00% | 100.0% | 0.5804 | 0 – 20 |
| `3. Balanced Cost + Fairness Span` | 422.56 km | 119.4 PKR | 100.00% | 100.0% | 0.3677 | 0 – 12 |
| `4. Strict Equal Workload Cap` | 444.50 km | 124.2 PKR | 100.00% | 100.0% | **0.3536** | **4 – 10** |
| `5. Fair + Prayer & Meal Breaks (25m)` | 539.00 km | 159.6 PKR | 100.00% | 100.0% | **0.2763** | **4 – 11** |
| **`6. Full Production (Fair + Breaks + COD Gate)`** | **473.64 km** | **148.7 PKR** | **100.00%** | **100.0%** | **0.3777** | **0 – 11** |

- **Human & Financial Balance**: Pure cost minimization leaves half the fleet idle (`0` stops) while overworking central riders (`21` stops, `Gini = 0.572`). Adding global span penalties, `25-min` Zuhr prayer + lunch break intervals (`FixedDurationIntervalVar`), and Day 2's **High-Risk COD Confirmation Gate** (holding `6` unconfirmed high-risk COD parcels pre-dispatch) cuts `65.4 km` of likely refusal detours. Because those `6` parcels are held, production serves `138` of `144` stops: **49.3% fewer km** in total, **47.1% fewer km per stop served** (`3.43` vs `6.49`), and `Gini` rises back to `0.3777`, with some riders given no stops.
- **Who actually gets work**: only policies 4 and 5 give every rider at least `4` stops. Policy 3 (`Gini 0.37`) and production (`Gini 0.38`) are fairer than pure min-km, but each still leaves at least one rider with `0` stops.
- **Caveat on break cost**: policy 4 → 5 adds the break *and* changes the workload-span penalty weight (`55` → `28`) and max stops (`10` → `11`), under a `2.2 s` solver limit, so the `+94.5 km` cannot be attributed to the break alone.
