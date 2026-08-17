"""Stage G — Browser-driven check of access.

Documentation often describes the happy path for APIs and stays quiet about
approval walls. This script attempts to fetch the developer portal or access URL
found in Stage C, and asks an LLM to look for evidence of a partner-gate or
sales-gate that was hidden from the docs.

IMPORTANT: We ONLY flag truly gated APIs. An API that has a free signup page
with a "Sign up" button is self_serve, even if enterprise plans require
contacting sales. The question is whether ONE developer can get a working
API key TODAY without human approval.
"""
from __future__ import annotations

import asyncio
import sys
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura

from common import OUT, env, gather_limited, load_apps, log, read_json, write_json
from llm import complete_json, flush_spend

SYSTEM = """\
You are an API access verifier. You will be given the text of a developer \
portal or signup page for a specific API product.

Your ONLY job is to determine whether a SINGLE independent developer can get \
a working API key or access token TODAY by self-service signup, without needing \
human approval, a sales call, a partnership agreement, or an enterprise contract.

RULES FOR CLASSIFICATION:
1. If there is ANY free-tier signup, developer signup, "Get API Key" button, \
or self-service registration path, the API is SELF-SERVE. Mark is_self_serve=true.
2. Enterprise pricing pages, "Contact Sales for higher limits", or \
"Custom pricing for large volume" do NOT make an API non-self-serve. These are \
upsell paths. The question is about INITIAL access.
3. Requiring email verification, creating an account, or generating a token \
from a dashboard is normal self-serve behavior, NOT a gate.
4. Only mark is_self_serve=false if there is EXPLICIT evidence that ALL \
developer access requires: contacting sales, submitting an application for \
review, joining a waitlist, or signing a partner agreement.
5. If the page is ambiguous or just a generic login screen, default to \
is_self_serve=true (benefit of the doubt).

OUTPUT: {"is_self_serve": bool, "reason": "...", "quote": "verbatim quote if false"}
"""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["is_self_serve", "reason", "quote"],
    "properties": {
        "is_self_serve": {"type": "boolean"},
        "reason": {"type": "string"},
        "quote": {"type": "string"},
    }
}


async def fetch_page(url: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get(url, headers={"User-Agent": "Mozilla/5.0 API Researcher"})
            r.raise_for_status()
            text = trafilatura.extract(r.text)
            return text or r.text[:5000]
    except Exception:
        return ""


async def check_access(app: dict, force: bool = False) -> None:
    slug = app["slug"]
    refuted_out = OUT / "refuted" / f"{slug}.json"
    
    rec = read_json(refuted_out)
    if not rec:
        log(f"  {slug:<26} SKIP (no refuted output)")
        return

    # If it's already gated or we already know it's not self_serve, skip
    if rec.get("access") != "self_serve":
        log(f"  {slug:<26} SKIP (access is already {rec.get('access')})")
        return

    # Check cache or if already run
    if "browser_access_check" in rec and not force:
        log(f"  {slug:<26} cached browser check")
        return

    url = rec.get("evidence", {}).get("access_url")
    if not url:
        log(f"  {slug:<26} SKIP (no access url)")
        return

    # Try to fetch the homepage of the developer portal
    parsed = urlparse(url)
    root_url = f"{parsed.scheme}://{parsed.netloc}"
    
    page_text = await fetch_page(url)
    if not page_text:
        page_text = await fetch_page(root_url)
        
    if not page_text:
        log(f"  {slug:<26} FAIL (could not fetch {url})")
        return

    user_prompt = f"APP: {app['name']}\nURL: {url}\n\nPAGE TEXT:\n{page_text[:10000]}"

    try:
        obj = await complete_json(
            kind="judge", system=SYSTEM, user=user_prompt,
            schema=SCHEMA, schema_name="access_check",
        )
    except Exception as e:
        log(f"  {slug:<26} FAIL {type(e).__name__}")
        return

    rec["browser_access_check"] = obj
    
    # If the browser check says it's not self serve, we update it
    if not obj.get("is_self_serve"):
        rec["access"] = "admin_approval"  # fallback non-self-serve
        rec.setdefault("needs_human", []).append("access_browser_check")
        log(f"  {slug:<26} REBUTTED: {obj.get('reason')}")
    else:
        log(f"  {slug:<26} ok (confirmed self_serve)")

    write_json(refuted_out, rec)


async def main() -> None:
    args = sys.argv[1:]
    force = "--force" in args
    only = [a for a in args if not a.startswith("-")]
    apps = [a for a in load_apps() if not only or a["slug"] in only]
    log(f"Browser Access Check on {len(apps)} apps"
        + (" (--force: ignoring cache)" if force else "") + "...\n")
    
    await gather_limited([check_access(a, force) for a in apps],
                         limit=int(env("LLM_CONCURRENCY", required=False, default="4")))
    flush_spend()


if __name__ == "__main__":
    asyncio.run(main())
