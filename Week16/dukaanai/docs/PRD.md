# DukaanAI: Product Requirements Document

**Status:** Day 1 · **Owner:** solo developer · **Users:** see [personas.md](personas.md)

## 1. Problem

Millions of small Pakistani shops run on WhatsApp, a notebook and memory. Customers wait hours for
replies, stock runs out, supplier bills are paper, and owners don't know their profit or their best
customers. Existing tools (POS systems, ERPs) are too heavy, too expensive or English-only for a
one-person shop.

## 2. Goal and success measures

DukaanAI is a multi-tenant AI SaaS that any small shop can join in **10 minutes**. It answers customers on
WhatsApp, keeps the books from bill photos, forecasts stock, recommends products, and gives the owner a
business copilot and marketing help.

| Measure | Target | How measured |
|---|---|---|
| Time to onboard a shop | < 10 min (median) | server-side wizard timing ([onboarding_time.md](onboarding_time.md)); Day 1: median 2:38 |
| Data isolation between shops | 0 leaks | isolation tests in CI (API + database level) |
| Bill extraction accuracy | ≥ 90% of fields correct | 30 synthetic bills with ground truth (Day 2) |
| Forecast quality | WAPE lower than seasonal-naive baseline | backtest per product (Day 2) |
| Recommendations | Precision@K higher than "most popular" baseline | held-out purchases (Day 2) |
| WhatsApp reply time | < 10 s for common questions | bot logs (later days) |
| Cost per shop | below the price a shop would pay (PKR 1,500–5,000/month) | [cost_per_business.md](cost_per_business.md) |

**Non-goals (this week):** real payments (test mode only), real phone numbers, a native mobile app,
multi-branch shops, full accounting (tax, payroll), languages other than English and UrduLish.

## 3. User stories and acceptance criteria

Priority uses **MoSCoW**: **M**ust / **S**hould / **C**ould / **W**on't (this week).

| # | As a… | I want to… | so that… | Acceptance criteria | Priority | Day |
|---|---|---|---|---|---|---|
| 1 | new shop owner | sign up and set up my shop in a few steps | I can start today | wizard: shop → account → products → done; median < 10 min measured; works on a phone | **M** | 1 ✅ |
| 2 | shop owner | be sure no other shop can see my data | my prices and customers stay private | every shop table has RLS; tests prove A cannot read/write B through the API or the database | **M** | 1 ✅ |
| 3 | owner | add staff who can't see profit or manage the team | my helper can work safely | roles owner/staff; staff get 403 on owner routes; removed staff lose access at once | **M** | 1 ✅ |
| 4 | owner | add my first products quickly | I don't type everything | starter products per shop type, CSV upload with clear errors, add by hand; no duplicates | **M** | 1 ✅ |
| 5 | owner | upload my product Excel/CSV with any column names | import just works | LLM maps columns; preview before saving; duplicates and invalid rows flagged | **M** | 2 |
| 6 | owner | photograph a handwritten price list | products appear without typing | vision model extracts name + price; owner can edit; accuracy measured on 10 photos | **S** | 2 |
| 7 | owner | photograph a supplier bill | stock and costs update | supplier, date, items, qty, prices, total extracted; total checked against lines; stock changes only after I confirm; field accuracy on 30 bills | **M** | 2 |
| 8 | owner | see a simple profit & loss | I know if I'm making money | monthly sales − cost of goods = gross profit, per month and per product | **M** | 2 |
| 9 | owner | know what to reorder before Eid/sales | I don't run out or overstock | per-product forecast with Eid/sale effects; reorder point; low/dead-stock alerts; WAPE vs baseline | **M** | 2 |
| 10 | owner | know my VIP, regular, at-risk and new customers | I treat them differently | RFM segments with counts and lists | **M** | 2 |
| 11 | owner | suggestions like "phone → cover" | I sell more per customer | frequently-bought-together + personal offers; Precision@K beats popularity | **S** | 2 |
| 12 | owner | one dashboard on my phone | I see everything at a glance | sales, profit, top/slow products, stock alerts, segments; mobile-friendly | **M** | 2 |
| 13 | customer | ask price/stock on WhatsApp in UrduLish and order | I don't wait for the owner | bot answers from live catalogue; creates an order the owner confirms; hands over to a human when unsure | **M** | 3–4 |
| 14 | owner | ask "is mahine sab se zyada munafa kis cheez pe hua?" ("which item made the most profit this month?") | I get answers without reports | copilot answers from my data only (tenant-scoped), shows the numbers it used | **S** | 3–4 |
| 15 | owner | captions and offer messages in Urdu/English | marketing takes minutes | generates post + WhatsApp offer for a product or segment; owner edits before sending | **C** | 3–4 |
| 16 | owner | pay a monthly plan | the service continues | test-mode payments only; plan limits enforced | **C** | 4–5 |
| 17 | owner | voice notes to the bot | I don't have to type | Urdu speech-to-text | **W** | — |
| 18 | owner | several branches in one account | I manage all shops | multi-branch | **W** | — |

## 4. Requirements that apply everywhere

- **Privacy & security:** data scoped by tenant (row-level security), bcrypt passwords, signed tokens, secrets only in `.env`;
  AI calls only ever receive the current shop's data.
- **Honest numbers:** every accuracy or impact number comes from a measured evaluation with a baseline.
- **Language:** UI in simple English; the bot understands UrduLish (Roman Urdu mixed with English).
- **Mobile-first:** every owner page usable on a 360 px phone screen.
- **Cost:** AI cost per shop must stay well below what a shop pays (see cost doc).
- **Synthetic data only;** no real phone numbers; payments in test mode.

## 5. Risks

| Risk | Mitigation |
|---|---|
| LLM reads a bill wrongly and stock goes wrong | owner confirms before stock changes; totals are validated |
| Bot gives a wrong price | answers only from the live catalogue; unknown → hand over to the owner |
| One shop's data reaches another (bug or prompt) | RLS in the database + tests; prompts built only from the current tenant's session |
| AI cost grows with chat volume | small/cheap model for chat, caching, per-shop usage caps |
| Owners don't keep data updated | stock updates automatically from bills and sales |
