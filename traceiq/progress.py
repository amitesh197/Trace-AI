"""Live progress events for the website's step-by-step status bar.

The agents call `emit()`; whoever started the question (the API server) registers a listener
with `listen()`. Events carry the step name, status, time taken, records processed and tool calls.
"""
import contextvars
import time

_listener = contextvars.ContextVar("traceiq_progress", default=None)


def listen(callback):
    """Route this context's events to callback(event: dict). Returns a token for reset()."""
    return _listener.set(callback)


def reset(token):
    _listener.reset(token)


def emit(**event):
    cb = _listener.get()
    if cb is not None:
        event.setdefault("ts", time.time())
        try:
            cb(event)
        except Exception:
            pass


def current():
    return _listener.get()
