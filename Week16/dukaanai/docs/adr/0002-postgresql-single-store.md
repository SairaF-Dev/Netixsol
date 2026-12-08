# ADR 0002: PostgreSQL 16 as the single data store

- **Status:** accepted
- **Date:** 2026-12-08

## Context

We store relational shop data (products, sales, bills) that must stay consistent: money, stock, links
between tables. We also need flexible fields (onboarding steps, AI extraction results), and later
possibly vector search for the bot. We are one developer with one week, so every extra service costs time.

## Options

1. **PostgreSQL only.**
2. **PostgreSQL + MongoDB** for flexible documents.
3. **Supabase / Firebase** (hosted database with auth built in).
4. **SQLite** (simplest).

## Decision

**PostgreSQL 16 only**, run in Docker locally and in CI. We use:
- tables with constraints for shop data;
- `numeric(12,2)` for money (exact);
- `timestamptz` for times;
- `jsonb` for flexible fields;
- row-level security for tenants (ADR 0001).

If the bot needs semantic search, the `pgvector` extension can be added to the same database instead of
a separate vector store.

## Consequences

- **Good:**
  - one service to run, back up and secure;
  - real transactions (a bill and its stock change succeed or fail together);
  - RLS is built in;
  - CI tests run against the same Postgres version as production.
- **Not chosen:**
  - **SQLite** has no RLS and handles concurrent writes poorly;
  - **MongoDB** would duplicate data and lose foreign keys;
  - **Supabase** is attractive (it uses Postgres RLS too) but adds a vendor and its own auth model that we
    would need to explain and test.
- **Cost:** we write migrations by hand (Alembic, plain SQL). That is also what makes the security rules
  easy to read and explain.
