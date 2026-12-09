# Cost per business per month

How much it costs **us** to run DukaanAI for one shop for one month, and what that means for the price.

The tables come from `python -m tools.cost_model --write`. Every usage number and price is an assumption
written at the top of [tools/cost_model.py](../tools/cost_model.py), so anyone can check or change it.

> **Prices.** These come from public, mostly third-party price pages (Dec 2026). Sources disagree, so the
> model uses the higher numbers we found. Check them against the official pages before quoting:
> [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing),
> [WhatsApp Business pricing](https://developers.facebook.com/docs/whatsapp/pricing),
> [Hetzner Cloud](https://www.hetzner.com/cloud). Exchange rate assumed: 1 USD = 280 PKR.

**A "medium" shop** (like the personas) is assumed to have per month:
- 30 WhatsApp chats a day, with 4 bot replies each;
- 30 supplier bills;
- 60 owner questions to the copilot;
- 20 marketing captions;
- 10 orders a day.

<!-- cost-tables:start -->
## 1. AI cost per shop per month

| Feature | Model class | Calls | Tokens in / out per call | Cost | Assumption |
|---|---|---:|---:|---:|---|
| WhatsApp bot replies | lite | 3,600 | 1,500 / 150 | $2.97 (PKR 832) | 30 chats/day x 4 replies; prompt = instructions + matching products + recent messages |
| Supplier bill photos | lite | 30 | 2,000 / 400 | $0.05 (PKR 13) | 30 bills/month; Lite = Flash accuracy (bill_eval.md) |
| Price-list photos / CSV mapping | lite | 5 | 2,000 / 800 | $0.01 (PKR 4) | few imports; Lite read all (import_eval.md) |
| Owner copilot questions | flash | 60 | 3,000 / 400 | $0.45 (PKR 126) | 2 questions/day; data summary in, answer out |
| Marketing captions | lite | 20 | 800 / 400 | $0.02 (PKR 7) | 5 posts/week |
| **Total AI** | | | | **$3.51 (PKR 982)** | |

## 2. Total per shop, depending on how many shops share the server

| Shops on the platform | AI | Server share + storage | WhatsApp order updates (outside the window) | **Our cost per shop** | + optional marketing messages (passed on to the shop) |
|---:|---:|---:|---:|---:|---:|
| 50 | $3.51 (PKR 982) | $0.55 (PKR 154) | $2.25 (PKR 630) | **$6.31 (PKR 1,766)** | $9.46 (PKR 2,649) |
| 200 | $3.51 (PKR 982) | $0.17 (PKR 49) | $2.25 (PKR 630) | **$5.93 (PKR 1,661)** | $9.46 (PKR 2,649) |
| 1000 | $3.51 (PKR 982) | $0.08 (PKR 21) | $2.25 (PKR 630) | **$5.83 (PKR 1,633)** | $9.46 (PKR 2,649) |

This is **scenario A** (Meta's published rule: replies inside the 24-hour window are free).

**Scenario B** (every bot reply charged at 0.015 USD): add **$54.00 (PKR 15,120)** per shop per month for 3,600 replies. That would be the biggest cost by far and more than a small shop would pay.

<!-- cost-tables:end -->

## What this means

- **Scenario A (expected):** about **PKR 1,650–1,800 per shop per month** (bills on Flash-Lite since Day 2).
  - Personas would pay PKR 1,500–5,000, so a plan around **PKR 3,000/month** leaves a healthy margin.
  - The bakery owner's limit (PKR 1,500–2,500) needs a cheaper "lite" plan with fewer bot chats.
- **The WhatsApp bot is the biggest AI cost** (~80% of AI). Ways to keep it down:
  - answer common questions (price, stock, timing) from the database **without** an LLM call;
  - keep prompts short (send only matching products, not the whole catalogue);
  - use prompt caching for the fixed instructions;
  - cap chats per plan.
- **Scenario B is the main business risk.** If every bot reply were charged at Meta's Pakistan utility rate,
  WhatsApp alone would cost about PKR 15,000 per shop per month. Before launch we must confirm Meta's
  current rule for Pakistan. If replies are charged:
  - put a message allowance in the price and charge for extra messages;
  - send fewer, longer replies;
  - offer a web chat link as an alternative channel.
- **Servers are cheap** once shared (under PKR 160 per shop even with only 50 shops).
  - Forecasting and recommendations run as nightly jobs on the same server, with no per-call cost.
- **Marketing messages are passed on:** they are optional and charged per message by Meta, so they are
  billed to the shop as usage rather than included in the plan.
