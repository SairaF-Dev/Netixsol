"""Gemini structured LLM parser for messy Pakistani/Lahore addresses with persistent cache."""

from __future__ import annotations

import json
import re
import time
from typing import Sequence
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from raftar.config import settings


class ParsedAddress(BaseModel):
    """Structured components extracted from a normalized Lahore address."""

    house: str | None = Field(default=None, description="House, plot, or flat identifier e.g. '14-B'")
    street: str | None = Field(default=None, description="Street or lane identifier e.g. 'Street 7'")
    block: str | None = Field(default=None, description="Block, sector, or phase e.g. 'Block G1' or 'Sector Y'")
    area: str | None = Field(default=None, description="Neighborhood/society name in Lahore e.g. 'Johar Town'")
    landmark: str | None = Field(default=None, description="Clean nearby landmark/POI name without 'Near'/'Opposite'")


class _BatchItem(BaseModel):
    idx: int
    house: str | None = None
    street: str | None = None
    block: str | None = None
    area: str | None = None
    landmark: str | None = None


class _BatchResponse(BaseModel):
    items: list[_BatchItem]


SYSTEM_INSTRUCTION = """You parse messy Pakistani / Lahore delivery addresses into clean structured fields.
Rules:
1. `house`: only the house/plot number (e.g. '24-B'), omit words like 'House'.
2. `street`: standardized as 'Street <num/name>' if present.
3. `block`: standardized as 'Block <X>' or 'Sector <X>' or sub-area name if present.
4. `area`: canonical Lahore locality/town name (e.g. 'Johar Town', 'Gulberg III', 'DHA Phase 5', 'Model Town').
5. `landmark`: ONLY the clean proper name of the landmark/mosque/school/market/park, stripping relational prepositions like 'Near', 'Opposite', 'Behind'.
Return one item per input `idx`."""


def heuristic_parse_address(normalized_text: str) -> ParsedAddress:
    """Fast regex parser used as offline fallback in unit tests when LLM is disabled."""
    house_m = re.search(r"\bHouse\s+([A-Za-z0-9\-/]+)", normalized_text, re.I)
    street_m = re.search(r"\bStreet\s+([A-Za-z0-9\-]+)", normalized_text, re.I)
    block_m = re.search(r"\b((?:Block|Sector)\s+[A-Za-z0-9\-]+)", normalized_text, re.I)
    lm_m = re.search(
        r"\b(?:Near|Opposite|Behind)\s+([^,;()]+)",
        normalized_text,
        re.I,
    )
    parts = [p.strip() for p in re.split(r"[,;()]+", normalized_text) if p.strip()]
    area = None
    for p in reversed(parts):
        if p.lower() != "lahore" and not re.search(r"\b(House|Street|Near|Opposite|Behind)\b", p, re.I):
            # Strip leading block if merged
            cleaned = re.sub(r"^(?:Block|Sector)\s+[A-Za-z0-9\-]+\s*", "", p, flags=re.I).strip()
            if cleaned:
                area = cleaned
                break

    return ParsedAddress(
        house=house_m.group(1) if house_m else None,
        street=f"Street {street_m.group(1)}" if street_m else None,
        block=block_m.group(1) if block_m else None,
        area=area,
        landmark=lm_m.group(1).strip() if lm_m else None,
    )


class GeminiAddressParser:
    """Batched Gemini structured parser with local JSON disk cache."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        use_llm: bool = True,
    ) -> None:
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.model_name = model_name or settings.gemini_model
        self.use_llm = use_llm and bool(self.api_key) and self.api_key != "your_gemini_api_key_here"
        self.cache_path = settings.cache_dir / "gemini_parsed_cache.json"
        self._cache: dict[str, dict] = self._load_cache()
        self._client = (
            genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(
                    timeout=30_000,
                    retry_options=types.HttpRetryOptions(attempts=2),
                ),
            )
            if self.use_llm
            else None
        )
        self._model_cascade = list(
            dict.fromkeys(
                [
                    self.model_name,
                    "gemini-3.7-flash",
                    "gemini-3.6-flash",
                    "gemini-3.5-flash",
                    "gemini-3.5-flash-lite",
                ]
            )
        )

    def _load_cache(self) -> dict[str, dict]:
        if self.cache_path.exists():
            try:
                return json.loads(self.cache_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
        return {}

    def _save_cache(self) -> None:
        self.cache_path.write_text(
            json.dumps(self._cache, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def parse_batch(
        self,
        normalized_addresses: Sequence[str],
        batch_size: int = 25,
    ) -> list[ParsedAddress]:
        """Parse a sequence of normalized addresses via Gemini structured output + cache."""
        missing = [addr for addr in normalized_addresses if addr not in self._cache]

        if missing and self._client is not None:
            print(
                f"[Gemini Parser] Parsing {len(missing)} uncached addresses via {self.model_name} "
                f"(batches of {batch_size})..."
            )
            for start in range(0, len(missing), batch_size):
                chunk = missing[start : start + batch_size]
                prompt_lines = [f"{i}: {addr}" for i, addr in enumerate(chunk)]
                prompt = "Parse these Lahore addresses:\n" + "\n".join(prompt_lines)

                parsed_ok = False
                last_exc: Exception | None = None
                for candidate_model in self._model_cascade:
                    try:
                        resp = self._client.models.generate_content(
                            model=candidate_model,
                            contents=prompt,
                            config=types.GenerateContentConfig(
                                system_instruction=SYSTEM_INSTRUCTION,
                                temperature=0.0,
                                response_mime_type="application/json",
                                response_schema=_BatchResponse,
                            ),
                        )
                        parsed_batch = _BatchResponse.model_validate_json(resp.text)
                        by_idx = {item.idx: item for item in parsed_batch.items}
                        for i, addr in enumerate(chunk):
                            if i in by_idx:
                                it = by_idx[i]
                                self._cache[addr] = {
                                    "house": it.house,
                                    "street": it.street,
                                    "block": it.block,
                                    "area": it.area,
                                    "landmark": it.landmark,
                                    "parser": candidate_model,
                                }
                            else:
                                fb = heuristic_parse_address(addr)
                                self._cache[addr] = {**fb.model_dump(), "parser": "heuristic_fallback"}
                        self._save_cache()
                        print(
                            f"  [Gemini Parser] Batch {start // batch_size + 1} ({len(chunk)} addrs) parsed via {candidate_model}",
                            flush=True,
                        )
                        parsed_ok = True
                        break
                    except Exception as exc:
                        last_exc = exc
                        print(f"  [Gemini cascade] {candidate_model} unavailable ({type(exc).__name__}), trying next...", flush=True)
                        time.sleep(1.5)

                if not parsed_ok:
                    raise RuntimeError(f"All Gemini cascade models failed: {last_exc}") from last_exc

        results: list[ParsedAddress] = []
        for addr in normalized_addresses:
            if addr in self._cache:
                cached = self._cache[addr]
                results.append(
                    ParsedAddress(
                        house=cached.get("house"),
                        street=cached.get("street"),
                        block=cached.get("block"),
                        area=cached.get("area"),
                        landmark=cached.get("landmark"),
                    )
                )
            else:
                results.append(heuristic_parse_address(addr))
        return results
