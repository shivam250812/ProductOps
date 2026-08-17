"""Live credential + model-slug validation. Run: make check

`make check` used to only assert the vars were non-empty, which proves nothing —
a typo'd key is non-empty. This makes one real call per service and validates the
configured model slugs against OpenRouter's actual catalogue, so the first failure
of a 100-app run isn't a 401 on app #1.

Never prints a secret. Only pass/fail plus non-sensitive detail.
"""
from __future__ import annotations

import asyncio
import difflib

from common import env, log, new_client

OK, BAD, WARN = "  ok  ", " FAIL ", " warn "
results: list[tuple[str, str, str]] = []


def record(status: str, name: str, detail: str = "") -> None:
    results.append((status, name, detail))
    log(f"[{status}] {name}" + (f" — {detail}" if detail else ""))


async def check_openrouter(c) -> list[str]:
    base = env("OPENROUTER_BASE_URL", required=False,
               default="https://openrouter.ai/api/v1")
    key = env("OPENROUTER_API_KEY")
    slugs: list[str] = []

    # 1. Is the key valid, and are there credits? OpenRouter 402s on zero balance
    #    at request time, which is a confusing failure 40 apps into a run.
    try:
        r = await c.get(f"{base}/key", headers={"Authorization": f"Bearer {key}"},
                        timeout=30)
        if r.status_code == 401:
            record(BAD, "OpenRouter key", "401 unauthorized — key is wrong or revoked")
            return slugs
        r.raise_for_status()
        d = (r.json() or {}).get("data", {}) or {}
        usage, limit = d.get("usage"), d.get("limit")
        if limit is None:
            detail = f"valid; usage ${usage or 0:.4f}, no hard limit set"
        else:
            remaining = float(limit) - float(usage or 0)
            detail = f"valid; ${remaining:.2f} of ${float(limit):.2f} remaining"
            if remaining <= 0:
                record(BAD, "OpenRouter credits", "balance exhausted — top up before running")
                return slugs
        record(OK, "OpenRouter key", detail)
    except Exception as e:
        record(BAD, "OpenRouter key", f"{type(e).__name__}: {e}")
        return slugs

    # 2. Do the configured slugs actually exist? A wrong slug is a silent 404.
    try:
        r = await c.get(f"{base}/models", timeout=60)
        r.raise_for_status()
        catalogue = {m["id"]: m for m in r.json().get("data", []) if m.get("id")}
    except Exception as e:
        record(WARN, "OpenRouter catalogue", f"could not fetch: {type(e).__name__}")
        return slugs

    for var in ("MODEL_EXTRACT", "MODEL_JUDGE"):
        slug = env(var, required=False)
        if not slug:
            record(BAD, var, "not set — run `make models` and paste a slug")
            continue
        if slug in catalogue:
            p = catalogue[slug].get("pricing") or {}
            try:
                pin = float(p.get("prompt") or 0) * 1e6
                pout = float(p.get("completion") or 0) * 1e6
            except (TypeError, ValueError):
                pin = pout = 0.0
            ctx = catalogue[slug].get("context_length") or 0
            record(OK, var, f"{slug} — ${pin:.2f}/${pout:.2f} per Mtok, {ctx:,} ctx")
            slugs.append(slug)
        else:
            near = difflib.get_close_matches(slug, list(catalogue), n=3, cutoff=0.6)
            record(BAD, var,
                   f"'{slug}' is NOT a valid OpenRouter slug"
                   + (f"; did you mean: {', '.join(near)}" if near else ""))
    return slugs


async def check_composio(c) -> None:
    key = env("COMPOSIO_API_KEY", required=False)
    if not key:
        record(BAD, "Composio", "COMPOSIO_API_KEY not set")
        return
    for url in ("https://backend.composio.dev/api/v3/toolkits",):
        try:
            r = await c.get(url, headers={"x-api-key": key},
                            params={"limit": 5}, timeout=45)
            if r.status_code in (401, 403):
                # Composio's own error body masks the key (e.g. "ck_**kZ-H"), which
                # is safe to surface and makes a truncated paste obvious.
                msg = ""
                try:
                    msg = ((r.json() or {}).get("error") or {}).get("message", "")
                except Exception:
                    pass
                record(BAD, "Composio key",
                       f"HTTP {r.status_code} — {msg or 'key rejected'}. "
                       f"Key parsed cleanly ({len(key)} chars, '{key[:3]}' prefix), so "
                       f"this is a server-side rejection, not a formatting problem — "
                       f"check the key is active on the Composio dashboard.")
                return
            if r.status_code // 100 == 2:
                body = r.json()
                n = None
                if isinstance(body, list):
                    n = len(body)
                elif isinstance(body, dict):
                    for k in ("items", "data", "toolkits", "apps", "results"):
                        if isinstance(body.get(k), list):
                            n = len(body[k]); break
                record(OK, "Composio key",
                       f"reachable at {url.rsplit('/', 1)[-1]}"
                       + (f", {n} rows in sample page" if n is not None else ""))
                return
        except Exception as e:
            record(WARN, "Composio", f"{url} -> {type(e).__name__}")
    record(BAD, "Composio", "no endpoint returned a usable catalogue")


async def check_tavily(c) -> None:
    key = env("TAVILY_API_KEY", required=False)
    if not key:
        record(WARN, "Search", "no TAVILY/BRAVE/EXA key — discovery falls back to "
                               "guessed URLs only, coverage will suffer")
        return
    try:
        r = await c.post("https://api.tavily.com/search",
                         json={"api_key": key, "query": "stripe api authentication",
                               "max_results": 2},
                         timeout=45)
        if r.status_code in (401, 403, 432):
            record(BAD, "Tavily key", f"HTTP {r.status_code} — key rejected")
            return
        r.raise_for_status()
        n = len(r.json().get("results", []))
        record(OK if n else WARN, "Tavily key", f"{n} results on probe query")
    except Exception as e:
        record(BAD, "Tavily key", f"{type(e).__name__}: {e}")


async def check_firecrawl(c) -> None:
    key = env("FIRECRAWL_API_KEY", required=False)
    if not key:
        record(WARN, "Firecrawl", "unset — JS-walled doc sites will come back thin "
                                  "(a recorded finding, not a crash)")
        return
    try:
        r = await c.post("https://api.firecrawl.dev/v1/scrape",
                         headers={"Authorization": f"Bearer {key}"},
                         json={"url": "https://example.com", "formats": ["markdown"]},
                         timeout=90)
        if r.status_code in (401, 402, 403):
            record(BAD, "Firecrawl key",
                   f"HTTP {r.status_code} — "
                   + ("out of credits" if r.status_code == 402 else "key rejected"))
            return
        r.raise_for_status()
        got = bool(((r.json().get("data") or {}).get("markdown")))
        record(OK if got else WARN, "Firecrawl key",
               "scrape probe returned markdown" if got else "2xx but empty markdown")
    except Exception as e:
        record(WARN, "Firecrawl key", f"{type(e).__name__}: {e} (fallback only, non-fatal)")


async def main() -> int:
    log("Preflight — live credential check (no secrets printed)\n")
    async with new_client() as c:
        await check_openrouter(c)
        await check_composio(c)
        await check_tavily(c)
        await check_firecrawl(c)

    bad = [r for r in results if r[0] == BAD]
    warn = [r for r in results if r[0] == WARN]
    log("")
    if bad:
        log(f"{len(bad)} blocking problem(s):")
        for _, n, d in bad:
            log(f"  - {n}: {d}")
        return 1
    log(f"All blocking checks passed"
        + (f"; {len(warn)} warning(s) — degraded but runnable." if warn else "."))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
