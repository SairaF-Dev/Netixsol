# Architecture Decision Records

Each ADR records one important decision: the situation, the options, what we chose, and what it costs us.

| # | Decision | Status |
|---|---|---|
| [0001](0001-multi-tenancy-rls.md) | Multi-tenancy with shared tables + PostgreSQL row-level security | accepted |
| [0002](0002-postgresql-single-store.md) | PostgreSQL 16 as the only data store | accepted |
| [0003](0003-auth-jwt-db-roles.md) | Own auth: bcrypt, signed JWT, roles read from the database | accepted |
| [0004](0004-server-rendered-ui.md) | Server-rendered, mobile-first pages instead of a JavaScript app | accepted |
| [0005](0005-llm-provider-gemini.md) | Gemini behind one small interface, tenant-scoped prompts | accepted |
