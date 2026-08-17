"""Stage B — fetch candidate docs to disk as markdown.

Order: httpx + trafilatura (free) -> Firecrawl (paid, only on failure).
Skips anything already cached, so re-runs are nearly free and the 500-credit
Firecrawl free tier survives many passes.

Everything written here is the evidence base. If it isn't in cache/, the LLM
never sees it, and the gate will not accept a quote attributed to it.
"""
from __future__ import annotations

import asyncio
import sys

import httpx
import trafilatura

from composio import ComposioToolSet, Action

from common import (
    allowed_by_robots, describe, env, gather_limited, load_apps, log,
    manifest_path, new_client, read_json, read_manifest, save_doc, write_json, OUT,
)

MIN_USEFUL_CHARS = 400          # below this it's a nav shell or a JS wall
MAX_DOC_CHARS = 60_000          # keep one pathological page from eating the prompt


async def via_httpx(c: httpx.AsyncClient, url: str) -> tuple[str, int, str]:
    r = await c.get(url)
    if r.status_code // 100 != 2:
        return "", r.status_code, "httpx"
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype and "text" not in ctype and "json" not in ctype:
        return "", r.status_code, "httpx"          # pdf/binary — skip
    text = trafilatura.extract(
        r.text, include_links=True, include_tables=True,
        favor_recall=True, url=url,
    ) or ""
    return text[:MAX_DOC_CHARS], r.status_code, "httpx+trafilatura"


async def via_firecrawl(c: httpx.AsyncClient, url: str, key: str) -> tuple[str, int, str]:
    # Use Composio's SDK to call Firecrawl per assignment requirements
    try:
        # Run synchronous SDK call in thread pool to not block asyncio loop
        def fetch():
            toolset = ComposioToolSet()
            return toolset.execute_action(
                action=Action.FIRECRAWL_SCRAPE,
                params={"url": url, "formats": ["markdown"], "onlyMainContent": True}
            )
        
        res = await asyncio.to_thread(fetch)
        
        # execution_details might have error or data
        if "error" in res:
            return "", 500, "firecrawl-composio-error"
        
        data = res.get("data", {})
        # If the API returned data directly or nested
        if isinstance(data, dict) and "markdown" in data:
            return (data.get("markdown") or "")[:MAX_DOC_CHARS], 200, "firecrawl-composio"
        elif "markdown" in res:
            return (res.get("markdown") or "")[:MAX_DOC_CHARS], 200, "firecrawl-composio"
        
        return str(data)[:MAX_DOC_CHARS], 200, "firecrawl-composio"
    except Exception as e:
        return "", 500, f"firecrawl-composio-error:{type(e).__name__}"


async def fetch_one(c: httpx.AsyncClient, slug: str, url: str, fc_key: str) -> str:
    man = read_manifest(slug)
    if url in man:
        return "cached"

    if not await allowed_by_robots(c, url):
        man[url] = {"key": "", "status": 999, "fetched_at": "", "bytes": 0,
                    "fetcher": "skipped", "error": "disallowed by robots.txt"}
        write_json(manifest_path(slug), man)
        return "robots"

    text, status, fetcher = "", 0, ""
    try:
        text, status, fetcher = await via_httpx(c, url)
    except Exception as e:
        status, fetcher = 0, f"httpx-error:{type(e).__name__}"

    if len(text) < MIN_USEFUL_CHARS and fc_key:
        try:
            t2, s2, f2 = await via_firecrawl(c, url, fc_key)
            if len(t2) > len(text):
                text, status, fetcher = t2, s2, f2
        except Exception as e:
            fetcher += f" firecrawl-error:{type(e).__name__}"

    if len(text) < MIN_USEFUL_CHARS:
        # Record the failure explicitly — a missing page must be visible on the
        # final report as "docs unscrapable", not as a silent absence.
        man = read_manifest(slug)
        man[url] = {"key": "", "status": status, "fetched_at": "", "bytes": len(text),
                    "fetcher": fetcher, "error": "too little text extracted"}
        write_json(manifest_path(slug), man)
        return "thin"

    save_doc(slug, url, text, status, fetcher)
    return "ok"


async def fetch_app(c: httpx.AsyncClient, app: dict, fc_key: str) -> None:
    slug = app["slug"]
    cand = read_json(OUT / "candidates" / f"{slug}.json")
    if not cand:
        log(f"  ! {slug}: no candidates — run s1_discover.py first")
        return
    urls = [x["url"] for x in cand["candidates"]]
    results = await gather_limited(
        [fetch_one(c, slug, u, fc_key) for u in urls], limit=3   # per-host politeness
    )
    tally: dict[str, int] = {}
    for r in results:
        k = describe(r)
        tally[k] = tally.get(k, 0) + 1
    log(f"  {slug:<26} " + "  ".join(f"{k}={v}" for k, v in sorted(tally.items())))


async def main() -> None:
    only = sys.argv[1:]                      # optional: python s2_fetch.py slack stripe
    apps = [a for a in load_apps() if not only or a["slug"] in only]
    fc_key = env("FIRECRAWL_API_KEY", required=False)
    if not fc_key:
        log("! FIRECRAWL_API_KEY unset — JS-heavy doc sites (Salesforce, LinkedIn, "
            "Amazon) will likely come back thin. That is a recorded finding, not a crash.")

    async with new_client() as c:
        await gather_limited([fetch_app(c, a, fc_key) for a in apps], limit=4)

    total = sum(len(read_manifest(a["slug"])) for a in apps)
    log(f"\nCache now holds {total} fetch records across {len(apps)} apps.")


if __name__ == "__main__":
    asyncio.run(main())
