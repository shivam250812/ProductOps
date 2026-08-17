"""Stage 0 — memory-only baseline.

This script prompts the LLM to extract the schema for apps based ENTIRELY
on its pre-training memory, without any fetched documentation. This establishes
the baseline hallucination rate against which we can measure the success of
the evidence gate.
"""
from __future__ import annotations

import asyncio
import sys

from common import (
    OUT, env, gather_limited, load_apps, log, read_json, write_json,
)
from llm import complete_json, flush_spend
from schema import APP_SCHEMA, blank_record

SYSTEM = """\
You are an expert software developer and API researcher cataloguing third-party APIs
so they can be turned into agent toolkits.

For the given app, fill out the JSON schema based ENTIRELY on your existing
knowledge of the API. Do not guess if you are unsure; use "unknown".

ABSOLUTE RULES:
1. `evidence` is required by the schema, but you MUST set ALL `_url` and `_quote`
fields to the empty string "" because you are answering from memory, not from a
document.
2. `auth_methods` and `api_style` are lists. List every one you know they support.
3. Enum fields take one of their listed values verbatim and nothing else.
4. `access` is about whether ONE developer, alone, can reach a working production
API call today without needing a paid plan or talking to sales.
"""

def build_user(app: dict) -> str:
    hdr = [f"APP: {app['name']}", f"CATEGORY: {app['category']}"]
    if app.get("disambiguation"):
        hdr.append(f"IDENTITY NOTE: {app['disambiguation']}")
    return "\n".join(hdr)


def _is_good(rec: dict | None) -> bool:
    """A record worth keeping."""
    if not rec:
        return False
    return not rec.get("notes", "").startswith("Extraction failed")


async def extract_baseline(app: dict, force: bool = False) -> None:
    slug = app["slug"]
    
    # We save baselines to out/baseline/
    out_dir = OUT / "baseline"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{slug}.json"
    
    existing = read_json(out)

    if _is_good(existing) and not force:
        log(f"  {slug:<26} cached baseline (use --force to redo)")
        return

    user = build_user(app)

    try:
        obj = await complete_json(
            kind="baseline", system=SYSTEM, user=user,
            schema=APP_SCHEMA, schema_name="app_record",
        )
    except Exception as e:
        if _is_good(existing):
            log(f"  {slug:<26} FAIL {type(e).__name__} — kept previous good baseline")
            return
        rec = blank_record(app)
        rec["notes"] = f"Extraction failed: {type(e).__name__}: {e}"
        write_json(out, rec)
        log(f"  {slug:<26} FAIL {type(e).__name__}")
        return

    obj.update(slug=slug, name=app["name"], category=app["category"])
    write_json(out, obj)
    log(f"  {slug:<26} ok (baseline) access={obj.get('access')} mcp={obj.get('mcp')}")


async def main() -> None:
    args = sys.argv[1:]
    force = "--force" in args
    only = [a for a in args if not a.startswith("-")]
    apps = [a for a in load_apps() if not only or a["slug"] in only]
    log(f"Baseline (memory-only) extracting {len(apps)} apps"
        + (" (--force: ignoring cache)" if force else "") + "...\n")
    
    await gather_limited([extract_baseline(a, force) for a in apps],
                         limit=int(env("LLM_CONCURRENCY", required=False, default="4")))
    flush_spend()


if __name__ == "__main__":
    asyncio.run(main())
