# DukaanAI

A multi-tenant AI SaaS for Pakistani small shops (boutique, mobile shop, bakery/grocery).
Week 16 final capstone. All data is synthetic; payments are in test mode; no real phone numbers.

## Day 1 status

| Brief task | Done | Evidence |
|---|---|---|
| 1. PRD + 3 personas | yes | [PRD](docs/PRD.md) (18 user stories, MoSCoW), [personas](docs/personas.md) |
| 2. Architecture | yes | [system diagram + RLS vs schema-per-tenant](docs/architecture.md), [5 ADRs](docs/adr/README.md), [ER diagram](docs/er_diagram.md), [cost per shop](docs/cost_per_business.md) |
| 3. Setup + CI | yes | Docker Compose, ruff + pre-commit, GitHub Actions (lint, tests on Postgres, Docker `/health`), PR per step (#1 to #6) |
| 4. Auth + multi-tenancy | yes | JWT + roles, PostgreSQL RLS, isolation tests through the API and the database |
| 5. Synthetic data + onboarding | yes | 3 shops, 126 products, 550 customers, 24,653 sales (10 months), 36 bill images; onboarding median **2 min 38 s** (target under 10 min) |

Tests: 53 pass (`pytest`), all run in CI.

## Day 2 status

| Brief task | Done | Evidence |
|---|---|---|
| 1. Catalogue import | yes | Excel/CSV with AI column mapping + price-list photos, review and duplicate checks; **10 photos: 107/107 products right**, sheet columns AI 54/54 vs rules 32/54 ([report](docs/import_eval.md)) |
| 2. Bills → bookkeeping | yes | Gemini reads bills, totals checked in code, stock changes only after owner confirms, monthly P&L; **36 bills: every field right**, 3/3 wrong totals caught ([report](docs/bill_eval.md)) |
| 3. Demand forecasting | yes | LightGBM vs seasonal naive with Eid/sale features, reorder point, low/dead stock; **weekly WAPE 29.9% vs 36.3%** ([report](docs/forecast_eval.md)) |
| 4. Segments + recommendations | yes | RFM groups, bought-together, offers per group; **Precision@5 0.322 vs popularity 0.242** ([report](docs/segments_reco_eval.md)) |
| 5. Owner dashboard | yes | `/app`: sales, profit, top/slow products, stock alerts, customer groups; works on a phone ([screenshots](#owner-dashboard-day-2)) |

Tests: 94 pass (`pytest`), all run in CI. The AI is a fake client in tests, so CI needs no Gemini key.

## Documents

| Document | What it covers |
|---|---|
| [docs/personas.md](docs/personas.md) | 3 shop-owner personas (boutique, mobile shop, bakery), their pain points |
| [docs/PRD.md](docs/PRD.md) | product requirements: goals, user stories with acceptance criteria, MoSCoW priorities |
| [docs/architecture.md](docs/architecture.md) | system diagram, request flow, RLS vs schema-per-tenant, security, deployment |
| [docs/adr/](docs/adr/README.md) | 5 architecture decision records |
| [docs/er_diagram.md](docs/er_diagram.md) | tables and relationships (checked against the real database by a test) |
| [docs/cost_per_business.md](docs/cost_per_business.md) | cost per shop per month (`python -m tools.cost_model --write`) |
| [docs/onboarding_time.md](docs/onboarding_time.md) | measured onboarding times |
| [docs/synthetic_data.md](docs/synthetic_data.md) | the synthetic shops and the patterns hidden in them |
| [docs/forecast_eval.md](docs/forecast_eval.md) | Day 2: forecast accuracy (WAPE), seasonal naive vs LightGBM, stock alerts |
| [docs/segments_reco_eval.md](docs/segments_reco_eval.md) | Day 2: customer groups (RFM), recommendations (Precision@5 vs popularity), offers |
| [docs/bill_eval.md](docs/bill_eval.md) | Day 2: reading supplier bills with Gemini: field accuracy on 36 bills, total checks |
| [docs/import_eval.md](docs/import_eval.md) | Day 2: catalogue import: 10 price-list photos and 12 messy spreadsheets, AI vs rules |
| [docs/deployment.md](docs/deployment.md) | live link: how the GitHub Codespace runs the app, and how to wake it |

## Run it

```bash
cp .env.example .env            # then set JWT_SECRET to a long random value
docker compose up -d --build    # starts Postgres (localhost:5433) and the app (http://localhost:8016)
curl localhost:8016/health      # {"status":"ok","database":"ok"}
```

Load the demo shops (runs from your machine, so do the local setup below first):

```bash
.venv/Scripts/python -m seed    # Windows; on Linux/macOS: .venv/bin/python -m seed
```

Then log in at http://localhost:8016/login, for example as `ayesha@noor-boutique.example`
(Noor Boutique owner), password `demo-pass-123`. All demo logins: [docs/synthetic_data.md](docs/synthetic_data.md).

Local development without Docker for the app (Postgres still from Docker):

```bash
uv venv --python 3.11 .venv
uv pip install -e ".[dev]"
docker compose up -d db
.venv/Scripts/python -m pytest      # Windows; on Linux/macOS: .venv/bin/python -m pytest
```

## Project layout

| Folder | What is inside |
|---|---|
| `app/` | FastAPI app: settings, database, routes, HTML pages |
| `migrations/` | Alembic database migrations (tables + row-level security) |
| `docker/initdb/` | SQL that creates the limited database user the app runs as |
| `seed/` | Synthetic data generator (`python -m seed`) |
| `data/` | Generated bill images + ground truth, data summary |
| `tools/` | Reports: onboarding time, cost per shop, forecast and recommendation evaluations |
| `tests/` | pytest, including the tenant isolation tests |
| `docs/` | PRD, personas, architecture, ADRs, ER diagram |

## Auth and multi-tenancy

Each shop is a **tenant**. Shops share the same tables; every shop-data row has a `business_id`,
and **PostgreSQL row-level security (RLS)** hides other shops' rows on every query.

| Endpoint | Who | What |
|---|---|---|
| `POST /auth/signup` | anyone | create a login + a new shop (you become its owner); returns a token |
| `POST /auth/login` | anyone | email + password (+ `business_id` if you are in several shops) |
| `GET /auth/me` | logged in | who you are, which shop, your role |
| `GET/POST /api/products`, `GET/PATCH/DELETE /api/products/{id}` | owner, staff | products of your shop |
| `GET/POST /api/customers` | owner, staff | customers of your shop |
| `GET/POST /api/team` | owner only | list / add staff |

Send the token as `Authorization: Bearer <token>`. Interactive docs: http://localhost:8016/docs

How isolation works, step by step:
1. The token says which user and which shop (signed with `JWT_SECRET`, so it cannot be edited).
2. `app/deps.py` checks the token and that the user is **still** a member of that shop (role read from the database).
3. `app/db.py` runs `set_config('app.business_id', ...)` at the start of every transaction.
4. The policies in `migrations/versions/0001_tenants_and_rls.py` only show and accept rows of that shop.
   With no shop set, they show nothing.
5. The app connects as `dukaan_app`, which can never bypass RLS; links between shop tables use
   `(business_id, id)` foreign keys, so rows of two shops can never be linked.

Proof: `tests/test_tenant_isolation.py` (through the API **and** directly in the database) and `tests/test_roles.py`.

## Onboarding (join in under 10 minutes)

Open http://localhost:8016 and click **Start your shop**. The wizard has 4 steps:

1. **Shop**: name, what you sell, city (no account yet)
2. **Account**: your name, email, password. The shop is created here, and you are its owner.
3. **Products**: tick common products for your shop type (prices editable), upload a CSV
   (Urdu column names like `qeemat` work), or add one by hand
4. **Done**: "your shop is ready" with the time it took

Times are measured on the server (start time inside a signed ticket, so it cannot be faked) and saved on the shop.
Report: `python -m tools.onboarding_report --write` writes [docs/onboarding_time.md](docs/onboarding_time.md).

The web pages log in with an `httponly`, `samesite=lax` cookie; the JSON API also accepts it.

Screens (phone width):

| Landing | 1. Shop | 2. Account |
|---|---|---|
| ![landing](docs/screenshots/1-landing.png) | ![shop step](docs/screenshots/2-shop.png) | ![account step](docs/screenshots/3-account.png) |

| 3. Products | 4. Done | Shop home |
|---|---|---|
| ![products step](docs/screenshots/4-products.png) | ![done step](docs/screenshots/5-done.png) | ![home](docs/screenshots/6-home.png) |

The "Done" screen is from a quick scripted run (1 s), not one of the measured runs (those are in [docs/onboarding_time.md](docs/onboarding_time.md)).

## Synthetic data

`python -m seed` builds 3 demo shops (boutique, mobile shop, bakery/grocery): 126 products, 550 customers,
24,653 sales over 10 months, 36 supplier bills with images and ground truth. It then loads them through RLS.
Details, demo logins and the patterns hidden in the data: [docs/synthetic_data.md](docs/synthetic_data.md).

## Demand forecasting and stock alerts (Day 2)

For each product, `app/forecast.py` predicts the units sold on each of the next 28 days.
- **Model:** one LightGBM model per shop, trained on that shop's own sales.
- **Inputs:** recent sales, the weekday, and the Pakistani calendar (days until Eid ul-Fitr / Eid ul-Adha,
  Ramadan, sale days).
- **Baseline:** seasonal naive ("next week = last week").

| Endpoint | What |
|---|---|
| `GET /api/forecast/stock` | every product: out / low / dead / overstock / ok, reorder point, suggested order |
| `GET /api/forecast/products/{id}` | last 8 weeks of sales + 28-day forecast for one product |

Accuracy (28-day backtests before Eid ul-Adha and in November, weekly WAPE, lower is better):
**LightGBM 29.9% vs seasonal naive 36.3%**, better in all 6 backtests. All 6 planted dead-stock products
and all planted low-stock products are flagged. Details and honest limits: [docs/forecast_eval.md](docs/forecast_eval.md)
(`python -m tools.forecast_eval --write`, about 25 s).

## Customer groups, recommendations and offers (Day 2)

**Customer groups (RFM):** `app/segments.py` puts every customer in one group:
- **VIP**: top 20% of the shop's customers for both visits and spend
- **Regular**: comes more often than most
- **Occasional**: everyone else who is still active
- **At risk**: has stayed away much longer than their own usual gap between visits
- **New**: first purchase in the last 45 days

The scores are relative to each shop, so the same rules work for a bakery and a boutique.

**Recommendations:** `app/recommend.py` learns from the shop's sales.
- **Usual products:** the customer's own history.
- **Something new:** what is trending now that they haven't bought yet.
- **Bought together:** pairs that often appear in the same sale (phone → cover, bread → eggs).

**Offers:** `app/offers.py` writes one suggested message per customer, based on their group.

| Endpoint | What |
|---|---|
| `GET /api/insights/segments` | group counts + every customer's group, visits, spend, days since last purchase |
| `GET /api/insights/customers/{id}` | their usual products, new suggestions, and a suggested offer |
| `GET /api/insights/products/{id}/bought-together` | what to offer at the counter with this product |
| `GET /api/insights/offers?segment=at_risk` | suggested offer messages for a group |

Results (synthetic data, two monthly test periods):
- **Groups:** match the planted groups for **88%** of customers.
- **Next-month buys:** own history **0.322** Precision@5 vs **0.242** for popularity.
- **Completing a basket:** bought together **0.52** hit rate vs **0.38**.
- **Never-bought products:** no method beat popularity, as reported.

Details: [docs/segments_reco_eval.md](docs/segments_reco_eval.md) (`python -m tools.reco_eval --write`).

## Supplier bills → stock and profit (Day 2)

1. **Photo:** at http://localhost:8016/app/bills, take or upload a photo of a supplier's bill.
2. **AI reads it:** Gemini (`gemini-3.5-flash-lite`, through `app/llm.py`) returns the supplier, bill number,
   date and lines. It picks each line's product from **this shop's** catalogue.
3. **Checks (plain Python, no AI):** do the lines add up to the printed total? Is the date sensible?
   Is every line matched to a product? Was this bill already entered?
4. **Owner confirms:** the bill stays *pending* until the **owner** checks it next to the photo, fixes
   anything wrong and confirms. Only then does stock go up and each product's cost price update.
   Staff can upload but not confirm.
5. **Profit and loss:** `GET /api/reports/pnl` shows, per month, sales, cost of goods sold, gross profit
   and money paid to suppliers.

| Endpoint | What |
|---|---|
| `POST /api/bills` (photo) | AI reads the bill; saved as pending with its checks |
| `GET /api/bills`, `GET /api/bills/{id}` | list / one bill with lines, matched products, checks |
| `POST /api/bills/{id}/confirm` | owner only: corrected bill → stock and cost prices updated |
| `GET /api/reports/pnl?months=6` | monthly sales, cost of goods sold, gross profit, paid to suppliers |

**Accuracy (36 synthetic bills, blurry / dark / rotated / noisy):**
- **every field right on all 36 bills**;
- **all 3 wrong printed totals caught**, with no false alarms;
- **every line matched to its product** (AI first, fuzzy text match as fallback);
- about **4 s per bill**.

Real handwritten bills will be harder: see the findings and limits in [docs/bill_eval.md](docs/bill_eval.md).
`python -m tools.bill_eval --offline --write` rebuilds the report from the saved AI answers in
`data/bills/extractions/`, without calling Gemini.

**Gemini key:** put `GEMINI_API_KEY=...` in `.env` (free key at https://aistudio.google.com). Tests never
call Gemini; they use a fake client.

## Catalogue import: spreadsheet or price-list photo (Day 2)

At http://localhost:8016/app/import, upload **your own spreadsheet** (Excel `.xlsx` or CSV, any column names)
or **a photo of your rate list** (handwritten is fine).

1. **Spreadsheet:** a title line above the header is skipped. Gemini sees only the column names and the first
   3 rows and says which column is the name, sale price, cost, stock, SKU and category ("Qeemat", "Sale Rate",
   "Cheez ka naam", "Maal" ...). If the AI is unavailable or gives a column that does not exist, the Day 1
   name rules are used instead.
2. **Photo:** Gemini reads every "name ..... price" line (`450/-`, `Rs 1,250`) and leaves out crossed-out lines.
3. **Checks (plain Python, no AI):** missing price, cost above price, the same product twice in the file,
   and products **this shop already has**. A spelling slip ("Chiffon Dupata") counts as the same product,
   a different number ("Samsung A15" / "A25") does not. Same product with a new price → suggested
   *update price*; same price → *skip*.
4. **Review:** every row is shown in an editable table with add / update price / skip. Nothing is saved
   until the **owner** presses Save.

| Endpoint | What |
|---|---|
| `POST /api/import/preview` (file) | rows read from the file, with problems and a suggested action; saves nothing |
| `POST /api/import/save` | owner only: the reviewed rows → added / prices updated / skipped |

**Accuracy** ([docs/import_eval.md](docs/import_eval.md)):
- **10 price-list photos** (tilted, blurry, faded, shadow, noise): **107 of 107 products with the right price**,
  none invented, and the crossed-out line left out;
- **12 messy spreadsheets:** AI chose the right column for **54 of 54** fields, the Day 1 rules for 32 of 54.

The photos are generated with handwriting fonts, not real handwriting, so 100% is an upper bound (see the
limits in the report). Test data: `python -m seed.import_samples`; report:
`python -m tools.import_eval --offline --write` (uses the saved AI answers in `data/imports/extractions/`).

## Owner dashboard (Day 2)

The shop's home page, http://localhost:8016/app, for the last **7, 30 or 90 days** (owner and staff):

- **Sales, gross profit, orders, average bill**, each with the change against the period before;
- **sales per day** (tap a bar for the day; "Show as a table" for the numbers);
- **stock alerts** from the forecast: out of stock, running low (with how many to order), not selling;
- **customer groups** with their share of spending, and the at-risk customers worth calling first;
- **top products** (most money) and **slow products** (fewest sold, money stuck in stock);
- **profit by month** with what was paid to suppliers (confirmed bills);
- links to import products and to supplier bills waiting to be checked.

The same numbers as JSON: `GET /api/dashboard?days=30`. The first visit after new sales takes about 4 seconds
(the forecast model is trained again); after that it is cached. The numbers are checked in
`tests/test_dashboard.py` against the raw sales, and only the shop's own data is used (RLS).

| Computer | Phone |
|---|---|
| <img src="docs/screenshots/7-dashboard.png" width="420"> | <img src="docs/screenshots/8-dashboard-phone.png" width="200"> |

## Design

The look is taken from **ajrak**, the Sindhi block-print cloth: deep indigo with madder red on white.
One printed band under the header is the only decoration, so the numbers stay easy to read.

- **Colours:** indigo for text and actions, madder red only for problems and the one main button on the
  landing page, green only for "this checks out". Every text colour passes WCAG AA contrast (4.5:1 or more).
- **Money in lakh style**, the way owners say it: `Rs 13,17,490` and `Rs 31.4 lakh`
  (`app/formatting.py`, used by every page and by bill and import messages).
- **Fonts:** Bricolage Grotesque, and Noto Nastaliq Urdu for the word دکان in the logo. Both are served
  from `app/static/fonts` (subset to the letters we use: 84 KB and 11 KB, OFL licence), so the app
  also works offline. No CSS framework: one stylesheet, `app/static/style.css`.
- **Phones first:** tables of inputs (bill lines, import rows) turn into one block per row on a phone,
  with a label on every field.

## Secrets

Secrets live only in `.env` (ignored by git). `.env.example` lists every variable with fake values.
In CI, test-only values are set in the workflow; a real deployment would use GitHub/hosting secrets.

## Code quality

- **ruff** lints and formats the code (settings in `pyproject.toml`).
- **pre-commit** runs ruff and basic safety checks (large files, private keys) on every commit.
  Install once from the repository root: `pre-commit install`.
- **GitHub Actions** (`.github/workflows/week16-dukaanai-ci.yml` at the repository root) runs on every
  push and pull request that touches Week 16: lint, tests against a real PostgreSQL, and a Docker
  build with a `/health` check.

## Workflow (pull requests)

1. Make a branch per piece of work: `git switch -c week16/day1-auth`
2. Commit small, tested steps (pre-commit checks each commit).
3. Push the branch and open a pull request into `main`.
4. CI must be green before merging; the PR description says what changed and how it was tested.
