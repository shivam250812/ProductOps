"""Stage F — cross-check auth against Composio's own toolkit catalogue.

Two things this buys:
  1. An INDEPENDENT oracle for the highest-volume field (auth), for whichever of
     the 100 already exist as Composio toolkits. Agreement/disagreement with our
     extraction is a real accuracy signal that costs no LLM tokens.
  2. The "already covered vs genuinely net-new" split, which is the part of this
     research that's actually actionable.

The exact response shape of the toolkits endpoint is NOT hardcoded — it is
discovered at runtime and printed. If the shape has moved, this reports that
plainly instead of silently producing zeros.
"""
from __future__ import annotations

import asyncio
import difflib

import httpx

from common import OUT, env, load_apps, log, new_client, read_json, write_json

# v3 only. /api/v1/apps returns 410 Gone ("Please upgrade to v3 APIs"), verified
# 2026-08-17 — keeping it as a fallback would just mask a v3 failure.
CANDIDATE_ENDPOINTS = [
    "https://backend.composio.dev/api/v3/toolkits",
]


def _dig(obj, *keys):
    """First present key, case/underscore-insensitively."""
    if not isinstance(obj, dict):
        return None
    norm = {k.lower().replace("_", ""): v for k, v in obj.items()}
    for k in keys:
        v = norm.get(k.lower().replace("_", ""))
        if v not in (None, "", [], {}):
            return v
    return None


def _items(payload):
    """Find the list of toolkits regardless of envelope naming."""
    if isinstance(payload, list):
        return payload
    for key in ("items", "data", "toolkits", "apps", "results"):
        v = _dig(payload, key)
        if isinstance(v, list):
            return v
    for v in (payload or {}).values():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            return v
    return []


def _auth_of(tk) -> list[str]:
    """Composio's recorded auth scheme(s), flattened to plain strings."""
    raw = _dig(tk, "authSchemes", "auth_schemes", "authScheme", "auth", "authConfig")
    out: list[str] = []
    if isinstance(raw, str):
        out = [raw]
    elif isinstance(raw, list):
        for x in raw:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                m = _dig(x, "mode", "type", "authMode", "scheme", "name")
                if isinstance(m, str):
                    out.append(m)
    elif isinstance(raw, dict):
        m = _dig(raw, "mode", "type", "authMode", "scheme")
        if isinstance(m, str):
            out.append(m)
    return sorted({s.strip().lower() for s in out if s})


# Composio's vocabulary -> ours (rubric.md enums).
MAP = {
    "oauth2": "oauth2", "oauth1": "oauth2", "oauth1a": "oauth2",
    "api_key": "api_key", "apikey": "api_key",
    "basic": "basic", "basic_with_jwt": "basic",
    "bearer_token": "bearer_token", "bearertoken": "bearer_token", "token": "bearer_token",
    "jwt": "jwt", "no_auth": "none", "noauth": "none", "none": "none",
    "composio_link": "oauth2", "googleserviceaccount": "jwt",
}


def to_ours(schemes: list[str]) -> list[str]:
    return sorted({MAP.get(s, s) for s in schemes})


async def fetch_catalogue(c: httpx.AsyncClient, key: str) -> list[dict]:
    for url in CANDIDATE_ENDPOINTS:
        try:
            r = await c.get(url, headers={"x-api-key": key}, timeout=60,
                            params={"limit": 1000})
            if r.status_code // 100 != 2:
                log(f"  {url} -> HTTP {r.status_code}")
                continue
            items = _items(r.json())
            if items:
                log(f"  {url} -> {len(items)} toolkits")
                log(f"  observed keys on first item: "
                    f"{sorted(items[0].keys())[:14]}")
                return items
            log(f"  {url} -> 2xx but no list found in payload")
        except Exception as e:
            log(f"  {url} -> {type(e).__name__}: {e}")
    return []


def match(app: dict, index: dict[str, dict]) -> dict | None:
    """Exact slug/name first, then a conservative fuzzy pass."""
    for cand in (app["slug"], app["slug"].replace("-", "_"),
                 app["name"].lower(), app["name"].lower().replace(" ", "_"),
                 app["name"].lower().replace(" ", "-")):
        if cand in index:
            return index[cand]
    close = difflib.get_close_matches(app["slug"].replace("-", ""),
                                     list(index), n=1, cutoff=0.9)
    return index[close[0]] if close else None


async def main() -> None:
    key = env("COMPOSIO_API_KEY")
    apps = load_apps()

    async with new_client() as c:
        items = await fetch_catalogue(c, key)

    if not items:
        write_json(OUT / "composio.json",
                   {"ok": False,
                    "error": "could not read the toolkit catalogue — see log above",
                    "endpoints_tried": CANDIDATE_ENDPOINTS})
        log("\n! Stage F produced nothing. This is reported as a gap, not hidden.")
        return

    index: dict[str, dict] = {}
    for tk in items:
        for k in (_dig(tk, "slug", "key", "name", "appName", "uniqueKey"),
                  _dig(tk, "name")):
            if isinstance(k, str):
                index[k.strip().lower()] = tk

    rows, covered, agree, disagree, uncheckable = [], 0, 0, 0, 0
    for app in apps:
        tk = match(app, index)
        gated = read_json(OUT / "gated" / f"{app['slug']}.json") or {}
        ours = [a for a in (gated.get("auth_methods") or []) if a != "unknown"]

        row = {"slug": app["slug"], "in_composio": bool(tk),
               "composio_auth": [], "ours": ours, "agreement": "uncheckable"}

        if tk:
            covered += 1
            row["composio_slug"] = _dig(tk, "slug", "key", "name")
            row["composio_auth"] = to_ours(_auth_of(tk))
            if row["composio_auth"] and ours:
                if set(row["composio_auth"]) & set(ours):
                    row["agreement"] = "agree"; agree += 1
                else:
                    row["agreement"] = "disagree"; disagree += 1
            else:
                uncheckable += 1
        else:
            uncheckable += 1
        rows.append(row)

    checked = agree + disagree
    out = {
        "ok": True,
        "catalogue_size": len(items),
        "of_our_100_already_in_composio": covered,
        "net_new": len(apps) - covered,
        "auth_cross_check": {
            "checkable": checked,
            "agree": agree,
            "disagree": disagree,
            "uncheckable": uncheckable,
            "agreement_rate": round(agree / checked, 4) if checked else None,
        },
        "disagreements": [r for r in rows if r["agreement"] == "disagree"],
        "rows": rows,
    }
    write_json(OUT / "composio.json", out)

    log(f"\n  {covered}/{len(apps)} already exist as Composio toolkits "
        f"({len(apps) - covered} net-new)")
    if checked:
        log(f"  auth cross-check: {agree}/{checked} agree "
            f"({agree / checked:.0%}); {disagree} disagree -> adjudicate by hand")
    log("  -> out/composio.json")


if __name__ == "__main__":
    asyncio.run(main())
