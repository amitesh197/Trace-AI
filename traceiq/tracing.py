"""Optional LangSmith tracing. Turned on by LANGSMITH_TRACING=true and LANGSMITH_API_KEY in .env.

When off, every helper here is a no-op, so TraceIQ works the same without LangSmith.
Feedback (scores, analyst verdicts) is sent on a small background pool that is flushed and
joined when the program exits, so short-lived commands never lose feedback or crash at exit.
"""
import atexit
import concurrent.futures
import logging
import os
import threading
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))


class _Quiet(logging.Filter):
    def filter(self, record):   # harmless LangSmith notice, shown on every upload
        return "Run compression is not enabled" not in record.getMessage()


logging.getLogger("langsmith.client").addFilter(_Quiet())
_pool = None
_pending: list = []
_lock = threading.Lock()


def enabled() -> bool:
    on = os.environ.get("LANGSMITH_TRACING", os.environ.get("LANGCHAIN_TRACING_V2", "")).lower() == "true"
    return on and bool(os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY"))


def traced(name: str, run_type: str = "chain", **kw):
    """Decorator: record the function as a LangSmith run when tracing is on."""
    def deco(fn):
        try:
            from langsmith import traceable
        except ImportError:
            return fn
        return traceable(name=name, run_type=run_type, **kw)(fn)
    return deco


def current_run_id() -> str | None:
    if not enabled():
        return None
    try:
        from langsmith.run_helpers import get_current_run_tree
        rt = get_current_run_tree()
        return str(rt.id) if rt else None
    except Exception:
        return None


@lru_cache(maxsize=1)
def _client():
    from langsmith import Client
    return Client()


_pid = {}


def _project_id():
    """The project (session) id that feedback must carry. Newer LangSmith deployments reject run feedback
    without it, and the project may not exist yet on the very first trace, so: read it, else flush the
    pending uploads and read again, else create it. Only a real id is cached."""
    if "id" in _pid:
        return _pid["id"]
    name = os.environ.get("LANGSMITH_PROJECT", "default")
    c = _client()
    for attempt in ("read", "flush", "create"):
        try:
            if attempt == "flush":
                c.flush()
            proj = c.create_project(project_name=name) if attempt == "create" else c.read_project(project_name=name)
            _pid["id"] = str(proj.id)
            return _pid["id"]
        except Exception:
            continue
    return None


def send_feedback(run_id: str, key: str, score: float, comment: str = "") -> str | None:
    """Attach feedback (e.g. an analyst's verdict) to a traced answer. Returns an error message or None."""
    if not (enabled() and run_id):
        return "LangSmith tracing is off"
    try:
        pid = _project_id()
        if not pid:
            return "LangSmith project not found yet; feedback skipped"
        # TraceIQ attaches feedback to the root run of each question, so the run is its own trace
        _client().create_feedback(run_id, key=key, score=score, comment=comment or None, trace_id=run_id, session_id=pid)
        return None
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def feedback_later(run_id: str, scores: dict):
    """Send several scores in the background without holding up the answer."""
    global _pool
    if not (enabled() and run_id and scores):
        return
    with _lock:
        if _pool is None:
            _pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="langsmith-feedback")
        _pending.append(_pool.submit(lambda: [send_feedback(run_id, k, float(v)) for k, v in scores.items() if v is not None]))


_done = {"shutdown": False}


def shutdown():
    """Finish pending feedback and uploads, then stop LangSmith's background threads cleanly.

    Runs automatically just before Python starts shutting down threads (so short commands like ask.py
    never hit "can't create new thread at interpreter shutdown"), and can be called explicitly."""
    if _done["shutdown"] or not enabled():
        return
    _done["shutdown"] = True
    with _lock:
        futures = list(_pending)
    for f in futures:
        try:
            f.result(timeout=15)
        except Exception:
            pass
    clients = []
    try:
        from langsmith import run_trees
        clients.append(run_trees.get_cached_client())
    except Exception:
        pass
    if _client.cache_info().currsize:
        clients.append(_client())
    for c in clients:
        for step in ("flush", "cleanup"):
            try:
                getattr(c, step)()
            except Exception:
                pass
    if _pool is not None:
        _pool.shutdown(wait=True)


try:   # run before non-daemon threads are joined, while new threads can still start
    threading._register_atexit(shutdown)
except Exception:
    atexit.register(shutdown)
