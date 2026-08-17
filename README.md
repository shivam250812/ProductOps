# composio-100 — API research agent

Researches 100 apps for whether each could become an agent toolkit: auth method,
self-serve vs gated, API surface, MCP status, buildability — with every claim
traced to fetched documentation text.

**The design premise: the LLM never answers from memory.** It only extracts from
pages the pipeline downloaded to `cache/`, and every field it fills must carry a
verbatim quote that is then re-checked mechanically. Claims that fail that check
are forced to `unknown`, not silently kept.

## Run it

```bash
make install                 # venv + deps
cp .env.example .env         # then fill it in
make check                   # verifies keys are actually present
make models FILTER=claude    # list real OpenRouter slugs + live prices
#   paste MODEL_EXTRACT / MODEL_JUDGE into .env

make slice                   # 5 apps end to end (~1 min) — start here
make all                     # all 100
```

`make slice` is the honest first step: it runs five apps chosen to break things —
a normal one, a known trap (`google-ads`), a JS-walled doc site (`amazon-sp-api`),
and an obscure one (`fanbasis`) — so you see the gate reject something before
spending money on 100.

## Stages

| Stage | File | What it does |
|---|---|---|
| A | `s1_discover.py` | Guess + search for canonical doc URLs → `out/candidates/` |
| B | `s2_fetch.py` | Fetch to markdown (using `ComposioToolSet` Firecrawl SDK) → `cache/<slug>/` + `_manifest.json` |
| B.5| `s0_baseline.py` | Zero-shot memory baseline to compare against |
| C | `s3_extract.py` | LLM fills the schema **from fetched text only** → `out/extract/` |
| D | `s4_gate.py` | **No LLM.** Verbatim + provenance + enum check → `out/gated/` |
| E | `s5_refute.py` | Adversarial pass to aggressively debunk LLM claims |
| F | `s7_browser_check.py` | Resolves enterprise gating ambiguity (Contact Sales vs real gate) |
| G | `s6_composio.py` | Cross-check auth against Composio's own live catalogue |
| H | `analyze.py` & `build_page.py` | Crunch accuracy metrics and build Product-Ops `index.html` |

## The gate is the whole trick

`s4_gate.py` runs three checks per field, with no model involved:

1. The cited URL is one we provably fetched with a 2xx (`cache/<slug>/_manifest.json`).
2. The quote appears **verbatim** in that document's cached text.
3. The value is inside the frozen enum in `rubric.md`.

Normalization is whitespace-collapse + smart-quote folding + casefold, and
nothing else — no edit distance, no token-overlap threshold. That constraint is
deliberate: a reviewer must be able to re-run the check by hand and reach the same
verdict. Fuzzy matching would make the gate a judgement call.

Verdicts:

- `PASS` — quote verified in the cited document.
- `PARTIAL` — ≥80% of content words present but not as a contiguous span. Treated
  as **not proven** (value dropped), but reported separately, because "paraphrased
  a real sentence" and "invented a sentence" are different failure modes and the
  write-up shouldn't conflate them.
- `FAIL` — dropped, queued for human review.
- `ABSTAIN` — the model said `unknown`. Not penalised. An honest `unknown` is the
  correct answer when the docs don't say.

Output is `out/gate_report.json`, including `field_claims_rejected` — the
pre-human hallucination count.

## Layout

```
apps.json      100 apps, hand-seeded, with identity notes on the ambiguous ones
rubric.md      frozen enum definitions — FROZEN BEFORE SCORING
schema.py      the JSON contract the model must satisfy
common.py      env, cache, polite fetching (robots.txt, concurrency cap)
llm.py         OpenRouter client + schema-validating retry loop
cache/         fetched docs — COMMITTED ON PURPOSE, this is the evidence trail
out/           candidates, extractions, gated records, reports
```

`cache/` is committed deliberately. A reviewer can `grep` any quote from the final
page and find it in the repo. Claims you can't check are just assertions.

## Notes on the stack

Routed through **OpenRouter**, which speaks the OpenAI chat-completions format —
so this uses the `openai` SDK against `openrouter.ai/api/v1`, not the Anthropic
SDK. Model slugs come from `make models`, never hardcoded: OpenRouter slugs differ
from first-party model IDs and a wrong slug is a silent 404.

`json_schema` structured output support on OpenRouter varies by model *and* by
which upstream provider serves the request, so `llm.py` tries strict mode, falls
back to `json_object`, and feeds validation errors back as a repair turn.
Correctness doesn't depend on any of that working — Stage D re-validates
everything regardless.

Scraping is polite by default: `robots.txt` respected, concurrency capped at 5
globally and 3 per app, real User-Agent, and everything cached so re-runs don't
re-hit anyone's servers. Free `httpx` + `trafilatura` is tried first and Firecrawl
only on failure, which keeps the 500-credit free tier alive across many passes.

## Known weak points

- `access` will be the worst-scoring field even after the loops. Documentation
  states auth but rarely states the approval wall. That's what Stage G is for.
- `mcp` is fast-moving and full of community wrappers; `official` requires
  vendor-domain evidence, and the model still over-claims it.
- Five apps in `apps.json` are near-unsearchable or ambiguous (`fanbasis`,
  `ipayx`, `paygent-connect`, `twenty`, `clay`). They carry `disambiguation`
  notes, and mis-identification is expected to need a human.
 
