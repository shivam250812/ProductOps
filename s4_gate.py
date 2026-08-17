"""Stage D — the evidence gate. NO LLM. This is the load-bearing file.

For every evidenced field, three checks:
  1. The cited URL is one we actually fetched with a 2xx.
  2. The quote appears VERBATIM (after whitespace/smart-quote/case normalization)
     in that document's cached text.
  3. The value is inside the frozen enum from rubric.md.

A field that fails is forced to "unknown" and queued for a human. Nothing is
repaired silently. The counts this produces are the honest anti-hallucination
number that goes on the results page:

    "N field-claims were rejected by the evidence gate before any human looked."

Why substring and not fuzzy matching: a reviewer must be able to re-run this
check by hand and reach the same verdict. Edit distance or token-overlap
thresholds would make the gate a judgement call, which defeats the purpose.
"""
from __future__ import annotations

import sys

from common import (
    OUT, fetched_ok, load_apps, load_doc, log, normalize, read_json, write_json,
)
from schema import (
    ACCESS, API_STYLE, AUTH_EXTRA_GATE, AUTH_METHODS, EVIDENCED_FIELDS,
    MCP, SURFACE_BREADTH, VERDICT, evidence_for,
)

ENUMS = {
    "auth_methods": AUTH_METHODS,
    "auth_extra_gate": AUTH_EXTRA_GATE,
    "access": ACCESS,
    "api_style": API_STYLE,
    "surface_breadth": SURFACE_BREADTH,
    "mcp": MCP,
}
UNKNOWN_FOR = {
    "auth_methods": ["unknown"],
    "api_style": ["unknown"],
    "auth_extra_gate": "unknown",
    "access": "unknown",
    "surface_breadth": "unknown",
    "mcp": "unknown",
}

# A quote shorter than this can trivially appear by chance ("the API").
MIN_QUOTE_CHARS = 12


def check_field(slug: str, field: str, value, ev: dict) -> tuple[str, str]:
    """Return (verdict, reason). verdict in PASS | PARTIAL | FAIL | ABSTAIN."""
    # Abstaining is legitimate — do not punish it, and do not require evidence.
    unk = UNKNOWN_FOR[field]
    if value == unk or value == "unknown":
        return "ABSTAIN", "model answered unknown"

    # 3. enum conformance
    allowed = ENUMS[field]
    vals = value if isinstance(value, list) else [value]
    bad = [v for v in vals if v not in allowed]
    if bad:
        return "FAIL", f"value(s) not in frozen enum: {bad}"

    url = (ev.get("url") or "").strip()
    quote = (ev.get("quote") or "").strip()

    if value == "none" or value == ["none"]:
        if not url or not quote:
            return "PASS", "absence asserted (no evidence required)"

    if not url or not quote:
        return "FAIL", "value asserted with no evidence"
    if len(quote) < MIN_QUOTE_CHARS:
        return "FAIL", f"quote too short to be meaningful ({len(quote)} chars)"

    # 1. provenance — did we really download this page?
    if not fetched_ok(slug, url):
        return "FAIL", f"cited URL was never fetched with a 2xx: {url}"

    # 2. verbatim presence
    doc = normalize(load_doc(slug, url))
    q = normalize(quote)
    if q in doc:
        return "PASS", ""

    # Not present. Distinguish "invented" from "reflowed/stitched", because those
    # are different failure modes and the write-up should not conflate them.
    words = [w for w in q.split() if len(w) > 3]
    if words:
        hits = sum(1 for w in words if w in doc)
        if hits / len(words) >= 0.8:
            return "PARTIAL", (
                f"{hits}/{len(words)} content words present but not as a contiguous "
                f"span — likely paraphrased or stitched from multiple places"
            )
    return "FAIL", "quote does not appear in the cited document"


def gate_app(app: dict) -> dict | None:
    slug = app["slug"]
    rec = read_json(OUT / "extract" / f"{slug}.json")
    if not rec:
        log(f"  ! {slug}: no extraction — run s3_extract.py first")
        return None

    gates: dict[str, dict] = {}
    for field in EVIDENCED_FIELDS:
        ev = evidence_for(rec, field)
        verdict, reason = check_field(slug, field, rec.get(field), ev)
        gates[field] = {"verdict": verdict, "reason": reason,
                        "url": ev.get("url", ""), "quote": ev.get("quote", "")}

        # PARTIAL is treated as not-proven. It is reported separately so the
        # write-up can be honest about near-misses, but it does not survive.
        if verdict in ("FAIL", "PARTIAL"):
            rec[field] = UNKNOWN_FOR[field]

    rec["gate"] = gates
    rec["gate_summary"] = {
        v: sum(1 for g in gates.values() if g["verdict"] == v)
        for v in ("PASS", "PARTIAL", "FAIL", "ABSTAIN")
    }
    rec["needs_human"] = [f for f, g in gates.items()
                          if g["verdict"] in ("FAIL", "PARTIAL")]

    write_json(OUT / "gated" / f"{slug}.json", rec)
    s = rec["gate_summary"]
    flag = "  <-- review" if rec["needs_human"] else ""
    log(f"  {slug:<26} pass={s['PASS']} partial={s['PARTIAL']} "
        f"fail={s['FAIL']} abstain={s['ABSTAIN']}{flag}")
    return rec


def main() -> None:
    only = sys.argv[1:]
    apps = [a for a in load_apps() if not only or a["slug"] in only]
    log("Evidence gate (deterministic, no LLM)\n")

    recs = [r for r in (gate_app(a) for a in apps) if r]
    totals = {v: 0 for v in ("PASS", "PARTIAL", "FAIL", "ABSTAIN")}
    per_field = {f: {v: 0 for v in totals} for f in EVIDENCED_FIELDS}
    for r in recs:
        for f, g in r["gate"].items():
            totals[g["verdict"]] += 1
            per_field[f][g["verdict"]] += 1

    claims = totals["PASS"] + totals["PARTIAL"] + totals["FAIL"]
    rejected = totals["PARTIAL"] + totals["FAIL"]
    report = {
        "apps_gated": len(recs),
        "field_claims_total": claims,
        "field_claims_rejected": rejected,
        "rejection_rate": round(rejected / claims, 4) if claims else 0.0,
        "totals": totals,
        "per_field": per_field,
        "apps_needing_human": sorted(r["slug"] for r in recs if r["needs_human"]),
    }
    write_json(OUT / "gate_report.json", report)

    log(f"\n  {claims} substantive claims; {rejected} rejected "
        f"({report['rejection_rate']:.1%}); {totals['ABSTAIN']} honest abstentions")
    log(f"  {len(report['apps_needing_human'])} apps queued for human review")
    log("  -> out/gate_report.json")


if __name__ == "__main__":
    main()
