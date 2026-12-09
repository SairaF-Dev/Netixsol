"""The one place that talks to Gemini (ADR 0005).

    result = ask_json(BillReading, [image_part(jpeg), prompt], feature="bill", session=..., business_id=...)

What this module guarantees:
  - JSON in a fixed shape: Gemini is asked for JSON matching a pydantic model, and the answer is
    checked with that model. A bad answer is retried once; after that we raise LLMError and the
    page lets the owner type the bill in by hand.
  - Usage is logged per shop (llm_usage table): tokens in/out, model, feature. That is how we
    know the real AI cost per shop and can enforce plan limits later.
  - Models come from settings (llm_vision_model, llm_fast_model), never hard-coded in features.
  - Busy / rate-limited answers (free tier: 5 requests a minute per model) are retried up to
    3 times after the wait Gemini asks for. A daily limit is not waited for.
  - Tests never call the real API: they replace the client with `set_client(fake)`.

Prompts must only contain the current shop's data (read through its RLS session), never
another shop's. That rule is followed by the callers (e.g. app/bills.py sends this shop's catalogue).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)


TRANSIENT = ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "504", "DEADLINE_EXCEEDED", "timed out")
MAX_WAITS = 3  # retries after "busy" / "too many requests" answers
MAX_WAIT_SECONDS = 40


def _transient_wait(exc: Exception, attempt: int) -> float | None:
    """Seconds to wait before retrying, or None if the error will not go away by waiting.

    The free Gemini tier allows 5 requests per minute per model; a 429 says how long to wait
    ("Please retry in 27s"). A per-DAY limit does not go away in seconds, so we do not wait for it.
    """
    msg = str(exc)
    if not any(t in msg for t in TRANSIENT) or "PerDay" in msg:
        return None
    asked = re.search(r"retry in ([0-9.]+)s", msg)
    return min(float(asked.group(1)) + 1 if asked else 5.0 * 2**attempt, MAX_WAIT_SECONDS)


class LLMError(RuntimeError):
    """The AI could not give a usable answer (no key, API error, or invalid JSON twice)."""


@dataclass
class Reply:
    text: str
    input_tokens: int
    output_tokens: int


class Client(Protocol):
    def generate(self, model: str, parts: list[Any], schema: type[BaseModel]) -> Reply: ...


class GeminiClient:
    def __init__(self, api_key: str, timeout_s: int):
        from google import genai  # imported here so tests and tools without the key do not need it
        from google.genai import types

        self._types = types
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_s * 1000))

    def generate(self, model: str, parts: list[Any], schema: type[BaseModel]) -> Reply:
        response = self._client.models.generate_content(
            model=model,
            contents=parts,
            config=self._types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0,  # reading a bill is not creative writing: same image, same answer
            ),
        )
        usage = response.usage_metadata
        return Reply(
            text=response.text or "",
            input_tokens=(usage and usage.prompt_token_count) or 0,
            output_tokens=(usage and usage.candidates_token_count) or 0,
        )


def image_part(data: bytes, mime_type: str = "image/jpeg") -> Any:
    from google.genai import types

    return types.Part.from_bytes(data=data, mime_type=mime_type)


_client: Client | None = None


def set_client(client: Client | None) -> None:
    """Tests (and the evaluation tool) put a fake or recording client here."""
    global _client
    _client = client


def get_client() -> Client:
    global _client
    if _client is None:
        settings = get_settings()
        if not settings.gemini_api_key:
            raise LLMError("No Gemini API key: set GEMINI_API_KEY in .env")
        _client = GeminiClient(settings.gemini_api_key, settings.llm_timeout_seconds)
    return _client


def _log(
    session: Session | None, business_id, feature: str, model: str, reply: Reply | None, ok: bool
) -> None:
    if session is None or business_id is None:
        return
    session.execute(
        text(
            "INSERT INTO llm_usage (business_id, feature, model, input_tokens, output_tokens, ok) "
            "VALUES (:b, :f, :m, :i, :o, :ok)"
        ),
        {
            "b": str(business_id),
            "f": feature,
            "m": model,
            "i": reply.input_tokens if reply else 0,
            "o": reply.output_tokens if reply else 0,
            "ok": ok,
        },
    )


def ask_json(
    schema: type[T],
    parts: list[Any],
    *,
    feature: str,
    model: str | None = None,
    session: Session | None = None,
    business_id=None,
) -> tuple[T, dict]:
    """Ask for JSON in the shape of `schema`. Returns (parsed answer, info about the call)."""
    model = model or get_settings().llm_vision_model
    client = get_client()
    last_error = ""
    started = time.perf_counter()
    tokens_in = tokens_out = 0
    for attempt in (1, 2):
        waits = 0
        while True:
            try:
                reply = client.generate(model, parts, schema)
                break
            except Exception as exc:  # network, quota, timeout ...
                wait = _transient_wait(exc, waits)
                if wait is None or waits >= MAX_WAITS:
                    _log(session, business_id, feature, model, None, ok=False)
                    raise LLMError(f"AI service error: {exc}") from exc
                waits += 1
                time.sleep(wait)
        tokens_in += reply.input_tokens
        tokens_out += reply.output_tokens
        try:
            parsed = schema.model_validate_json(reply.text)
        except ValidationError as exc:
            _log(session, business_id, feature, model, reply, ok=False)
            last_error = str(exc).splitlines()[0]
            continue
        _log(session, business_id, feature, model, reply, ok=True)
        info = {
            "model": model,
            "attempts": attempt,
            "seconds": round(time.perf_counter() - started, 1),
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
        }
        return parsed, info
    raise LLMError(f"AI answer was not valid twice: {last_error}")
