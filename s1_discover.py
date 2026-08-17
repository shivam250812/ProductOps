"""Stage A — find the canonical doc URLs for each app.

Two sources, combined:
  1. Deterministic guesses from the hint domain (cheap, no API call, high hit rate
     because doc sites converge on /docs, /api, /pricing).
  2. Web search, for the ones guessing misses.

Output: out/candidates/<slug>.json  — a ranked URL list. Nothing is fetched here.
"""
from __future__ import annotations

import asyncio
from urllib.parse import urlparse

import httpx

from common import OUT, env, gather_limited, load_apps, log, new_client, write_json

# What each query is *for*. Kept explicit because each maps to a schema field,
# and a missing query means a field with no possible evidence.
QUERIES = [
    ("auth", '{name} API authentication docs'),
    ("access", '{name} API access pricing plan developer account'),
    ("reference", '{name} API reference endpoints list'),
    ("mcp", '{name} MCP server model context protocol'),
]

# Paths worth trying blind on a docs-ish domain.
GUESS_PATHS = ["", "/docs", "/docs/api", "/api", "/developers", "/developer",
               "/api-reference", "/reference", "/pricing", "/docs/authentication"]

GOOD_HINTS = ("docs", "developer", "developers", "api", "reference", "pricing", "auth")
BAD_HINTS = ("/blog/", "/careers", "/legal", "/privacy", "/terms", "linkedin.com",
             "twitter.com", "x.com/", "facebook.com/", "youtube.com/watch",
             "reddit.com", "medium.com", "/jobs", "g2.com", "capterra.com")


def hint_to_base(hint: str) -> str:
    h = hint.strip()
    if h.startswith("http"):
        return h.rstrip("/")
    return "https://" + h.rstrip("/")


def score(url: str, app: dict) -> int:
    u = url.lower()
    s = 0
    if any(b in u for b in BAD_HINTS):
        s -= 50
    for g in GOOD_HINTS:
        if g in u:
            s += 6
    # Same registrable-ish domain as the hint is a strong signal of officialness.
    hint_host = urlparse(hint_to_base(app["hint"])).netloc.lower()
    host = urlparse(u).netloc.lower()
    hint_root = ".".join(hint_host.split(".")[-2:])
    if hint_root and hint_root in host:
        s += 20
    if u.count("/") > 7:
        s -= 3           # deep pages are usually one narrow endpoint
    return s


# ------------------------------------------------------------- search backends

async def search_tavily(c: httpx.AsyncClient, key: str, q: str) -> list[str]:
    r = await c.post("https://api.tavily.com/search",
                     json={"api_key": key, "query": q, "max_results": 5},
                     timeout=30)
    r.raise_for_status()
    return [x["url"] for x in r.json().get("results", []) if x.get("url")]


async def search_brave(c: httpx.AsyncClient, key: str, q: str) -> list[str]:
    r = await c.get("https://api.search.brave.com/res/v1/web/search",
                    params={"q": q, "count": 5},
                    headers={"X-Subscription-Token": key,
                             "Accept": "application/json"},
                    timeout=30)
    r.raise_for_status()
    return [x["url"] for x in r.json().get("web", {}).get("results", []) if x.get("url")]


async def search_exa(c: httpx.AsyncClient, key: str, q: str) -> list[str]:
    r = await c.post("https://api.exa.ai/search",
                     json={"query": q, "numResults": 5},
                     headers={"x-api-key": key}, timeout=30)
    r.raise_for_status()
    return [x["url"] for x in r.json().get("results", []) if x.get("url")]


def pick_backend():
    if env("TAVILY_API_KEY", required=False):
        return "tavily", env("TAVILY_API_KEY"), search_tavily
    if env("BRAVE_API_KEY", required=False):
        return "brave", env("BRAVE_API_KEY"), search_brave
    if env("EXA_API_KEY", required=False):
        return "exa", env("EXA_API_KEY"), search_exa
    return None, "", None


# -------------------------------------------------------------------- per app

async def discover(c: httpx.AsyncClient, app: dict, backend) -> dict:
    name, key, fn = backend
    urls: dict[str, str] = {}      # url -> which query found it

    base = hint_to_base(app["hint"])
    for p in GUESS_PATHS:
        urls.setdefault(base + p, "guess")

    if fn:
        for tag, tmpl in QUERIES:
            q = tmpl.format(name=app["name"])
            # Nudge obscure apps toward the right company.
            if app.get("disambiguation"):
                q += " " + urlparse(base).netloc
            try:
                for u in await fn(c, key, q):
                    urls.setdefault(u, tag)
            except Exception as e:
                log(f"  ! {app['slug']} search[{tag}] failed: {type(e).__name__}: {e}")

    ranked = sorted(urls, key=lambda u: -score(u, app))
    ranked = [u for u in ranked if score(u, app) > -20][:10]

    rec = {
        "slug": app["slug"],
        "name": app["name"],
        "search_backend": name or "none",
        "candidates": [{"url": u, "found_by": urls[u], "score": score(u, app)}
                       for u in ranked],
    }
    write_json(OUT / "candidates" / f"{app['slug']}.json", rec)
    log(f"  {app['slug']:<26} {len(ranked)} candidates")
    return rec


async def main() -> None:
    import sys
    args = sys.argv[1:]
    only = [a for a in args if not a.startswith("-")]
    apps = [a for a in load_apps() if not only or a["slug"] in only]
    backend = pick_backend()
    if not backend[2]:
        log("! No search key set (TAVILY/BRAVE/EXA). Falling back to guessed URLs "
            "only — coverage will be materially worse. Set one in .env.")
    else:
        log(f"Search backend: {backend[0]}")

    async with new_client() as c:
        await gather_limited([discover(c, a, backend) for a in apps])
    log(f"\nWrote {len(apps)} candidate files to out/candidates/")


if __name__ == "__main__":
    asyncio.run(main())
