"""LLM access through LiteLLM, so any provider works by changing TRACEIQ_MODEL.

Every call goes through:
  1. the exact cache (the same step with the same input is never sent twice),
  2. the usage guard (per-minute pacing, stop before the daily free limit),
  3. retries with backoff for rate limits,
  4. token accounting for the per-question metrics.
Structured replies use LangChain's PydanticOutputParser with the model's JSON mode.
"""
import contextvars
import json
import os
import re
import time
import types

from dotenv import load_dotenv

from .. import llm_cache, usage
from ..tracing import traced

load_dotenv()

MODEL = os.environ.get("TRACEIQ_MODEL", "gemini/gemini-3.5-flash-lite")
FALLBACK = os.environ.get("TRACEIQ_FALLBACK_MODEL", "").strip()   # used after 2 "overloaded" errors, if set
RETRIES = int(os.environ.get("TRACEIQ_RETRIES", "6"))
PAUSE = float(os.environ.get("TRACEIQ_PAUSE_SECONDS", "0"))
KEY_VARS = ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AWS_ACCESS_KEY_ID", "OLLAMA_API_BASE")
_tokens = contextvars.ContextVar("traceiq_tokens", default=None)
QuotaExceeded = usage.QuotaExceeded


def llm_enabled() -> bool:
    mode = os.environ.get("TRACEIQ_MODE", "").lower()
    if mode in ("offline", "llm"):
        return mode == "llm"
    return any(os.environ.get(k) for k in KEY_VARS)


def start_token_count():
    """Begin counting tokens for one question; returns the counter dict."""
    c = {"prompt": 0, "completion": 0, "calls": 0, "cache_hits": 0}
    _tokens.set(c)
    return c


def _count(prompt=0, completion=0, cached=False):
    c = _tokens.get()
    if c is not None:
        if cached:
            c["cache_hits"] += 1
        else:
            c["calls"] += 1
            c["prompt"] += prompt or 0
            c["completion"] += completion or 0


def _as_response(d: dict):
    """Turn a cached dict back into an object shaped like a LiteLLM response."""
    tcs = [types.SimpleNamespace(id=t["id"], type="function",
                                 function=types.SimpleNamespace(name=t["name"], arguments=t["arguments"]))
           for t in d.get("tool_calls", [])]
    msg = types.SimpleNamespace(content=d.get("content"), tool_calls=tcs)
    usage_ns = types.SimpleNamespace(prompt_tokens=0, completion_tokens=0)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=usage_ns, cached=True)


def _to_dict(resp) -> dict:
    msg = resp.choices[0].message
    tcs = getattr(msg, "tool_calls", None) or []
    return {"content": msg.content, "tool_calls": [{"id": t.id, "name": t.function.name, "arguments": t.function.arguments}
                                                   for t in tcs]}


def _llm_outputs(resp):
    try:
        return _to_dict(resp)
    except Exception:
        return {"output": str(resp)}


@traced("llm_call", run_type="llm", process_outputs=_llm_outputs,
        metadata={"ls_provider": MODEL.split("/")[0], "ls_model_name": MODEL.split("/")[-1]})
def complete(messages: list, tools: list | None = None, temperature: float = 0.0, json_mode: bool = False):
    k = llm_cache.key("llm", MODEL, messages, tools, temperature, json_mode)
    hit = llm_cache.get("llm", k)
    if hit is not None:
        usage.after_llm_call(MODEL, cached=True)
        _count(cached=True)
        return _as_response(hit)
    import litellm  # imported lazily so offline mode works without a key
    litellm.suppress_debug_info = True
    litellm.drop_params = True  # drop settings a model doesn't support instead of failing
    kw = {"model": MODEL, "messages": messages, "temperature": temperature}
    if tools:
        kw["tools"] = tools
        kw["tool_choice"] = "auto"
    if json_mode:
        kw["response_format"] = {"type": "json_object"}
    delay, overloaded = 5, 0
    for attempt in range(RETRIES + 1):
        usage.before_llm_call(kw["model"])    # raises QuotaExceeded near the daily free limit
        try:
            if PAUSE:
                time.sleep(PAUSE)
            resp = litellm.completion(**kw)
            break
        except (litellm.RateLimitError, litellm.ServiceUnavailableError, litellm.APIConnectionError) as e:
            if attempt == RETRIES:
                raise
            if isinstance(e, litellm.ServiceUnavailableError):
                overloaded += 1
                if FALLBACK and overloaded >= 2 and kw["model"] != FALLBACK:
                    print(f"  [LLM] {MODEL} is overloaded; switching to {FALLBACK} for this call", flush=True)
                    kw["model"], delay = FALLBACK, 1
            print(f"  [LLM] {type(e).__name__}: waiting {delay}s before retry {attempt + 1}/{RETRIES} "
                  f"({str(e).splitlines()[0][:160]})", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 60)
    u = getattr(resp, "usage", None)
    pt, ct = getattr(u, "prompt_tokens", 0) or 0, getattr(u, "completion_tokens", 0) or 0
    usage.after_llm_call(kw["model"], pt, ct)
    _count(pt, ct)
    llm_cache.put("llm", k, _to_dict(resp))
    return resp


def parse_json(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(json)?|```$", "", text, flags=re.M).strip()
    m = re.search(r"[\{\[].*[\}\]]", text, flags=re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


def structured(model_cls, system: str, user: str):
    """Ask for a reply matching a Pydantic model (LangChain PydanticOutputParser + JSON mode)."""
    from langchain_core.output_parsers import PydanticOutputParser
    parser = PydanticOutputParser(pydantic_object=model_cls)
    msgs = [{"role": "system", "content": system + "\n\n" + parser.get_format_instructions()},
            {"role": "user", "content": user}]
    resp = complete(msgs, json_mode=True)
    text = resp.choices[0].message.content or ""
    try:
        return parser.parse(text)
    except Exception:
        data = parse_json(text)
        try:
            return model_cls.model_validate(data)
        except Exception:
            return None


def tool_loop(system: str, user: str, tools: list, run, max_steps: int = 1) -> tuple[dict, list]:
    """Let the model call tools. With max_steps=1 (default) the model plans every tool call in one
    turn, the tools run, and no extra call is spent on a summary."""
    from ..tools.registry import short
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    calls = []
    for step in range(max_steps):
        resp = complete(messages, tools)
        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []
        if not tool_calls:
            return parse_json(msg.content or ""), calls
        messages.append({"role": "assistant", "content": msg.content or "",
                         "tool_calls": [{"id": tc.id, "type": "function",
                                         "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                        for tc in tool_calls]})
        for tc in tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result = run(tc.function.name, args)
            calls.append({"tool": tc.function.name, "args": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": short(result)})
    return {}, calls
