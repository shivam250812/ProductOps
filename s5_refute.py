"""Stage E — Adversarial refute pass.

This stage takes the gated output and asks a second LLM (the JUDGE model) to
try to disprove the extracted claims. It provides the LLM with the documentation
text and the current extracted claims, and asks it to find verbatim quotes that
contradict or expand upon the claims (e.g., finding a hidden approval wall for
an API that was marked self-serve).
"""
from __future__ import annotations

import asyncio
import sys

from common import (
    OUT, env, gather_limited, load_apps, load_doc, log, read_json, write_json,
)
from llm import complete_json, flush_spend
from s3_extract import build_user

SYSTEM = """\
You are an adversarial reviewer. Your job is to disprove or expand upon the \
claims extracted by a previous researcher.

You will be given the original documentation text and the researcher's claims.
Your goal is to find VERBATIM quotes in the text that PROVE the researcher was \
wrong or incomplete.

Examples of refutations:
- They claimed `auth_methods` is ONLY `["oauth2"]`, but you find a quote about `api_key`.
- They claimed `access` is `self_serve`, but you find a quote saying "You must contact sales to get a production API key."
- They claimed `mcp` is `none`, but you find a quote about "Model Context Protocol".

If you find a valid refutation, output it. If the researcher's claims are perfectly \
accurate and there is no contradictory evidence, output an empty list.

ABSOLUTE RULES:
1. Every refutation MUST include a VERBATIM `quote` copied character-for-character \
from the source text. Paraphrasing is strictly forbidden.
2. The `url` must be EXACTLY one of the source URLs listed.
3. If you cannot find a verbatim quote contradicting the claim, do NOT emit a refutation.
"""

REFUTE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["refutations"],
    "properties": {
        "refutations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["field", "new_value", "url", "quote", "reason"],
                "properties": {
                    "field": {
                        "type": "string", 
                        "enum": ["auth_methods", "auth_extra_gate", "access", "api_style", "surface_breadth", "mcp"]
                    },
                    "new_value": {"type": "string"},
                    "url": {"type": "string"},
                    "quote": {"type": "string"},
                    "reason": {"type": "string"}
                }
            }
        }
    }
}


async def refute_app(app: dict, force: bool = False) -> None:
    slug = app["slug"]
    gated_out = OUT / "gated" / f"{slug}.json"
    refuted_out = OUT / "refuted" / f"{slug}.json"
    
    gated_rec = read_json(gated_out)
    if not gated_rec:
        log(f"  {slug:<26} SKIP (no gated output)")
        return

    existing = read_json(refuted_out)
    if existing and not force:
        log(f"  {slug:<26} cached refuted (use --force to redo)")
        return

    # Only run refute if there are substantive claims to refute.
    pass_count = gated_rec.get("gate_summary", {}).get("PASS", 0)
    if pass_count == 0:
        write_json(refuted_out, gated_rec)
        log(f"  {slug:<26} SKIP (0 passed claims to refute)")
        return

    docs_user, _ = build_user(app)
    
    # Show the current claims to the model
    claims = {
        k: v for k, v in gated_rec.items() 
        if k in ["auth_methods", "auth_extra_gate", "access", "api_style", "surface_breadth", "mcp"]
    }
    
    user_prompt = f"{docs_user}\n\n--- RESEARCHER CLAIMS TO REFUTE ---\n{claims}"

    try:
        # Use MODEL_JUDGE for the refute pass
        obj = await complete_json(
            kind="judge", system=SYSTEM, user=user_prompt,
            schema=REFUTE_SCHEMA, schema_name="refutation_list",
        )
    except Exception as e:
        log(f"  {slug:<26} FAIL {type(e).__name__}: {str(e)}")
        return

    refutations = obj.get("refutations", [])
    
    # We apply the refutations by pushing the field to 'needs_human' and storing the dispute
    if refutations:
        gated_rec.setdefault("disputes", []).extend(refutations)
        for ref in refutations:
            if ref["field"] not in gated_rec.get("needs_human", []):
                gated_rec.setdefault("needs_human", []).append(ref["field"])
    
    # Ensure directory exists
    refuted_out.parent.mkdir(parents=True, exist_ok=True)
    write_json(refuted_out, gated_rec)
    
    n_ref = len(refutations)
    log(f"  {slug:<26} ok  ({n_ref} refutations found)")


async def main() -> None:
    args = sys.argv[1:]
    force = "--force" in args
    only = [a for a in args if not a.startswith("-")]
    apps = [a for a in load_apps() if not only or a["slug"] in only]
    log(f"Adversarial Refute on {len(apps)} apps"
        + (" (--force: ignoring cache)" if force else "") + "...\n")
    
    (OUT / "refuted").mkdir(parents=True, exist_ok=True)
    
    await gather_limited([refute_app(a, force) for a in apps],
                         limit=int(env("LLM_CONCURRENCY", required=False, default="4")))
    flush_spend()


if __name__ == "__main__":
    asyncio.run(main())
