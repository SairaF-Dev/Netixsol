# DukaanAI

A multi-tenant AI SaaS for Pakistani small shops (boutique, mobile shop, bakery/grocery).
Week 16 final capstone. All data is synthetic; payments are in test mode; no real phone numbers.

## Run it

```bash
cp .env.example .env            # then set JWT_SECRET to a long random value
docker compose up -d --build    # starts Postgres (localhost:5433) and the app (http://localhost:8016)
curl localhost:8016/health      # {"status":"ok","database":"ok"}
```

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
| `scripts/` | Synthetic data generator |
| `tests/` | pytest, including the tenant isolation tests |
| `docs/` | PRD, personas, architecture, ADRs, ER diagram |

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
