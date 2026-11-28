"""Check that the LLM providers in .env answer (never prints a key).

    .venv\\Scripts\\python scripts\\check_llm.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from soc import llm  # noqa: E402

for which in ("primary", "fallback"):
    p = llm.provider(which)
    if not (p["api_key"] and p["model"]):
        print(f"{which:8s}: not configured")
        continue
    t = time.time()
    try:
        r = llm.client(which).chat.completions.create(
            model=p["model"], max_tokens=600, temperature=0, reasoning_effort=llm.REASONING,
            messages=[{"role": "user", "content": "Reply with the single word: salam"}])
        print(f"{which:8s}: OK  {p['model']} @ {p['base_url']} -> {(r.choices[0].message.content or '').strip()!r} "
              f"({time.time() - t:.1f}s)")
    except Exception as e:
        print(f"{which:8s}: FAIL {p['model']} @ {p['base_url']} -> {type(e).__name__}: {str(e)[:150]}")
