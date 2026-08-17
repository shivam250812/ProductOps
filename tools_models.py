"""Resolve real OpenRouter model slugs + live prices. Run: make models

Model IDs are never hardcoded in this repo. OpenRouter slugs are not the same
strings as first-party model IDs, and a guessed slug is a silent 404 at request
time, so we read them from the source and paste verified values into .env.
"""
from __future__ import annotations

import asyncio
import sys

from common import env, log, new_client

SHOW = sys.argv[1] if len(sys.argv) > 1 else ""


async def main() -> None:
    base = env("OPENROUTER_BASE_URL", required=False,
               default="https://openrouter.ai/api/v1")
    async with new_client() as c:
        r = await c.get(f"{base}/models", timeout=60)
        r.raise_for_status()
        models = r.json().get("data", [])

    rows = []
    for m in models:
        mid = m.get("id", "")
        if SHOW and SHOW.lower() not in mid.lower():
            continue
        p = m.get("pricing") or {}
        try:
            pin = float(p.get("prompt") or 0) * 1e6
            pout = float(p.get("completion") or 0) * 1e6
        except (TypeError, ValueError):
            pin = pout = 0.0
        rows.append((mid, pin, pout, m.get("context_length") or 0))

    rows.sort(key=lambda r: r[0])
    log(f"{'slug':<52} {'$/Mtok in':>10} {'$/Mtok out':>11} {'ctx':>10}")
    log("-" * 88)
    for mid, pin, pout, ctx in rows:
        log(f"{mid:<52} {pin:>10.2f} {pout:>11.2f} {ctx:>10,}")

    log(f"\n{len(rows)} models shown"
        + (f" (filtered by '{SHOW}')" if SHOW else "")
        + ".\n"
        "Pick two and paste the EXACT slugs into .env:\n"
        "  MODEL_EXTRACT=  <- cheap/fast; runs on all 100 every pass\n"
        "  MODEL_JUDGE=    <- stronger; runs only on disputes\n\n"
        "Tip: `make models FILTER=claude` to narrow the list.")


if __name__ == "__main__":
    asyncio.run(main())
