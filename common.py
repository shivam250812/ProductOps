"""Shared plumbing: env, paths, the disk cache, and a polite fetcher.

The cache is the point. Every byte the LLM is ever shown lives on disk under
cache/<slug>/ with the URL and HTTP status it came from. That is what makes the
evidence gate in s4_gate.py possible, and what lets a reviewer verify any quote
on the final page by hand.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).parent
CACHE = ROOT / "cache"
OUT = ROOT / "out"

load_dotenv(ROOT / ".env")


def env(name: str, *, required: bool = True, default: str = "") -> str:
    val = (os.environ.get(name) or "").strip()
    if not val and required:
        sys.exit(
            f"\n  Missing required env var: {name}\n"
            f"  Fix: cp .env.example .env, fill it in, and re-run.\n"
            f"  (Check the file actually saved — `wc -c .env` should not be 0.)\n"
        )
    return val or default


MAX_CONCURRENCY = int(env("MAX_CONCURRENCY", required=False, default="5"))
USER_AGENT = env(
    "USER_AGENT",
    required=False,
    default="composio-100-research/0.1 (+research script)",
)


# ---------------------------------------------------------------- json helpers

def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # sort_keys so re-runs produce byte-identical files when nothing changed —
    # keeps the git diff meaningful as evidence of what actually moved.
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def load_apps() -> list[dict]:
    apps = read_json(ROOT / "apps.json", [])
    slugs = [a["slug"] for a in apps]
    dupes = {s for s in slugs if slugs.count(s) > 1}
    if dupes:
        sys.exit(f"Duplicate slugs in apps.json: {sorted(dupes)}")
    return apps


# ------------------------------------------------------- text normalization
# Used by BOTH the cache writer and the evidence gate. Must be identical on
# both sides or quotes that are genuinely present will fail to verify.

_WS = re.compile(r"\s+")
_QUOTES = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "–": "-", "—": "-", "−": "-", " ": " ",
    "​": "", "‌": "", "‍": "", "﻿": "",
})


def normalize(text: str) -> str:
    """Collapse whitespace, fold smart punctuation, casefold. Nothing more.

    Deliberately NOT fuzzy: no stemming, no token-set matching, no edit
    distance. The gate must be something a human can re-run and agree with.
    """
    text = unicodedata.normalize("NFKC", text or "")
    return _WS.sub(" ", text.translate(_QUOTES)).strip().casefold()


def url_key(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ the cache

def cache_dir(slug: str) -> Path:
    d = CACHE / slug
    d.mkdir(parents=True, exist_ok=True)
    return d


def manifest_path(slug: str) -> Path:
    return cache_dir(slug) / "_manifest.json"


def read_manifest(slug: str) -> dict:
    """{ url: {key, status, fetched_at, bytes, fetcher, error} }"""
    return read_json(manifest_path(slug), {}) or {}


def doc_path(slug: str, url: str) -> Path:
    return cache_dir(slug) / f"{url_key(url)}.md"


def save_doc(slug: str, url: str, text: str, status: int, fetcher: str) -> None:
    p = doc_path(slug, url)
    header = (
        f"<!-- source_url: {url} -->\n"
        f"<!-- http_status: {status} -->\n"
        f"<!-- fetched_at: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} -->\n"
        f"<!-- fetcher: {fetcher} -->\n"
        f"<!-- sha256: {hashlib.sha256(text.encode('utf-8')).hexdigest()} -->\n\n"
    )
    p.write_text(header + text, encoding="utf-8")

    man = read_manifest(slug)
    man[url] = {
        "key": url_key(url),
        "status": status,
        "fetched_at": header.split("fetched_at: ")[1].split(" -->")[0],
        "bytes": len(text),
        "fetcher": fetcher,
    }
    write_json(manifest_path(slug), man)


def load_doc(slug: str, url: str) -> str:
    """Body only, header stripped."""
    p = doc_path(slug, url)
    if not p.exists():
        return ""
    raw = p.read_text(encoding="utf-8")
    parts = raw.split("-->\n\n", 1)
    return parts[1] if len(parts) == 2 else raw


def fetched_ok(slug: str, url: str) -> bool:
    """Did we actually retrieve this URL with a 2xx? The gate requires this —
    a quote is only admissible from a document we can prove we downloaded."""
    return read_manifest(slug).get(url, {}).get("status", 0) // 100 == 2


# ------------------------------------------------------------ polite fetching

_robots: dict[str, RobotFileParser | None] = {}
_robots_locks: dict[object, asyncio.Lock] = {}


def _robots_lock() -> asyncio.Lock:
    """Per-running-loop lock, created lazily.

    Do NOT hoist this to a module-level `asyncio.Lock()`. On Python 3.9 the lock
    binds to whatever loop `get_event_loop()` returns at IMPORT time, which is not
    the loop `asyncio.run()` later creates — so every acquire under contention
    dies with "got Future attached to a different loop". It only shows up under
    concurrency, because an uncontended acquire never allocates a future.
    """
    loop = asyncio.get_running_loop()
    lk = _robots_locks.get(loop)
    if lk is None:
        lk = _robots_locks[loop] = asyncio.Lock()
    return lk


async def allowed_by_robots(client: httpx.AsyncClient, url: str) -> bool:
    host = urlparse(url).scheme + "://" + urlparse(url).netloc
    async with _robots_lock():
        if host not in _robots:
            rp = RobotFileParser()
            try:
                r = await client.get(host + "/robots.txt", timeout=10)
                if r.status_code // 100 == 2:
                    rp.parse(r.text.splitlines())
                else:
                    rp = None  # no robots.txt => allowed
            except Exception:
                rp = None
            _robots[host] = rp
    rp = _robots[host]
    if rp is None:
        return True
    try:
        return rp.can_fetch(USER_AGENT, url)
    except Exception:
        return True


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*"},
        follow_redirects=True,
        timeout=httpx.Timeout(30.0, connect=10.0),
    )


def gather_limited(coros, limit: int = MAX_CONCURRENCY):
    """Run coroutines with a concurrency cap. Exceptions are returned, not
    raised, so one dead host cannot abort a 100-app run."""
    sem = asyncio.Semaphore(limit)

    async def _run(c):
        async with sem:
            return await c

    return asyncio.gather(*(_run(c) for c in coros), return_exceptions=True)


def log(*a) -> None:
    print(*a, flush=True)


def describe(r) -> str:
    """Render a gather_limited result for a tally.

    Includes the exception MESSAGE, not just its class name. An earlier version
    printed only `type(r).__name__`, which reduced a real "attached to a different
    loop" bug to the useless string "RuntimeError" and cost a debugging round trip.
    """
    if not isinstance(r, BaseException):
        return str(r)
    msg = str(r).split("\n")[0][:90]
    return f"error:{type(r).__name__}: {msg}"
