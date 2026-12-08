# Architecture

What runs where, how a request flows, how shops are kept apart, and why. Decisions are recorded as
ADRs in [adr/](adr/). Tables: [er_diagram.md](er_diagram.md). Running cost: [cost_per_business.md](cost_per_business.md).

## 1. System diagram

Solid boxes exist today (Day 1). Dashed boxes are planned for Days 2–5.

```mermaid
flowchart LR
  subgraph Users
    owner["Shop owner / staff<br/>(phone browser)"]
    customer["Customer<br/>(WhatsApp)"]
  end

  subgraph App["DukaanAI app (FastAPI, Docker)"]
    pages["Web pages<br/>onboarding, login, home<br/>(Jinja, mobile-first)"]
    api["JSON API<br/>/auth, /api/*"]
    guard["Request guard<br/>token check + membership + role"]
    docai["Document AI<br/>bills, price lists, CSV mapping"]:::planned
    ml["Forecasting + recommendations<br/>(nightly jobs)"]:::planned
    bot["WhatsApp bot + copilot<br/>+ marketing writer"]:::planned
  end

  subgraph Data["PostgreSQL 16"]
    db[("Shared tables<br/>+ row-level security<br/>per business_id")]
  end

  files[("Bill / photo storage")]:::planned
  gemini["Gemini API<br/>(vision + text)"]:::planned
  wa["WhatsApp Cloud API<br/>(Meta)"]:::planned

  owner --> pages
  owner --> api
  pages --> guard
  api --> guard
  guard -->|"set_config('app.business_id')"| db
  docai --> gemini
  bot --> gemini
  customer <--> wa <--> bot
  docai --> files
  docai --> guard
  ml --> db
  bot --> guard

  classDef planned stroke-dasharray: 5 5,color:#555
```

| Part | What it is | Status |
|---|---|---|
| Web pages | onboarding wizard, login, shop home; HTML from the server, no JavaScript framework | ✅ Day 1 |
| JSON API | sign-up/login/me, products, customers, team (owner only) | ✅ Day 1 |
| Request guard | `app/deps.py`: checks the token (header or cookie), checks membership in the DB, opens a session for that shop | ✅ Day 1 |
| Database | PostgreSQL 16; all shops in shared tables protected by row-level security | ✅ Day 1 |
| Synthetic data | `python -m seed`: 3 shops, 24k sales, 36 bill images with ground truth | ✅ Day 1 |
| Document AI | bill/price-list photos and CSV column mapping via Gemini vision | Day 2 |
| Forecasting, segments, recommendations | Python jobs reading sales, writing results per shop | Day 2 |
| Dashboard | owner's sales, profit, alerts, segments | Day 2 |
| WhatsApp bot, copilot, marketing | LLM features that answer from the current shop's data only | Days 3–4 |

## 2. How one request flows

1. **Token check.** The browser sends the login token (cookie for pages, `Authorization: Bearer` for the API).
2. **Guard.** It verifies the signature and expiry, then reads the user's **membership and role from the
   database**, never trusting the token for the role.
3. **Session for one shop.** The guard opens a database session for that shop. At the start of every
   transaction, `app/db.py` runs `set_config('app.business_id', <shop>, true)`. Postgres forgets the value
   when the transaction ends, so a pooled connection never carries one shop into another shop's request.
4. **Route runs its queries** without writing any `WHERE business_id = …`.
5. **Postgres filters.** The RLS policies (`migrations/versions/0001…`) only show and accept rows of that
   shop. With no shop set, they show nothing (fail closed).

## 3. Multi-tenancy: RLS vs schema-per-tenant

A **tenant** is one shop. The question is how to keep thousands of small shops' data apart.

| | **Shared tables + row-level security** (chosen) | Schema per tenant | Database per tenant |
|---|---|---|---|
| How | one set of tables; every row has `business_id`; Postgres policies filter rows | each shop gets its own copy of all tables (`shop_123.products`) | each shop gets its own database |
| Isolation strength | strong, enforced by the database itself on every query | stronger (separate objects) | strongest |
| Cost for 1,000s of tiny shops | lowest: one schema, one connection pool | high: 1,000s of schemas, catalog bloat | very high |
| Migrations | run once | run once **per shop**; can fail halfway | per database |
| Onboarding a new shop | insert 1 row: instant | create a schema + all tables | create a database |
| Cross-shop analytics (admin) | simple `GROUP BY business_id` | query every schema | very hard |
| Main risk | a missing policy on a new table | operational complexity | cost and operations |
| How we reduce the risk | test fails if any table with `business_id` lacks forced RLS; app user cannot bypass RLS; composite `(business_id, id)` foreign keys | | |

**Decision: shared tables with PostgreSQL RLS** (details in [ADR 0001](adr/0001-multi-tenancy-rls.md)).
DukaanAI's tenants are many, small and similar, and a shop must be created in seconds during onboarding,
which is the case RLS fits best.

**How isolation is proved** (`tests/test_tenant_isolation.py`, run in CI on every push):
- **Through the API:** list, read, update and delete by id; a `business_id` in the request body; an edited
  token; logging in "into" another shop.
- **Inside Postgres, as the app's own database user:** `SELECT` with no `WHERE`; no shop set; cross-shop
  insert/update/delete; cross-shop foreign keys.
- **Schema check:** every table that has `business_id` must have RLS forced.

## 4. Security

| Concern | Measure |
|---|---|
| Passwords | bcrypt hashes; same answer and same time for unknown email and wrong password |
| Sessions | signed JWT (HS256), 12 h expiry; web cookie `httponly` + `samesite=lax` (+ `secure` outside dev) |
| Roles | owner / staff from the `memberships` table on every request; owner-only routes return 403 |
| Database rights | the app runs as `dukaan_app` (not superuser, `NOBYPASSRLS`); migrations run as `dukaan_admin` |
| Secrets | only in `.env` (git-ignored); `.env.example` has fake values; pre-commit blocks private keys |
| Onboarding timing | start time in a signed ticket, so it cannot be faked |
| AI (planned) | prompts are built only from the current shop's session; the model never gets other shops' rows; owner confirms before AI output changes stock or money |

## 5. Deployment

- **Local / demo:** `docker compose up` starts Postgres (5433) and the app (8016); the app runs migrations on start.
- **CI:** GitHub Actions on every push/PR touching Week 16: ruff lint + format check, pytest against a real
  Postgres (creates its own test database), then a Docker build with a `/health` check.
- **Production (planned):** one small VPS (app + Postgres + nightly jobs) behind HTTPS, daily database
  backups. One server is enough for hundreds of small shops (see the cost doc). Next steps would be a
  managed Postgres and a separate worker for AI jobs.
- **Workflow:** one branch and pull request per step; CI must pass before merging.
