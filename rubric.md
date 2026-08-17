# Rubric — frozen definitions

Every enum below must mean exactly one thing, or the accuracy number in the
verification section is meaningless. **This file is frozen before scoring
begins.** If a definition changes after golden labels are written, the golden
set must be re-labelled.

---

## `auth_methods` — multi-select

An app can and often does have several. List every method the docs document for
programmatic third-party access.

| Value | Means |
|---|---|
| `oauth2` | Standard OAuth2 authorization-code or client-credentials flow |
| `api_key` | A static key/secret sent as a header or query param |
| `basic` | HTTP Basic (username:password or key:x base64) |
| `bearer_token` | A long-lived non-OAuth token in `Authorization: Bearer` |
| `jwt` | Caller signs a JWT with a private key (e.g. service accounts) |
| `session_cookie` | Auth is a browser session; no documented token flow |
| `hmac_signature` | Requests must be signed (common in crypto/payments) |
| `mtls` | Mutual TLS client certificates |
| `none` | Public API, no auth |
| `unknown` | Could not determine from fetched docs |

**Do not collapse these.** Stripe is `api_key` *and* `oauth2` (Connect).
Shopify is `api_key` (admin token) *and* `oauth2` (public apps).

## `auth_extra_gate` — the trap field

Beyond obtaining a credential, is there a *second* gate before production calls
work?

| Value | Means |
|---|---|
| `none` | Credential in hand = production access |
| `developer_token` | A separately-approved token is also required (Google Ads) |
| `app_review` | The app/integration must be reviewed before real scopes |
| `allowlist` | Your account/IP must be added by the vendor |
| `sandbox_only` | Self-serve gets sandbox; production needs approval |
| `unknown` | Not determinable from fetched docs |

## `access` — self-serve vs gated

Judged as: **can one developer, alone, with a credit card at most, reach a
working production API call today?**

| Value | Means |
|---|---|
| `self_serve` | Free signup → credential → production calls. No human in the loop |
| `trial_only` | Self-serve, but production access expires without a paid plan |
| `paid_plan` | A paid plan is required before API access exists at all |
| `admin_approval` | Requires a workspace/org admin to grant access (not a vendor human) |
| `partner_gated` | Requires vendor approval: partner program, contact-sales, application |
| `unknown` | Not determinable |

The discriminator between `paid_plan` and `partner_gated` is **who says yes**.
If money alone unlocks it → `paid_plan`. If a vendor human must approve you →
`partner_gated`.

## `api_style` — multi-select

`rest`, `graphql`, `grpc`, `soap`, `sdk_only` (no documented HTTP surface),
`webhooks_only`, `none`, `unknown`.

## `surface_breadth`

Counted over documented, callable endpoints/operations for third parties.

| Value | Threshold |
|---|---|
| `narrow` | < 15 operations, or a single object domain |
| `medium` | 15–75 operations, or 2–3 object domains |
| `broad` | > 75 operations, or 4+ object domains |
| `unknown` | Reference not reachable / not enumerable |

"Object domain" = a top-level resource family (contacts, deals, tickets…).
When endpoint count and domain count disagree, **domain count wins** — it
predicts toolkit size better than raw endpoint count.

## `mcp`

| Value | Means |
|---|---|
| `official` | Vendor ships/documents an MCP server |
| `community` | Third-party MCP server exists, vendor-unaffiliated |
| `none` | No MCP server found |
| `unknown` | Not checked / inconclusive |

This is the field the model is most confident and most wrong about. A random
GitHub wrapper is `community`, never `official`. `official` requires the vendor's
own domain or org as evidence.

## `verdict`

| Value | Means |
|---|---|
| `buildable` | Could ship a Composio toolkit today with a self-serve credential |
| `buildable_with_caveat` | Technically buildable; a gate limits coverage or testing |
| `blocked` | Cannot build without vendor action (partnership, approval, contract) |

## `easy_win` — computed, not judged

Derived in `analyze.py`, never asked of the model:

```
easy_win = access == "self_serve"
       AND auth_extra_gate == "none"
       AND "rest" in api_style or "graphql" in api_style
       AND surface_breadth in {"medium", "broad"}
       AND not already_a_composio_toolkit
```

---

## Evidence rules

Every field carries `evidence_url` + `evidence_quote`.

- The quote must appear **verbatim** in text the pipeline actually fetched from
  that URL with HTTP 200. Verified mechanically in `s4_gate.py`; normalization is
  whitespace-collapse + smart-quote folding + case-insensitive, nothing more.
- A field whose quote does not verify is forced to `unknown` and queued for a
  human. It is never silently kept.
- `unknown` is a valid, expected answer. An honest `unknown` scores better here
  than a confident guess.
