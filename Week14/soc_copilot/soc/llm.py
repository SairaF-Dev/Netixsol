"""Small LLM client for any OpenAI-compatible API (Google Gemini, Groq, OpenRouter, ...),
with an on-disk cache and an optional fallback provider.

.env:
    LLM_BASE_URL / LLM_API_KEY / LLM_MODEL                    primary provider
    LLM_FALLBACK_BASE_URL / LLM_FALLBACK_API_KEY / LLM_FALLBACK_MODEL   used when the primary
                                                              is out of quota (402/429) or down
OPENROUTER_API_KEY is still accepted as LLM_API_KEY for backwards compatibility.

* Every call is cached by (model, messages, params) in SQLite, so evaluations are
  reproducible and re-running a notebook costs nothing.
* `ask_json` asks for a JSON object and parses it, tolerating ```json fences.
* The key is read from OPENROUTER_API_KEY in .env and never logged.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time

from openai import OpenAI

from soc import config

# LLM_MODEL may list several models of the primary provider, best first:
#   LLM_MODEL=gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite
# Free tiers give each model its own quota, so when one is rate-limited (429) the next one answers.
MODELS = [m.strip() for m in os.getenv("LLM_MODEL", "google/gemini-2.5-flash").split(",") if m.strip()]
MODEL = MODELS[0]
FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL")
# Gemini 3.x and gpt-oss "think" before answering; the thinking uses max_tokens too. Low effort
# keeps answers fast and cheap on free quotas. Set LLM_REASONING_EFFORT= (empty) to omit it.
REASONING = os.getenv("LLM_REASONING_EFFORT", "low") or None
_CACHE = config.PROCESSED / "llm_cache.sqlite"
_lock = threading.Lock()
_clients: dict[str, OpenAI] = {}


def provider(which: str = "primary") -> dict:
    """base_url / api_key / model of the primary or fallback provider (also used by LangChain)."""
    if which == "fallback":
        return {"base_url": os.getenv("LLM_FALLBACK_BASE_URL"), "api_key": os.getenv("LLM_FALLBACK_API_KEY"),
                "model": FALLBACK_MODEL}
    return {"base_url": os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1"),
            "api_key": os.getenv("LLM_API_KEY") or os.getenv("OPENROUTER_API_KEY"), "model": MODEL}


def has_fallback() -> bool:
    p = provider("fallback")
    return bool(p["base_url"] and p["api_key"] and p["model"])


def client(which: str = "primary") -> OpenAI:
    if which not in _clients:
        p = provider(which)
        if not p["api_key"]:
            raise RuntimeError(f"no API key for the {which} LLM provider (see .env.example)")
        _clients[which] = OpenAI(base_url=p["base_url"], api_key=p["api_key"], timeout=90, max_retries=2)
    return _clients[which]


def cache_model_name(model: str) -> str:
    """Same model via another gateway shares the cache: 'google/gemini-2.5-flash' == 'gemini-2.5-flash'."""
    return model.split("/")[-1]


def _db():
    con = sqlite3.connect(_CACHE)
    con.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT, t REAL)")
    return con


def chat(messages: list[dict], model: str | None = None, temperature: float = 0.0,
         max_tokens: int = 800, use_cache: bool = True) -> str:
    model = model or MODEL
    h = lambda name: hashlib.sha256(json.dumps([name, messages, temperature, max_tokens],
                                               sort_keys=True).encode()).hexdigest()
    key = h(cache_model_name(model))
    if use_cache:
        # also look under the full gateway name (entries written before names were normalised)
        legacy = [h(n) for n in {model, f"google/{cache_model_name(model)}"} if n != cache_model_name(model)]
        with _lock, _db() as con:
            for k in [key, *legacy]:
                row = con.execute("SELECT v FROM cache WHERE k = ?", (k,)).fetchone()
                if row:
                    return row[0]
    chain = [model] + [m for m in MODELS if m != model] if model in MODELS else [model]
    routes = [("primary", m) for m in chain] + ([("fallback", FALLBACK_MODEL)] if has_fallback() else [])
    text, last_err = None, None
    for which, m in routes:
        for attempt in range(3):
            if attempt and getattr(last_err, "status_code", None) == 429 and len(routes) > 1:
                break                                # quota hit: the next model has its own quota
            try:
                extra = {"reasoning_effort": REASONING} if REASONING else {}
                r = client(which).chat.completions.create(model=m, messages=messages, temperature=temperature,
                                                          max_tokens=max_tokens + 1024, **extra)
                text = r.choices[0].message.content or ""
                if not text.strip():                 # all tokens went to thinking: try again / next provider
                    raise RuntimeError(f"empty answer from {m}")
                break
            except Exception as e:
                last_err = e
                code = getattr(e, "status_code", None)
                if code in (401, 402, 403):          # no credit / bad key: retrying will not help
                    break
                time.sleep(2 ** attempt * 2)         # 429 / 5xx / network: back off and retry
        if text is not None:
            break
    if text is None:
        raise last_err
    with _lock, _db() as con:
        con.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (key, text, time.time()))
    return text


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"no JSON object in: {text[:200]}")
    return json.loads(m.group(0))


def ask_json(system: str, user: str, **kw) -> dict:
    text = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], **kw)
    try:
        return parse_json(text)
    except (ValueError, json.JSONDecodeError):
        # one retry with a reminder, uncached so we do not store the bad answer twice
        text = chat([{"role": "system", "content": system}, {"role": "user", "content": user},
                     {"role": "assistant", "content": text},
                     {"role": "user", "content": "Reply with ONLY the JSON object, nothing else."}], **kw)
        return parse_json(text)
