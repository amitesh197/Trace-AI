"""Usage guard: keeps every service inside its free limits.

Counts LLM calls and tokens per model per day, LangSmith traces per month, and paces calls under
the per-minute limit. At TRACEIQ_WARN_AT (default 80%) of a limit it reports a warning; at
TRACEIQ_STOP_AT (default 95%) it refuses further calls, and the agents fall back to verified
answers instead of failing or being charged. Limits come from .env, so they can be changed
on the day to match whatever model is provided.
"""
import datetime as dt
import json
import os
import threading
import time
from collections import deque

from .db import ROOT

STATE_DIR = os.environ.get("TRACEIQ_STATE_DIR") or os.path.join(ROOT, "state")
FILE = os.path.join(STATE_DIR, "usage.json")
LIMITS = {
    "llm_rpm": int(os.environ.get("TRACEIQ_LLM_RPM", "10")),
    "llm_rpd": int(os.environ.get("TRACEIQ_LLM_RPD", "200")),
    "llm_tpm": int(os.environ.get("TRACEIQ_LLM_TPM", "250000")),
    "langsmith_traces_month": int(os.environ.get("TRACEIQ_LANGSMITH_TRACES_MONTH", "5000")),
}
WARN_AT = float(os.environ.get("TRACEIQ_WARN_AT", "0.8"))
STOP_AT = float(os.environ.get("TRACEIQ_STOP_AT", "0.95"))
PRICE_IN = float(os.environ.get("TRACEIQ_PRICE_IN_PER_M", "0"))     # $ per 1M input tokens (0 on the free tier)
PRICE_OUT = float(os.environ.get("TRACEIQ_PRICE_OUT_PER_M", "0"))
_lock = threading.Lock()
_minute = deque()        # timestamps of LLM calls in the last 60 s
_minute_tokens = deque() # (timestamp, tokens)


class QuotaExceeded(Exception):
    pass


def _today():
    # Gemini daily quotas reset at midnight Pacific time
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=8)).strftime("%Y-%m-%d")


def _month():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")


def _load():
    try:
        with open(FILE) as f:
            return json.load(f)
    except Exception:
        return {"days": {}, "months": {}}


def _save(d):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, FILE)


def calls_today(model: str | None = None) -> int:
    d = _load()["days"].get(_today(), {})
    return sum(v["calls"] for m, v in d.items() if model in (None, m))


def before_llm_call(model: str):
    """Wait for the per-minute limit and refuse near the daily limit."""
    with _lock:
        if calls_today(model) >= STOP_AT * LIMITS["llm_rpd"]:
            raise QuotaExceeded(f"daily free limit for {model} nearly reached ({calls_today(model)}/{LIMITS['llm_rpd']})")
    while True:
        with _lock:
            now = time.time()
            while _minute and now - _minute[0] > 60:
                _minute.popleft()
            while _minute_tokens and now - _minute_tokens[0][0] > 60:
                _minute_tokens.popleft()
            tokens = sum(t for _, t in _minute_tokens)
            if len(_minute) < LIMITS["llm_rpm"] and tokens < LIMITS["llm_tpm"]:
                _minute.append(now)
                return
            wait = 60 - (now - _minute[0]) + 0.2 if _minute else 1
        time.sleep(min(max(wait, 0.5), 5))


def after_llm_call(model: str, prompt_tokens: int = 0, completion_tokens: int = 0, cached: bool = False):
    with _lock:
        d = _load()
        day = d["days"].setdefault(_today(), {})
        m = day.setdefault(model, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cache_hits": 0})
        if cached:
            m["cache_hits"] += 1
        else:
            m["calls"] += 1
            m["prompt_tokens"] += int(prompt_tokens or 0)
            m["completion_tokens"] += int(completion_tokens or 0)
            _minute_tokens.append((time.time(), int(prompt_tokens or 0) + int(completion_tokens or 0)))
        # keep two weeks of history
        for k in sorted(d["days"])[:-14]:
            d["days"].pop(k)
        _save(d)


def traces_this_month() -> int:
    return _load()["months"].get(_month(), {}).get("traces", 0)


def tracing_allowed() -> bool:
    return traces_this_month() < STOP_AT * LIMITS["langsmith_traces_month"]


def record_trace():
    with _lock:
        d = _load()
        mo = d["months"].setdefault(_month(), {"traces": 0})
        mo["traces"] += 1
        _save(d)


def cost(prompt_tokens: int, completion_tokens: int) -> float:
    return round(prompt_tokens / 1e6 * PRICE_IN + completion_tokens / 1e6 * PRICE_OUT, 6)


def snapshot() -> dict:
    d = _load()
    day = d["days"].get(_today(), {})
    calls = sum(v["calls"] for v in day.values())
    hits = sum(v.get("cache_hits", 0) for v in day.values())
    pt = sum(v["prompt_tokens"] for v in day.values())
    ct = sum(v["completion_tokens"] for v in day.values())
    traces = traces_this_month()

    def item(name, used, limit, unit):
        pct = used / limit if limit else 0
        return {"name": name, "used": used, "limit": limit, "unit": unit, "pct": round(pct, 3),
                "status": "stop" if pct >= STOP_AT else "warn" if pct >= WARN_AT else "ok"}
    return {"date": _today(), "items": [
        item("LLM calls today", calls, LIMITS["llm_rpd"], "calls"),
        item("LangSmith traces this month", traces, LIMITS["langsmith_traces_month"], "traces"),
        item("LLM calls this minute", len(_minute), LIMITS["llm_rpm"], "calls"),
    ], "cache_hits_today": hits, "prompt_tokens_today": pt, "completion_tokens_today": ct,
        "est_cost_today": cost(pt, ct), "by_model": day}
