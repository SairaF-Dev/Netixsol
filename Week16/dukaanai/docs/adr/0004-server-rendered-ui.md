# ADR 0004: Server-rendered, mobile-first web pages instead of a JavaScript app

- **Status:** accepted
- **Date:** 2026-12-08

## Context

Owners use cheap Android phones, often on slow mobile data; some (like the bakery persona) have little tech
experience. We need onboarding, a dashboard and a few forms this week, built and explained by one developer
who must be able to explain every line.

## Options

1. **React / Next.js single-page app** + the JSON API.
2. **Streamlit** (used in earlier weeks).
3. **Server-rendered HTML** from FastAPI with Jinja templates, plain forms, small CSS, a little JavaScript.

## Decision

**Option 3.**

- **One language:** pages are rendered by FastAPI (Python) with Jinja templates, and every step is a
  normal HTML form (works without JavaScript).
- **Small and offline-friendly:** one small CSS file, mobile-first, with no outside CSS framework or CDN,
  so it also works offline in demos.
- **JSON API stays:** it remains for future mobile apps and for tests.
- **Room for HTMX:** if parts of the dashboard need live updates, HTMX can be added without a build step.

## Consequences

- **Good:**
  - one language (Python) and one deployment;
  - pages are small and fast on 3G;
  - forms work on any phone;
  - pages are easy to test with the same test client as the API (the wizard has end-to-end tests).
- **Not chosen:**
  - **Streamlit** can't do proper multi-tenant login, cookies or mobile forms well;
  - **React** would add a second codebase and build tooling.
- **Cost:** rich interactive charts need some JavaScript later (a small chart library on the dashboard
  page only). Each click is a page load, which is fine for forms but less smooth than a single-page app.
