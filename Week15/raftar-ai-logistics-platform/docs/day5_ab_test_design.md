# A/B test design: platform vs current operations

The simulator says the platform saves money and minutes (see `day5_impact_report.md`). A simulator can be wrong in ways nobody has spotted, so before a full rollout we test it on real orders in Lahore.

## Question

Does running a hub on the platform (batched dispatch, model ETAs, COD risk check, repositioning) lower **cost per delivered order** without making deliveries later?

## Why not split by customer

Riders are shared. If half the customers at a hub used the new dispatcher and half the old one, both would compete for the same riders, and each arm would change the other's results. Splitting by rider has the same problem for orders.

## Design: switchback by hub and time slot

- **Unit:** one hub for one 2-hour slot on one day (for example, Johar Town, Tuesday 18:00–20:00).
- **Assignment:** each unit is randomly set to *platform* or *current*. All orders at that hub in that slot use that system.
- **Balance:** randomise within blocks of hub × slot-of-day, so each hub runs both systems at lunch, at iftar and at night across the test.
- **Carryover:** riders and orders from the previous slot spill over. Orders placed in the first 20 minutes of each slot are excluded from the analysis (they still get served normally).
- **Length:** 21 days across all 15 hubs, about 2,560 units. Three weeks also covers the weekly pattern three times. Ramadan or a mega sale should not fall entirely in one week.

## Metrics

| Type | Metric | Why |
| :--- | :--- | :--- |
| Primary | Cost per delivered order (rider km × cost per km + rider active minutes × pay per minute + failed COD handling) | The money question |
| Secondary | Rider km per order; delivery minutes (order to door); share delivered within 35 minutes, the same fixed bar for both arms | Where the saving comes from, and whether customers notice |
| Secondary | ETA error (quoted vs actual) and share delivered inside the quoted range | The platform quotes a range; the current system quotes one number |
| Secondary | Failed COD per 100 COD orders; share of flagged orders confirmed, prepaid or cancelled | The COD check, including the share of refusals it stops, which the simulator had to assume (30–70%) |
| Guardrail | Cancellations, complaints per 1,000 orders, rider earnings per hour, rider idle time | Stop the test if the platform makes any of these clearly worse |

"Late" is compared against the fixed 35-minute bar, not each arm's own promise, because the arms promise differently.

## How big an effect can 21 days detect?

From 60 days of order history: about 122 hub-slots a day with at least 20 orders, median 54 orders each. After removing hub and time-of-day effects, slot-to-slot standard deviation is 2.33 minutes for mean delivery time, 9.0 percentage points for late rate and 0.39 km for mean road distance.

With 21 days (about 1,280 units per arm), 5% significance and 80% power, the smallest effect the test can reliably detect is about:

| Metric | Smallest detectable change |
| :--- | :--- |
| Mean delivery minutes | about 0.3 min |
| Late rate | about 1 percentage point |
| Mean road km per order | about 0.04 km |

These assume units are independent. Slots on the same day share weather and demand, so the analysis clusters standard errors by day, which widens these numbers by an amount that depends on how strongly slots on the same day move together. That correlation is measured in the first week.

Compare with what the simulator predicts (`day5_impact_report.md`): about 0.23 km less riding and PKR 9 less cost per order, but only about 0.3 minutes faster delivery and no change in late rate. So:

- **Km and cost per order:** the predicted effect is about five times the smallest detectable change under independence, so 21 days should be enough even after clustering.
- **Delivery minutes and late rate:** the predicted effect is at or below what the test can detect. The test is not expected to prove a speed gain; it checks that delivery does not get slower (a non-inferiority check: the upper end of the confidence interval for the change in mean delivery minutes must stay below +1 minute).

Rider km per order includes the trip to the hub, which varies more than road distance, so its detectable change will be larger than 0.04 km. The first week's data gives the real figure, and the test can be extended if needed.

## Analysis

- Regression of each metric on the arm, with hub × slot-of-day and day fixed effects, standard errors clustered by day.
- Weight by orders in the unit for per-order metrics.
- Pre-register the primary metric and the 35-minute bar before the test starts.

## Stopping rules

- **Stop early for harm:** if, after 7 days, complaints or cancellations are more than 20% higher in the platform arm with p < 0.01.
- **No stopping early for success:** run the full 21 days, so a lucky first week doesn't decide the rollout.

## What the test also measures that the simulator could not

- The real share of flagged COD orders that confirm, prepay or cancel, which the simulator had to assume.
- Rider reaction to batched jobs and repositioning moves: acceptance, idle time, earnings.
- Whether customers order differently when they see an ETA range instead of a single number.
