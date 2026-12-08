# ADR 0003: Own authentication: bcrypt passwords, signed JWT, roles read from the database

- **Status:** accepted
- **Date:** 2026-12-08

## Context

Owners and staff log in from phone browsers; the API also needs tokens. A person can belong to more than
one shop, with a role in each (owner or staff). Removing a staff member must take effect immediately.

## Options

1. **Hosted identity provider** (Auth0, Clerk, Supabase Auth, Firebase Auth).
2. **Server sessions** stored in the database.
3. **Own auth: bcrypt + signed JWT**, with membership and role checked in the database on every request.

## Decision

**Option 3.**

- **Passwords:** hashed with bcrypt (8–72 characters). A wrong password and an unknown email get the same
  answer and take the same time.
- **Token:** after login the server issues a JWT (HS256, 12 h) holding only the user id and the shop id,
  signed with `JWT_SECRET`.
- **Where the token travels:** web pages keep it in an `httponly`, `samesite=lax` cookie; the API accepts
  it as a Bearer header or that cookie.
- **Role check:** on every request the guard reads the user's membership and role **from the database**.
  The token alone is never trusted for access.
- **`users` table:** it holds people, not shop data, so it has no RLS. Login must look up the email
  before a shop is known. The API never lists users; it shows only your own profile and your shop's team.

## Consequences

- **Good:** no external service or extra cost; easy to explain; works offline for demos.
- **Good:** removed or demoted staff lose access on their next request, even with an unexpired token
  (tested). An edited token is rejected, and even a valid token for a shop you don't belong to is refused
  (tested).
- **Missing for now:** password reset, email verification, two-factor login, login rate limiting. These are
  needed before real launch and would be easier with a hosted provider. We can move later because the guard
  is one function.
- **Risk:** the `JWT_SECRET` must stay secret and long (it lives only in `.env` / hosting secrets).
