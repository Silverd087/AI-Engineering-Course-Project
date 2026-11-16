"""One function for every model call: strict JSON-schema output, timing, usage and cost.

    call(model, instructions, user_input, schema, schema_name, rep=0) -> dict

Returns {"status", "parsed", "raw", "error", "latency_ms", "input_tokens",
         "output_tokens", "cost_usd", "model", "cached"}.

* Structured output: the Responses API with text.format = json_schema, strict=True.
  A reply that still fails to parse is status "schema_error" (never silently fixed).
* Retries: SDK retries are off; we retry 429/5xx/connection errors ourselves and only
  time the attempt that succeeded, so retries never inflate latency.
* Cache: every successful call is stored under results/.cache/<sha256>.json, keyed on
  model + prompt + input + schema + settings + `rep`. Re-running the harness re-uses
  the recorded answer *and its original latency/usage*, so numbers stay reproducible and
  reruns are free. Use a different `rep` to deliberately ask the same question again
  (the judge self-consistency test does this).
"""
import hashlib
import json
import os
import time

from . import config

RETRYABLE = {408, 409, 429, 500, 502, 503, 504}
_client = None


def _openai():
    global _client
    if _client is None:
        import openai
        _client = openai.OpenAI(max_retries=0, timeout=config.REQUEST_TIMEOUT_S)
    return _client


def cost_usd(model, input_tokens, output_tokens):
    p = config.PRICES_PER_MTOK.get(model)
    if not p or input_tokens is None or output_tokens is None:
        return None
    return (input_tokens * p["input"] + output_tokens * p["output"]) / 1e6


def _settings(model):
    if config.is_reasoning_model(model):
        return {"reasoning": {"effort": config.REASONING_EFFORT}}
    return {"temperature": config.TEMPERATURE}


def _key(model, instructions, user_input, schema, rep):
    blob = json.dumps([model, instructions, user_input, schema, _settings(model),
                       config.MAX_OUTPUT_TOKENS, rep], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def preflight():
    """Fail fast with a clear message (one tiny call) instead of writing 162 api_error rows."""
    if config.STUB:
        return
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("Cannot start: set OPENAI_API_KEY in Project 1/.env or your environment (never commit it).")
    import openai
    try:
        _openai().responses.create(model=config.SYSTEM_MODEL, input="Reply with: ok", max_output_tokens=16,
                                   store=False)
    except openai.APIStatusError as e:
        hint = (" The account has no credits: add some at https://platform.openai.com/settings/organization/billing"
                if "insufficient_quota" in str(e) or "credit_balance" in str(e) else "")
        raise SystemExit(f"Cannot start: the OpenAI API answered {e.status_code}.{hint}\n  {e.message}")
    except openai.APIConnectionError as e:
        raise SystemExit(f"Cannot start: cannot reach the OpenAI API ({e}).")


def call(model, instructions, user_input, schema, schema_name, rep=0, use_cache=True, retries=4):
    if config.STUB:
        from . import stub
        return stub.fake(model, instructions, user_input, schema_name, rep)
    key = _key(model, instructions, user_input, schema, rep)
    path = config.CACHE / f"{key}.json"
    if use_cache and path.exists():
        out = json.loads(path.read_text(encoding="utf-8"))
        out["cached"] = True
        return out

    if not os.environ.get("OPENAI_API_KEY"):
        return {"status": "api_error", "error": "OPENAI_API_KEY is not set (put it in Project 1/.env)",
                "parsed": None, "raw": "", "model": model, "cached": False}

    import openai
    kwargs = {
        "model": model, "instructions": instructions, "input": user_input, "store": False,
        "max_output_tokens": config.MAX_OUTPUT_TOKENS,
        "text": {"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}},
        **_settings(model),
    }
    last = ""
    for attempt in range(retries + 1):
        t0 = time.perf_counter()
        try:
            resp = _openai().responses.create(**kwargs)
        except openai.APITimeoutError as e:
            out = {"status": "timeout", "error": str(e), "latency_ms": round((time.perf_counter() - t0) * 1000)}
            break
        except openai.APIStatusError as e:
            no_credit = "insufficient_quota" in str(e) or "credit_balance" in str(e)
            if e.status_code in RETRYABLE and attempt < retries and not no_credit:
                last = f"{e.status_code}: {e.message}"
                time.sleep(2 ** attempt * 2)
                continue
            out = {"status": "api_error", "error": f"{e.status_code}: {e.message}"}
            break
        except openai.APIConnectionError as e:
            last = str(e)
            if attempt < retries:
                time.sleep(2 ** attempt * 2)
                continue
            out = {"status": "api_error", "error": f"connection: {last}"}
            break
        latency = round((time.perf_counter() - t0) * 1000)
        usage = resp.usage
        raw = resp.output_text or ""
        refusal = next((c.refusal for it in (resp.output or []) for c in (getattr(it, "content", None) or [])
                        if getattr(c, "type", "") == "refusal"), "")
        out = {"raw": raw, "latency_ms": latency,
               "input_tokens": usage.input_tokens if usage else None,
               "output_tokens": usage.output_tokens if usage else None,  # includes reasoning tokens
               "stop_reason": resp.status}
        if refusal:
            out.update(status="refusal", error=refusal[:300], parsed=None)
        elif resp.status == "incomplete":
            out.update(status="schema_error", parsed=None,
                       error=f"incomplete: {getattr(resp.incomplete_details, 'reason', '')}")
        else:
            try:
                out.update(status="ok", parsed=json.loads(raw), error=None)
            except json.JSONDecodeError as e:
                out.update(status="schema_error", parsed=None, error=f"invalid JSON: {e}")
        break
    else:  # pragma: no cover
        out = {"status": "api_error", "error": f"gave up: {last}"}

    out.setdefault("parsed", None)
    out.setdefault("raw", "")
    out["model"] = model
    out["cost_usd"] = cost_usd(model, out.get("input_tokens"), out.get("output_tokens"))
    out["cached"] = False
    if out["status"] in ("ok", "refusal", "schema_error"):  # real model behaviour -> cache it
        config.CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out
