"""The contract. Every enum here is frozen by rubric.md.

The LLM is only ever asked to fill this shape, over text the pipeline fetched.
Nothing in here permits free-form prose that could smuggle an unverifiable claim.
"""

AUTH_METHODS = [
    "oauth2", "api_key", "basic", "bearer_token", "jwt",
    "session_cookie", "hmac_signature", "mtls", "none", "unknown",
]
AUTH_EXTRA_GATE = [
    "none", "developer_token", "app_review", "allowlist", "sandbox_only", "unknown",
]
ACCESS = [
    "self_serve", "trial_only", "paid_plan", "admin_approval", "partner_gated", "unknown",
]
API_STYLE = [
    "rest", "graphql", "grpc", "soap", "sdk_only", "webhooks_only", "none", "unknown",
]
SURFACE_BREADTH = ["narrow", "medium", "broad", "unknown"]
MCP = ["official", "community", "none", "unknown"]
VERDICT = ["buildable", "buildable_with_caveat", "blocked", "unknown"]

# Fields that must each carry independent evidence. The gate walks exactly this
# list — adding a field here automatically puts it under the evidence gate.
EVIDENCED_FIELDS = [
    "auth_methods", "auth_extra_gate", "access",
    "api_style", "surface_breadth", "mcp",
]

# Evidence is FLAT and all-strings, deliberately.
#
# v1 nested it as {field: {url, quote, confidence}}. Two problems showed up on
# first contact with a weak model:
#   - `confidence` was never read by the gate — dead weight that generated
#     type errors ("high" instead of 0.9) for no benefit. Removed.
#   - `minLength: 12` on quote contradicted the prompt's own instruction to
#     abstain with an empty quote, so a CORRECTLY abstaining model failed
#     validation. The length floor belongs in the gate (which already has it,
#     applied only to non-abstaining answers), not in the schema.
# Flat string pairs are also far easier for small models to emit correctly than
# a nested object-of-objects.
_evidence_props: dict = {}
for _f in ["auth_methods", "auth_extra_gate", "access",
           "api_style", "surface_breadth", "mcp"]:
    _evidence_props[f"{_f}_url"] = {
        "type": "string",
        "description": f"For {_f}: EXACTLY one of the source URLs listed in the "
                       f"prompt, or \"\" if the field is unknown.",
    }
    _evidence_props[f"{_f}_quote"] = {
        "type": "string",
        "maxLength": 1500,
        "description": f"For {_f}: a VERBATIM span copied character-for-character "
                       f"from that source. Never paraphrase or reflow. Use \"\" if "
                       f"the field is unknown.",
    }

APP_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "one_liner", "auth_methods", "auth_extra_gate", "access", "api_style",
        "surface_breadth", "mcp", "verdict", "blocker", "evidence", "notes",
    ],
    "properties": {
        "one_liner": {"type": "string", "maxLength": 200},
        "auth_methods": {
            "type": "array", "minItems": 1, "maxItems": 6,
            "items": {"type": "string", "enum": AUTH_METHODS},
        },
        "auth_extra_gate": {"type": "string", "enum": AUTH_EXTRA_GATE},
        "access": {"type": "string", "enum": ACCESS},
        "api_style": {
            "type": "array", "minItems": 1, "maxItems": 5,
            "items": {"type": "string", "enum": API_STYLE},
        },
        "surface_breadth": {"type": "string", "enum": SURFACE_BREADTH},
        "mcp": {"type": "string", "enum": MCP},
        "verdict": {"type": "string", "enum": VERDICT},
        "blocker": {
            "type": "string", "maxLength": 300,
            "description": "The single main thing preventing a toolkit today. "
                           "Empty string if nothing blocks it.",
        },
        "evidence": {
            "type": "object",
            # Tolerant on purpose: weak models tend to apply the X_url/X_quote
            # pattern to every top-level key, producing extras like
            # `verdict_quote`. The gate reads only the six known fields, so extra
            # keys are inert noise — rejecting the whole record over them would
            # discard good evidence for no gain.
            "additionalProperties": False,
            "required": list(_evidence_props),
            "properties": _evidence_props,
        },
        "notes": {
            "type": "string", "maxLength": 500,
            "description": "Anything a human should double-check, especially identity "
                           "ambiguity ('this may be a different company than intended').",
        },
    },
}


def blank_record(app: dict) -> dict:
    """An all-unknown record. Used when fetching or extraction fails outright,
    so a failed app still appears on the page as an honest gap rather than
    silently vanishing from the denominator."""
    return {
        "slug": app["slug"],
        "name": app["name"],
        "category": app["category"],
        "one_liner": "",
        "auth_methods": ["unknown"],
        "auth_extra_gate": "unknown",
        "access": "unknown",
        "api_style": ["unknown"],
        "surface_breadth": "unknown",
        "mcp": "unknown",
        "verdict": "unknown",
        "blocker": "",
        "evidence": {k: "" for k in _evidence_props},
        "notes": "",
    }


def evidence_for(rec: dict, field: str) -> dict:
    """Read the flat evidence keys back as {url, quote} for the gate."""
    ev = rec.get("evidence") or {}
    return {"url": ev.get(f"{field}_url", "") or "",
            "quote": ev.get(f"{field}_quote", "") or ""}
