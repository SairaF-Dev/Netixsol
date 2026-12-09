# ADR 0005: Gemini as the LLM provider, behind one small interface, with tenant-scoped prompts

- **Status:** accepted (implementation starts Day 2)
- **Date:** 2026-12-08

## Context

AI features need:
- **vision:** reading bill photos and handwritten price lists;
- **structured JSON output:** extraction and CSV column mapping;
- **UrduLish conversation:** the WhatsApp bot and the owner copilot;
- **short marketing text.**

Cost per shop must stay low (see [cost_per_business.md](../cost_per_business.md)). The developer already
has a Gemini API key and used Gemini in an earlier week. Data of one shop must never reach a prompt for
another shop.

## Options

1. **Gemini** (Flash-Lite class for chat and captions, Flash class for vision and copilot).
2. **OpenAI GPT models.**
3. **Anthropic Claude models.**
4. **Self-hosted open model + OCR** (e.g. Tesseract plus a local LLM).

## Decision

**Gemini, called through one small module** (`app/llm.py`, Day 2). The module:

- **Model choice:** picks the model class per task (cheap one for chat/captions, stronger one for
  vision/copilot) from settings, so models can be changed without code changes.
- **Structured output:** asks for JSON matching a schema and validates it with pydantic; invalid output
  is retried once, then shown to the owner for manual entry.
- **Tenant-scoped prompts:** prompts are built only from data read through the current shop's
  database session (RLS applies), never from other shops.
- **Usage log:** it records tokens per shop, for cost tracking and plan limits.
- **No silent changes:** AI output never changes stock or money directly. The owner confirms (bills) or
  reviews (imports) first.

## Consequences

- **Good:** one provider covers vision, JSON and text; low price for Flash-Lite class models; the key
  already exists.
- **Measured quality:** accuracy is measured against our ground truth (10 price-list photos, 30 bills)
  with a baseline, so a later switch to another provider can be compared on the same tests.
- **Risks:**
  - **External service:** prices and model names change often, so models are set in config, not code.
  - **Data leaves our server:** data sent to an external API is subject to its terms. We only send
    synthetic data this week; for real shops we'd use a paid tier that does not train on inputs.
- **Not chosen:**
  - **Self-hosted models** are cheaper per call but need a GPU server and are weaker on messy handwriting
    and UrduLish.
  - **OpenAI / Claude** would work equally well through the same interface.

## Update (Day 2, 2026-12-09): what the bill test changed

- **Flash-Lite, not Flash, reads bills.** On the bills both models read, `gemini-3.5-flash-lite` was exactly as
  accurate as `gemini-3.5-flash` (every field right), about 6x faster and cheaper (see [bill_eval.md](../bill_eval.md)). The model is a
  setting (`LLM_VISION_MODEL`), so this was a config change, not a code change.
- **Free tier limits are real:** 5 requests a minute and 20 a day per model for Flash. `app/llm.py` waits
  and retries when Gemini says "retry in N s", but never waits for a daily limit. A real launch needs the
  paid tier (it is also the tier that does not train on our inputs).
- **The AI copies, our code decides.** The model once swapped day and month in a date. Now it returns the
  date as printed, and `app/bills.py` reads it day-first; totals are checked in Python, not by the AI.
