"""Proves the evidence gate actually rejects hallucinations. No keys, no network.

Run: .venv/bin/python test_gate.py   (or plain python3 — no deps needed)

This exists because "we verify quotes against fetched text" is a claim, and a
claim about a verification mechanism should itself be verified.
"""
from __future__ import annotations

import shutil

from common import CACHE, save_doc
from s4_gate import check_field

SLUG = "_selftest"
URL = "https://example.test/docs/auth"

DOC = """\
# Authentication

The Example API uses OAuth 2.0 for all third-party applications. Server-to-server
integrations may instead pass a static API key in the `X-Api-Key` header.

Note that access to production endpoints requires an approved developer token,
which is reviewed manually and may take several business days.

## Pricing

A free developer account is available. Production traffic requires a paid plan.
"""

CASES = [
    # (label, field, value, quote, url, expected verdict)
    ("verbatim quote, correct value",
     "auth_methods", ["oauth2", "api_key"],
     "uses OAuth 2.0 for all third-party applications", URL, "PASS"),

    ("verbatim quote spanning a line wrap (normalization must handle it)",
     "auth_extra_gate", "developer_token",
     "requires an approved developer token, which is reviewed manually", URL, "PASS"),

    ("model abstained — legitimate, needs no evidence",
     "mcp", "unknown", "", "", "ABSTAIN"),

    ("INVENTED quote — nothing like it in the doc",
     "access", "self_serve",
     "Anyone can sign up instantly and immediately call production endpoints",
     URL, "FAIL"),

    # Two real sentences from the doc, stitched together out of order. Every
    # content word is genuinely present, but no contiguous span matches. This is
    # the reflow/stitch failure mode PARTIAL exists to name.
    ("STITCHED from two real sentences — all words present, span is not",
     "access", "trial_only",
     "Production traffic requires a paid plan. A free developer account is available.",
     URL, "PARTIAL"),

    # A heavy paraphrase shares too little with the source to be distinguishable
    # from invention, so FAIL is the correct verdict — not a softer one.
    ("HEAVY paraphrase — indistinguishable from invention",
     "access", "paid_plan",
     "production traffic will require the purchase of a paid subscription plan",
     URL, "FAIL"),

    ("real quote but URL was never fetched",
     "surface_breadth", "broad",
     "uses OAuth 2.0 for all third-party applications",
     "https://example.test/never-fetched", "FAIL"),

    ("value asserted with no evidence at all",
     "surface_breadth", "broad", "", "", "FAIL"),

    ("quote too short to be meaningful",
     "mcp", "official", "the API", URL, "FAIL"),

    ("value outside the frozen enum",
     "access", "probably_fine",
     "uses OAuth 2.0 for all third-party applications", URL, "FAIL"),
]


def main() -> int:
    shutil.rmtree(CACHE / SLUG, ignore_errors=True)
    save_doc(SLUG, URL, DOC, 200, "selftest")

    failures = 0
    print(f"{'expected':<9} {'got':<9} case")
    print("-" * 78)
    for label, field, value, quote, url, expected in CASES:
        verdict, reason = check_field(
            SLUG, field, value, {"url": url, "quote": quote, "confidence": 0.9}
        )
        ok = verdict == expected
        failures += not ok
        print(f"{expected:<9} {verdict:<9} {'✓' if ok else '✗ MISMATCH'}  {label}")
        if reason:
            print(f"{'':19}   ↳ {reason}")

    shutil.rmtree(CACHE / SLUG, ignore_errors=True)
    print("-" * 78)
    if failures:
        print(f"{failures} gate test(s) FAILED — the gate is not trustworthy, fix it "
              f"before running the pipeline.")
        return 1
    print(f"All {len(CASES)} gate tests passed. Invented and paraphrased quotes are "
          f"both rejected; honest abstention is allowed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
