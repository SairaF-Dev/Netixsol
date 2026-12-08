# ADR 0001: Multi-tenancy with shared tables and PostgreSQL row-level security

- **Status:** accepted
- **Date:** 2026-12-08

## Context

DukaanAI serves many small shops (tenants) from one app. Each shop's products, customers, sales and bills
must never be visible to another shop, including through a bug in our code or a confused AI prompt.

The shops are small (hundreds of products, thousands of sales) and similar in shape. A new shop must be
ready within seconds during onboarding, and we must run cheaply on one server.

## Options

1. **Shared tables + `business_id` filter in application code only.** Simple, but one forgotten `WHERE`
   leaks data.
2. **Shared tables + PostgreSQL row-level security (RLS).** The database adds the shop filter to every query.
3. **Schema per tenant.** Each shop gets its own copy of all tables.
4. **Database per tenant.**

## Decision

**Option 2: shared tables with RLS, enabled and FORCED on every shop table.**

- **Shop setting:** the app sets the current shop per transaction with
  `set_config('app.business_id', …, true)`, which is reset when the transaction ends.
- **Policies:** each table has `USING (business_id = app_current_business())` and a matching
  `WITH CHECK`; with no shop set, they return no rows.
- **Limited database user:** the app connects as `dukaan_app`, which is not a superuser and has
  `NOBYPASSRLS`.
- **Same-shop foreign keys:** composite foreign keys `(business_id, id)` stop rows of two shops from
  being linked.

## Consequences

- **Good:** isolation is enforced by Postgres, not by remembering to filter. A shop is created by inserting
  one row. Migrations run once. One connection pool serves all shops. Admin analytics stay simple.
- **Risk:** a new table without a policy would be unprotected. This is covered by a CI test that fails if any
  table with a `business_id` column lacks forced RLS and a policy.
- **Risk:** superusers bypass RLS. Superuser rights are used only for migrations, seeding cleanup and
  test checks, never by the running app.
- **Trade-off:** `users` has no RLS (see ADR 0003).
- **Later:** a very large tenant could be moved to its own database if it ever needs it.
