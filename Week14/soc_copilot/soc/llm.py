"""Small LLM client for OpenRouter (OpenAI-compatible API), with an on-disk cache.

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

MODEL = os.getenv("LLM_MODEL", "google/gemini-2.5-flash")
_CACHE = config.PROCESSED / "llm_cache.sqlite"
_lock = threading.Lock()
_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        key = os.getenv("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not set (copy .env.example to .env)")
        _client = OpenAI(base_url=os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1"), api_key=key,
                         timeout=90, max_retries=3)
    return _client


def _db():
    con = sqlite3.connect(_CACHE)
    con.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT, t REAL)")
    return con


def chat(messages: list[dict], model: str | None = None, temperature: float = 0.0,
         max_tokens: int = 800, use_cache: bool = True) -> str:
    model = model or MODEL
    key = hashlib.sha256(json.dumps([model, messages, temperature, max_tokens], sort_keys=True).encode()).hexdigest()
    if use_cache:
        with _lock, _db() as con:
            row = con.execute("SELECT v FROM cache WHERE k = ?", (key,)).fetchone()
        if row:
            return row[0]
    for attempt in range(4):
        try:
            r = client().chat.completions.create(model=model, messages=messages, temperature=temperature,
                                                 max_tokens=max_tokens)
            text = r.choices[0].message.content or ""
            break
        except Exception as e:                       # rate limit / transient upstream error
            if attempt == 3:
                raise
            time.sleep(2 ** attempt * 2)
            last = e  # noqa: F841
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
