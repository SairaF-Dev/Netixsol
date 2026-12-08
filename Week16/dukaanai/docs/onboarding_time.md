# Onboarding time (measured)

Each row is one real run of the sign-up wizard. Times come from the server:
the start is when the wizard page opened (in a signed ticket), each step's time
is saved when it is submitted, and the end is the first visit to the
"your shop is ready" page. Times are min:s.

| Shop | Type | Total | 1 Shop | 2 Account | 3 Products | 4 Finish | Products added (how) |
|---|---|---:|---:|---:|---:|---:|---|
| threadCrafter | boutique | **4:09** | 0:22 | 0:44 | - | 3:02 | 0 (skipped) |
| technoTech | mobile | **2:38** | 0:16 | 0:53 | 0:33 | 0:55 | 20 (template) |
| Al Jannat Bakers | bakery_grocery | **2:36** | 0:43 | 0:40 | 1:10 | 0:03 | 8 (template) |

Finished: 3 of 3 started. Median: **2:38** (min:s), slowest: 4:09. Under 10 minutes: 3 of 3.

**Result: all 3 test shops were ready in under 10 minutes** (median 2:38, slowest 4:09), against the
brief's target of 10 minutes. The runs were done on 2026-12-08 by one person (the developer) on a laptop,
going at a normal pace, with the app running locally in Docker. That is a small sample from someone who
knows the product, so real first-time owners will likely be slower.

## What the runs taught us

- **Products were added twice (fixed).** In the mobile-shop run, "Add ticked products" was submitted twice,
  50 s apart, and the shop got all 10 products two times (the "20" above includes 10 duplicates). The app
  now skips any product name the shop already has, shows already-added starter products as "✓ added",
  and says how many were skipped. A test (`test_adding_the_same_products_twice_makes_no_duplicates`)
  repeats exactly this.
- **The boutique run added no products.** The owner stayed on the products page for 3 minutes and then
  finished without adding any. The tester confirmed they were just looking around the page; the server
  log shows no failed request. Skipping is allowed on purpose: products can be added later.
- **Fastest path:** ticking starter products. The products step took 0:33 and 1:10 with the template.

The report is produced by `python -m tools.onboarding_report --write` (this file's table).
