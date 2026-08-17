"""OpenRouter client (OpenAI-compatible wire format).

Why not the Anthropic SDK: this project routes through OpenRouter, which speaks
the OpenAI chat-completions shape. Model slugs are therefore OpenRouter slugs,
resolved from its /models endpoint by `make models` — never hand-written, because
a guessed slug is a silent 404 at runtime.

Structured output on OpenRouter is uneven: json_schema support varies by model
AND by which upstream provider serves the request. So we try it, and fall back to
prompt-and-parse with a repair retry. Correctness does not depend on either
working, because s4_gate.py re-validates every claim against fetched text anyway.
"""
from __future__ import annotations

import asyncio
import json
import re

from jsonschema import Draft202012Validator
from openai import AsyncOpenAI

from common import OUT, env, log, write_json

_client: AsyncOpenAI | None = None


def client() -> AsyncOpenAI:
    global _client
    if _client is None:
        if env("OPENAI_API_KEY", required=False):
            _client = AsyncOpenAI(
                api_key=env("OPENAI_API_KEY"),
                max_retries=3,
            )
        else:
            _client = AsyncOpenAI(
                api_key=env("OPENROUTER_API_KEY"),
                base_url=env("OPENROUTER_BASE_URL", required=False,
                             default="https://openrouter.ai/api/v1"),
                default_headers={
                    "HTTP-Referer": "https://github.com/local/composio-100",
                    "X-Title": "composio-100-research",
                },
                max_retries=3,
            )
    return _client


def model(kind: str) -> str:
    """kind is 'extract', 'judge', or 'baseline'."""
    var = {"extract": "MODEL_EXTRACT", "judge": "MODEL_JUDGE", "baseline": "MODEL_EXTRACT"}[kind]
    val = env(var, required=False)
    if not val:
        raise SystemExit(
            f"\n  {var} is not set in .env\n"
            f"  Run `make models` to list valid OpenRouter slugs, pick one, and\n"
            f"  paste it in. Do not guess the slug — an invalid slug 404s.\n"
        )
    return val


_sems: dict[object, asyncio.Semaphore] = {}


def _semaphore() -> asyncio.Semaphore:
    """LLM concurrency is capped separately from fetch concurrency: free-tier
    models rate-limit aggressively, and a burst of parallel calls turns into a
    wall of 429s that looks like a model failure.

    Keyed by running loop for the same reason as `common._robots_lock` — an
    asyncio primitive cached across loops fails under contention only.
    """
    loop = asyncio.get_running_loop()
    sem = _sems.get(loop)
    if sem is None:
        sem = _sems[loop] = asyncio.Semaphore(
            int(env("LLM_CONCURRENCY", required=False, default="4"))
        )
    return sem


def _is_rate_limit(e: Exception) -> bool:
    s = str(e).lower()
    return "429" in s or "rate limit" in s or "rate-limit" in s or "too many requests" in s


_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)


def _coerce(obj, schema: dict | None = None):
    """Repair only shape errors whose intent is UNAMBIGUOUS:

      - a single-element list where a scalar belongs  ["x"]  -> "x"
      - a bare scalar where the schema declares an array  "REST" -> ["REST"]

    Deliberately narrow. Anything more — coercing "high" to a number, relocating
    misplaced keys, truncating prose to fit an enum, mapping "API keys" onto the
    api_key enum — would be the pipeline guessing at meaning, which is exactly
    what this project refuses to do. Everything else goes back to the model as a
    repair turn, and a model that still can't comply is a finding about the model.
    """
    props = (schema or {}).get("properties") or {}

    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            sub = props.get(k) or {}
            v = _coerce(v, sub if sub.get("type") == "object" else None)
            # scalar -> single-item array, when the schema asked for an array
            if sub.get("type") == "array" and isinstance(v, (str, int, float, bool)):
                v = [v]
            out[k] = v
        return out

    if isinstance(obj, list):
        if len(obj) == 1 and isinstance(obj[0], (str, int, float, bool)):
            return obj[0]
        return [_coerce(v) for v in obj]

    return obj


def _extract_json(text: str) -> dict:
    """Pull a JSON object out of a model response that may be fenced or prefaced."""
    text = (text or "").strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    if not text.startswith("{"):
        i, j = text.find("{"), text.rfind("}")
        if i >= 0 and j > i:
            text = text[i:j + 1]
    return json.loads(text)


