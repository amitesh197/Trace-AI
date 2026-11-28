"""Exact cache for LLM calls: the same agent step with the same input is never sent twice.

Keyed by model + messages + tools + a data version, so regenerating the data invalidates it.
Stored in SQLite under TRACEIQ_STATE_DIR (server side).
"""
import hashlib
import json
import os
import sqlite3
import threading
import time
from functools import lru_cache

from .db import DATA_DIR
from .usage import STATE_DIR

ENABLED = os.environ.get("TRACEIQ_LLM_CACHE", "true").lower() == "true"
_lock = threading.Lock()


@lru_cache(maxsize=1)
def data_version() -> str:
    h = hashlib.sha256()
    for dp, _, files in sorted(os.walk(DATA_DIR)):
        for f in sorted(files):
            p = os.path.join(dp, f)
            h.update(f"{p}:{os.path.getsize(p)}".encode())
    return h.hexdigest()[:12]


@lru_cache(maxsize=1)
def _db():
    os.makedirs(STATE_DIR, exist_ok=True)
    con = sqlite3.connect(os.path.join(STATE_DIR, "llm_cache.sqlite"), check_same_thread=False)
    con.execute("CREATE TABLE IF NOT EXISTS llm (k TEXT PRIMARY KEY, v TEXT, t REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS answers (k TEXT PRIMARY KEY, v TEXT, t REAL)")
    return con


@lru_cache(maxsize=1)
def code_version() -> str:
    """Changes whenever the agents, tools or answer wording change, so old cached answers are never reused."""
    h = hashlib.sha256()
    pkg = os.path.dirname(os.path.abspath(__file__))
    for dp, _, files in sorted(os.walk(pkg)):
        for f in sorted(files):
            if f.endswith((".py", ".md", ".yaml")):
                with open(os.path.join(dp, f), "rb") as fh:
                    h.update(fh.read())
    return h.hexdigest()[:12]


def key(*parts) -> str:
    raw = json.dumps([data_version(), code_version(), *parts], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def get(table: str, k: str):
    if not ENABLED:
        return None
    with _lock:
        row = _db().execute(f"SELECT v FROM {table} WHERE k = ?", (k,)).fetchone()
    return json.loads(row[0]) if row else None


def put(table: str, k: str, value):
    if not ENABLED:
        return
    with _lock:
        _db().execute(f"INSERT OR REPLACE INTO {table} VALUES (?, ?, ?)", (k, json.dumps(value, default=str), time.time()))
        _db().commit()


def clear():
    with _lock:
        _db().execute("DELETE FROM llm"); _db().execute("DELETE FROM answers"); _db().commit()
