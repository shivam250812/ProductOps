"""Stage C — extract the schema from fetched text ONLY.

The system prompt's whole job is to make memory-answering unattractive and
`unknown` safe. The gate (s4) is what actually enforces it; this stage just tries
to make the gate's job easy.
"""
from __future__ import annotations

import asyncio
import hashlib
import sys

from common import (
    OUT, env, gather_limited, load_apps, load_doc, log, normalize, read_json,
    read_manifest, write_json,
)
from llm import complete_json, flush_spend
from schema import APP_SCHEMA, blank_record

PER_DOC_CHARS = 14_000          # keep ~6 docs inside a sane context
MAX_DOCS = 6

SYSTEM = """\
You are a research analyst cataloguing third-party APIs so they can be turned \
into agent toolkits.

ABSOLUTE RULES:

1. Answer ONLY from the SOURCES given in the user message. You have no other \
knowledge for this task. If the sources do not say it, you do not know it.

2. `evidence` is a FLAT object of plain strings. For each field X it holds exactly \
two keys, `X_url` and `X_quote` — no nesting, no lists, no numbers, no \
`confidence`. Every `X_quote` must be copied VERBATIM — character for character — \
from one of the sources, and `X_url` must be EXACTLY one of the source URLs listed. \
Do not paraphrase, tidy, translate, re-punctuate, or join fragments with "...". \
Your quotes are checked mechanically against the source text; a paraphrase is \
recorded as a hallucination.

3. If you cannot find a verbatim quote supporting a field, set that field to \
"unknown" and set both `X_url` and `X_quote` to the empty string "". This is the \
CORRECT answer and costs you nothing. A confident guess is the only real failure \
mode here.

3b. `one_liner`, `verdict`, `blocker` and `notes` are TOP-LEVEL keys — never put \
them inside `evidence`. Enum fields take one of their listed values verbatim and \
nothing else: never a sentence of prose in an enum field.

4. `auth_methods` and `api_style` are lists. Many APIs have several — e.g. a \
static API key for server-to-server AND OAuth2 for third-party apps. List every \
one the sources document.

5. `mcp`: "official" ONLY if a source on the vendor's own domain documents an MCP \
server. A third-party GitHub repository is "community". If no source mentions \
MCP, answer "none" — but if you simply had no page that would have covered it, \
answer "unknown".

6. `access` is about whether ONE developer, alone, can reach a working production \
API call today. Watch for the trap where signup is free but production calls need \
a separately-approved token, an app review, or an allowlist — that is \
`auth_extra_gate`, and it usually means `access` is not `self_serve`.

7. If the sources appear to describe a DIFFERENT company than the one named, say \
so in `notes` and mark fields "unknown" rather than describing the wrong product.
"""


def build_user(app: dict) -> tuple[str, int]:
    man = read_manifest(app["slug"])
    usable = [u for u, m in man.items() if m.get("status", 0) // 100 == 2]
    # Longest first: the substantial reference pages carry the most evidence.
    usable.sort(key=lambda u: -man[u].get("bytes", 0))

    # Dedupe by CONTENT, not URL. Single-page apps serve byte-identical HTML for
    # /docs, /api, /pricing, /developers... (fanbasis returned the same 5118 bytes
    # for all 10 candidates). Without this, "6 sources" is one page six times:
    # wasted context, and a false impression of corroboration across pages.
    blocks, seen, kept = [], set(), []
    for u in usable:
        body = load_doc(app["slug"], u)[:PER_DOC_CHARS]
        h = hashlib.sha256(normalize(body).encode("utf-8")).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        kept.append(u)
        blocks.append(f"--- SOURCE URL: {u} ---\n{body}\n--- END SOURCE ---")
        if len(kept) >= MAX_DOCS:
            break
    usable = kept

    hdr = [f"APP: {app['name']}", f"CATEGORY: {app['category']}"]
    if app.get("disambiguation"):
        hdr.append(f"IDENTITY NOTE: {app['disambiguation']}")
    hdr.append(
        f"\nThe ONLY admissible source URLs are:\n"
        + "\n".join(f"  - {u}" for u in usable)
    )

    return "\n".join(hdr) + "\n\n" + "\n\n".join(blocks), len(usable)


def _is_good(rec: dict | None) -> bool:
    """A record worth keeping: real docs behind it and no failure note."""
    if not rec:
        return False
    return rec.get("_ndocs", 0) > 0 and not rec.get("notes", "").startswith(
        ("Extraction failed", "No fetchable documentation")
    )


async def extract(app: dict, force: bool = False) -> None:
    slug = app["slug"]
    out = OUT / "extract" / f"{slug}.json"
    existing = read_json(out)

    # Resumable by default. A 100-app run on a rate-limited free tier will be
    # interrupted; re-running must not re-spend on work already done.
    if _is_good(existing) and not force:
        log(f"  {slug:<26} cached (use --force to redo)")
        return

    user, ndocs = build_user(app)
    if ndocs == 0:
        rec = blank_record(app)
        rec["notes"] = "No fetchable documentation. Nothing was extracted."
        rec["_ndocs"] = 0
        write_json(out, rec)
        log(f"  {slug:<26} SKIP (0 docs)")
        return

    try:
        obj = await complete_json(
            kind="extract", system=SYSTEM, user=user,
            schema=APP_SCHEMA, schema_name="app_record",
        )
    except Exception as e:
        # NEVER clobber a good record with a failure. A transient 429 on a re-run
        # must not destroy a successful extraction from an earlier pass.
        if _is_good(existing):
            log(f"  {slug:<26} FAIL {type(e).__name__} — kept previous good record")
            return
        rec = blank_record(app)
        rec["notes"] = f"Extraction failed: {type(e).__name__}: {e}"
        rec["_ndocs"] = ndocs
        write_json(out, rec)
        log(f"  {slug:<26} FAIL {type(e).__name__}")
        return

    obj.update(slug=slug, name=app["name"], category=app["category"], _ndocs=ndocs)
    write_json(out, obj)
    log(f"  {slug:<26} ok  ({ndocs} docs)  access={obj['access']}  mcp={obj['mcp']}")


async def main() -> None:
    args = sys.argv[1:]
    force = "--force" in args
    only = [a for a in args if not a.startswith("-")]
    apps = [a for a in load_apps() if not only or a["slug"] in only]
    log(f"Extracting {len(apps)} apps"
        + (" (--force: ignoring cache)" if force else "") + "...\n")
    await gather_limited([extract(a, force) for a in apps],
                         limit=int(env("LLM_CONCURRENCY", required=False, default="4")))
    flush_spend()


if __name__ == "__main__":
    asyncio.run(main())