# --------------------------------------------------------------- token spend

_spend = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}


def spend_report() -> dict:
    return dict(_spend)


def _record(usage) -> None:
    _spend["calls"] += 1
    if usage:
        _spend["prompt_tokens"] += getattr(usage, "prompt_tokens", 0) or 0
        _spend["completion_tokens"] += getattr(usage, "completion_tokens", 0) or 0


def flush_spend() -> None:
    write_json(OUT / "spend.json", spend_report())
    log(f"  spend: {_spend['calls']} calls, "
        f"{_spend['prompt_tokens']:,} in / {_spend['completion_tokens']:,} out tokens")


# ------------------------------------------------------------------ the call

async def complete_json(
    *,
    kind: str,
    system: str,
    user: str,
    schema: dict,
    schema_name: str = "record",
    max_tokens: int = 4000,
    attempts: int | None = None,
) -> dict:
    """Return a dict that validates against `schema`, or raise.

    Validation failures are fed back to the model verbatim as a repair turn —
    cheaper and more reliable than trying to coerce a malformed object locally.
    """
    # More repair turns than you would allow a paid model: on a free tier the
    # retries cost nothing, and weak models often need several to stop
    # inventing enum values.
    if attempts is None:
        attempts = int(env("LLM_ATTEMPTS", required=False, default="5"))
    validator = Draft202012Validator(schema)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    last_err = ""
    attempt = 0
    rate_limit_waits = 0
    max_rate_limit_waits = 6          # ~5+10+20+40+60+60s of patience

    while attempt < attempts:
        attempt += 1
        kwargs: dict = {
            "model": model(kind),
            "messages": messages,
            "max_tokens": max_tokens,
            # Low but not zero. Zero makes a stuck model repeat the same
            # malformed output on every repair turn.
            "temperature": 0.1,
        }
        # Only ask for strict json_schema on the first attempt. If the provider
        # rejects it we drop to plain JSON mode rather than burning retries.
        if attempt == 1:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            async with _semaphore():
                resp = await client().chat.completions.create(**kwargs)
        except Exception as e:
            msg = str(e)
            last_err = msg
            # Provider doesn't support structured output -> retry without it.
            if attempt == 1 and any(
                s in msg.lower()
                for s in ("response_format", "json_schema", "not supported", "unsupported")
            ):
                log("    json_schema unsupported for this model; falling back "
                    "to json_object mode")
                continue
            # Rate limits are expected on free tiers and are not a model failure.
            # Back off hard and do NOT consume a schema-repair attempt.
            if _is_rate_limit(e) and rate_limit_waits < max_rate_limit_waits:
                rate_limit_waits += 1
                delay = min(60, 5 * 2 ** (rate_limit_waits - 1))
                log(f"    rate limited; waiting {delay}s "
                    f"({rate_limit_waits}/{max_rate_limit_waits})")
                await asyncio.sleep(delay)
                attempt -= 1        # a 429 is not a failed schema attempt
                continue
            if attempt == attempts:
                raise
            await asyncio.sleep(1.5 * attempt)
            continue

        _record(resp.usage)
        content = resp.choices[0].message.content or ""

        try:
            obj = _coerce(_extract_json(content), schema)
        except Exception as e:
            last_err = f"response was not parseable JSON: {e}"
        else:
            errors = sorted(validator.iter_errors(obj), key=lambda e: list(e.path))
            if not errors:
                return obj
            last_err = "\n".join(
                f"- at {'/'.join(map(str, e.path)) or '(root)'}: {e.message}"
                for e in errors[:12]
            )

        log(f"    attempt {attempt} invalid; repairing")
        messages += [
            {"role": "assistant", "content": content},
            {"role": "user", "content":
                "Your previous output did not satisfy the schema:\n"
                f"{last_err}\n\n"
                "Return ONLY the corrected JSON object. Same rules as before: every "
                "quote must be copied verbatim from the provided sources, and any "
                "field you cannot evidence must be \"unknown\" with an empty quote."},
        ]

    raise RuntimeError(f"schema never satisfied after {attempts} attempts: {last_err}")
