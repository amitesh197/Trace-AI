"""TraceIQ API server: serves the ZS analyst site (/zs) and the rep site (/rep).

  uvicorn server.api:app --port 8000
  # shared on a network:  uvicorn server.api:app --host 0.0.0.0 --port 8000

Questions run in background workers; every agent step is streamed to the browser over a
WebSocket. ZS analysts receive every user's live events (so a rep's question appears on the
ZS site in real time); everyone else receives only their own.
"""
import asyncio
import base64
import concurrent.futures
import contextlib
import datetime as dt
import hashlib
import hmac
import io
import json
import os
import secrets
import sys
import threading
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pandas as pd  # noqa: E402
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from traceiq import window as jw  # noqa: E402
from traceiq import (advisor, bulk, dashboard, lessons, memory, progress, recommender, reports, summary, tracing,  # noqa: E402
                     usage, vectors, whatif)
from traceiq.access import AccessDenied, list_users, load_user, verify_password  # noqa: E402
from traceiq.agents.graph import ask  # noqa: E402
from traceiq.agents.llm import MODEL, llm_enabled  # noqa: E402
from traceiq.db import query, source_description  # noqa: E402
from traceiq.names import find as find_names  # noqa: E402

@contextlib.asynccontextmanager
async def lifespan(_app):
    BROKER.loop = asyncio.get_running_loop()
    t0 = time.time()
    print("  [TraceIQ] preparing data, dashboards and models ...", flush=True)
    await asyncio.to_thread(_warm)        # ready before the first page is served
    print(f"  [TraceIQ] ready in {time.time() - t0:.0f}s: open http://localhost:8000/zs and http://localhost:8000/rep", flush=True)
    yield
    tracing.shutdown()


app = FastAPI(title="TraceIQ", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
SITES = {"zs": {"analyst", "self_serve"}, "rep": {"rep"}}
POOL = concurrent.futures.ThreadPoolExecutor(max_workers=int(os.environ.get("TRACEIQ_WORKERS", "4")))
JOBS: dict[str, dict] = {}
CONV: dict[tuple, dict] = {}


# ================================================================ auth
def _secret() -> bytes:
    s = os.environ.get("TRACEIQ_SECRET")
    if s:
        return s.encode()
    p = os.path.join(usage.STATE_DIR, "secret.key")
    os.makedirs(usage.STATE_DIR, exist_ok=True)
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(secrets.token_hex(32))
    with open(p) as f:
        return f.read().strip().encode()


def make_token(user_id: str, site: str, hours: int = 12) -> str:
    exp = int(time.time()) + hours * 3600
    raw = f"{user_id}|{site}|{exp}"
    sig = hmac.new(_secret(), raw.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{raw}|{sig}".encode()).decode()


def read_token(token: str) -> tuple[str, str]:
    try:
        user_id, site, exp, sig = base64.urlsafe_b64decode(token.encode()).decode().split("|")
    except Exception:
        raise HTTPException(401, "invalid session")
    good = hmac.new(_secret(), f"{user_id}|{site}|{exp}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, sig) or int(exp) < time.time():
        raise HTTPException(401, "session expired, please sign in again")
    return user_id, site


class User:
    def __init__(self, user_id, site):
        self.ctx = load_user(user_id)    # access is re-read and re-checked on every request
        if self.ctx.is_expired():
            raise HTTPException(403, f"access expired on {self.ctx.expires}")
        self.id, self.site, self.role, self.name = user_id, site, self.ctx.role, self.ctx.name


def current_user(authorization: str = Header("")) -> User:
    token = authorization.replace("Bearer ", "").strip()
    if not token:
        raise HTTPException(401, "please sign in")
    return User(*read_token(token))


def rep_only(u: User = Depends(current_user)) -> User:
    if u.role != "rep":
        raise HTTPException(403, "the HCP advisor is for reps")
    return u


def analyst(u: User = Depends(current_user)) -> User:
    if u.role != "analyst":
        raise HTTPException(403, "analysts only")
    return u


# ================================================================ live events
class Broker:
    def __init__(self):
        self.subs: list[tuple[WebSocket, User, asyncio.Queue]] = []
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock = threading.Lock()

    def publish(self, event: dict):
        if self.loop is None:
            return
        with self.lock:
            subs = list(self.subs)
        for ws, u, q in subs:
            if u.role == "analyst" or event.get("user_id") == u.id:
                self.loop.call_soon_threadsafe(q.put_nowait, event)


BROKER = Broker()


def _warm():
    """Prepare the slow parts in the background so the first page loads fast."""
    for step in (lambda: query("SELECT 1 FROM jib_aws.iconnect_final_call_plan_out LIMIT 1"), summary.change_events,
                 summary.funnel_counts, summary.territory_stats, summary._overlap_table, summary._heatmap, recommender.model_info, lambda: find_names(load_user("cor_analyst"), "warm up")):
        try:
            step()
        except Exception as e:
            print(f"  [warm-up] {type(e).__name__}: {e}", flush=True)





@app.websocket("/ws")
async def ws(websocket: WebSocket, token: str = ""):
    try:
        u = User(*read_token(token))
    except HTTPException:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    BROKER.loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    with BROKER.lock:
        BROKER.subs.append((websocket, u, q))
    try:
        await websocket.send_json({"type": "hello", "user": u.name, "role": u.role})
        while True:
            ev = await q.get()
            await websocket.send_text(json.dumps(ev, default=str))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        with BROKER.lock:
            BROKER.subs = [s for s in BROKER.subs if s[0] is not websocket]


# ================================================================ helpers
def _clean(o):
    """JSON-safe copy of an agent result (drops the AccessContext and big internals)."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if k not in ("ctx",)}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    return str(o)


def _trace_path(u: User, out: dict):
    from traceiq.tools.trace_tools import trace_customer
    it = out.get("intake", {})
    if not (it.get("jnj_id") and it.get("territory")) or not out.get("access", {}).get("allowed"):
        return None
    try:
        stages = trace_customer(u.ctx, it["jnj_id"], it["territory"])["stages"]
    except Exception:
        return None
    events = {}
    for f in out.get("quality", {}).get("findings", []):
        if " between " in f.get("change", ""):
            kind, rest = f["change"].split(" between ", 1)
            events[rest.split(" and ")[1]] = {"kind": kind, "rules": [m["rule"] for m in f["explained_by"]]}
    return [{"stage": s["stage"], "label": s["label"], "present": s["present"],
             "target": bool(s["record"] and s["record"]["cp_tgt_flag"] == "TRUE"), "event": events.get(s["stage"])} for s in stages]


def _view(u: User, out: dict) -> dict:
    r = out.get("response", {})
    m = out.get("metrics", {})
    checks = [c["result"] for c in out.get("rules", {}).get("checks", []) if isinstance(c.get("result"), dict) and "check" in c["result"]]
    parts = []
    for p in out.get("parts", []) or []:
        parts.append({"question": p.get("intake", {}).get("question"), "answer": p.get("response", {}).get("answer"),
                      "status": p.get("response", {}).get("status"), "trace_path": _trace_path(u, p),
                      "rules": [m_["rule"] for f in p.get("quality", {}).get("findings", []) for m_ in f["explained_by"]]})
    return _clean({
        "answer": r.get("answer"), "status": r.get("status"), "confidence": out.get("quality", {}).get("confidence"),
        "written_by": r.get("written_by"), "email_subject": r.get("email_subject"), "email_body": r.get("email_body"),
        "memory_note": r.get("memory_note"), "name_note": r.get("name_note"), "fact_check": r.get("fact_check", []),
        "candidates": r.get("candidates", []), "cached": bool(r.get("cached")), "intake": {k: out.get("intake", {}).get(k) for k in
                                                                                           ("jnj_id", "territory", "team", "intent", "source")},
        "trace_path": None if parts else _trace_path(u, out), "parts": parts,
        "checks": [{"rule": c["rule"], "result": c["result"], "action": c.get("action"), "explanation": c["explanation"]} for c in checks],
        "knowledge": [{"title": k.get("title"), "rule": k.get("rule"), "score": k.get("score")} for k in out.get("rules", {}).get("knowledge", [])],
        "steps": out.get("steps", []), "metrics": {k: v for k, v in m.items() if k != "steps"}, "notes": out.get("notes", []),
        "evidence": [{"tool": c.get("tool"), "args": c.get("args"), "result": c.get("result")} for c in (out.get("evidence") or [])[:24]],
        "access": out.get("access", {}), "run_id": out.get("run_id")})


def _submit(u: User, kind: str, label: str, fn) -> str:
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"id": job_id, "user_id": u.id, "kind": kind, "status": "running", "label": label, "created": time.time()}
    base = {"job_id": job_id, "user_id": u.id, "user_name": u.name, "role": u.role, "site": u.site, "kind": kind}
    BROKER.publish({**base, "type": "job_started", "question": label})

    def work():
        tok = progress.listen(lambda e: BROKER.publish({**base, **e}))
        try:
            result = fn()
            JOBS[job_id].update(status="done", result=result)
            BROKER.publish({**base, "type": "job_done", "status": result.get("status", "done") if isinstance(result, dict) else "done",
                            "summary": (result.get("answer") or result.get("summary") or "")[:400] if isinstance(result, dict) else "",
                            "seconds": result.get("metrics", {}).get("seconds") if isinstance(result, dict) else None})
        except Exception as e:
            JOBS[job_id].update(status="error", error=f"{type(e).__name__}: {e}")
            BROKER.publish({**base, "type": "job_done", "status": "ERROR", "summary": str(e)[:300]})
        finally:
            progress.reset(tok)
    POOL.submit(work)
    return job_id


# ================================================================ sign-in and session
class Login(BaseModel):
    user_id: str
    password: str
    site: str = "zs"


@app.post("/api/login")
def login(body: Login):
    uid = body.user_id.strip()
    users = list_users()
    if uid not in users or not verify_password(uid, body.password):
        raise HTTPException(401, "User ID or password is incorrect.")
    ctx = load_user(uid)
    if ctx.role not in SITES.get(body.site, set()):
        other = "rep site" if ctx.role == "rep" else "ZS analyst site"
        raise HTTPException(403, f"This account signs in on the {other}.")
    if ctx.is_expired():
        raise HTTPException(403, f"Access expired on {ctx.expires}.")
    memory.save_profile(ctx)
    return {"token": make_token(uid, body.site), "user": _me(User(uid, body.site))}


def _me(u: User) -> dict:
    return {"user_id": u.id, "name": u.name, "role": u.role, "site": u.site,
            "teams": "ALL" if u.ctx.all_teams else sorted(u.ctx.teams), "expires": u.ctx.expires}


@app.get("/api/me")
def me(u: User = Depends(current_user)):
    return {**_me(u), "system": {"model": MODEL if llm_enabled() else None, "ai": llm_enabled(), "data": source_description(),
                                 "memory": memory.status(), "vectors": vectors.provider_note(), "langsmith": tracing.enabled()}}


@app.get("/api/examples")
def examples(u: User = Depends(current_user)):
    cases = pd.read_csv(os.path.join(ROOT, "evals", "answer_key", "test_cases.csv"), dtype=str, keep_default_na=False)
    out = []
    for c in cases.to_dict("records"):
        terrs = [t for t in c["territory"].split(";") if t]
        if terrs and all(u.ctx.can_see(t) for t in terrs):
            out.append(c["question"])
    pref = [q for q in out if "dropped" in q.lower() or "rep added" in q.lower()]
    return {"examples": (pref[:3] + [q for q in out if q not in pref][:3])[:6]}


# ================================================================ ask
class AskBody(BaseModel):
    question: str
    conversation_id: str = "default"
    use_ai: bool | None = None


@app.post("/api/ask")
def post_ask(body: AskBody, u: User = Depends(current_user)):
    q = body.question.strip()
    if not q:
        raise HTTPException(400, "empty question")
    conv_key = (u.id, body.conversation_id)
    use_ai = llm_enabled() if body.use_ai is None else (body.use_ai and llm_enabled())

    def run():
        out = ask(q, u.id, use_llm=use_ai, ctx=u.ctx, context=CONV.get(conv_key))
        view = _view(u, out)
        it = out.get("intake", {})
        m = out.get("metrics", {})
        turn = memory.add_turn(u.id, {
            "question": q, "answer": view["answer"], "status": view["status"], "confidence": view["confidence"],
            "written_by": view["written_by"], "jnj_id": it.get("jnj_id"), "territory": it.get("territory"), "role": u.role,
            "rules": m.get("deciding_rules", []), "review": "Pending" if view["status"] in ("ANSWERED", "ROUTED_TO_ANALYST") else "Not needed",
            "review_note": "", "run_id": out.get("run_id"),
            **{k: m.get(k) for k in ("seconds", "groundedness", "hallucinated", "retrieval_hit", "llm_calls", "cache_hits",
                                     "prompt_tokens", "completion_tokens", "est_cost", "answer_cached")}})
        vectors.add_history(u.id, turn)
        if view["status"] in ("ANSWERED", "ROUTED_TO_ANALYST") and (it.get("jnj_id") or it.get("territory")):
            CONV[conv_key] = {"question": q, "jnj_id": it.get("jnj_id"), "territory": it.get("territory")}
        view["turn"] = {"user_id": u.id, "sk": turn["sk"], "id": turn["id"]}
        return view
    return {"job_id": _submit(u, "ask", q, run)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, u: User = Depends(current_user)):
    j = JOBS.get(job_id)
    if not j or (j["user_id"] != u.id and u.role != "analyst"):
        raise HTTPException(404, "not found")
    return {k: v for k, v in j.items() if k != "bytes"}


@app.post("/api/conversation/reset")
def reset_conv(body: dict, u: User = Depends(current_user)):
    CONV.pop((u.id, body.get("conversation_id", "default")), None)
    return {"ok": True}


# ================================================================ history, rules, names
@app.get("/api/history")
def history(q: str = "", days: int | None = None, u: User = Depends(current_user)):
    recent = [{k: t.get(k) for k in ("time", "question", "status", "confidence", "review", "seconds")}
              for t in memory.recent_turns(u.id, 100)]
    hits = vectors.search_history(u.id, q, k=8, since_days=days) if q.strip() else []
    return {"recent": recent, "hits": hits}


@app.get("/api/rules")
def rules(quarter: str = "Q3'26", team: str = "", q: str = "", u: User = Depends(current_user)):
    """Rules library. A team code (106-KS) shows only that team's rules plus the rules for every team; a therapeutic
    area (106) shows all its teams; any other words rank the rules by meaning."""
    import re
    codes = re.findall(r"\b\d{3}-[A-Z0-9]{2}\b", q.upper())
    tas = [] if codes else re.findall(r"\b(106|200|250)\b", q)
    text = re.sub(r"\b\d{3}-[A-Za-z0-9]{2}\b|\b(106|200|250)\b", " ", q).strip()
    teams_f = set(codes) | ({team} if team else set())
    order = {"OVERVIEW": 0, "INPUT": 1, "JCPM": 2, "OUTPUT": 3, "DOCUMENT": 4}
    items = vectors.all_rules(quarter)

    def applies(r):
        t = r.get("teams", ",ALL,")
        if teams_f:
            return ",ALL," in t or any(f",{x}," in t for x in teams_f)
        if tas:
            return ",ALL," in t or any(f",{a}-" in t for a in tas)
        return True
    items = [r for r in items if applies(r) and (teams_f or tas or text or r.get("rule") != "TEAM")]
    if text:
        ranked = {x["id"]: x["score"] for x in vectors.search_rules(text, quarter, None, k=60)}
        items = [dict(r, score=ranked[r["id"]]) for r in items if r["id"] in ranked]
        items.sort(key=lambda r: -r["score"])
    else:
        items.sort(key=lambda r: (",ALL," in r.get("teams", ""), order.get(r.get("stage"), 9), r.get("rule") == "TEAM", r["id"]))
    for r in items:
        r["scope"] = "every team" if ",ALL," in r.get("teams", "") else r.get("teams", "").strip(",").replace(",", ", ")
    return {"rules": items, "filter": {"teams": sorted(teams_f), "areas": tas, "text": text},
            "quarters": sorted({r["quarter"] for r in vectors.all_rules()})}


@app.get("/api/hcp/search")
def hcp_search(q: str, team: str = "", u: User = Depends(current_user)):
    q = q.strip()
    if q.isdigit() and len(q) >= 3:            # a full or partial JNJ ID
        ids = [r["jnj_id"] for r in query("SELECT DISTINCT jnj_id FROM jib_aws.jnj_territory_index WHERE jnj_id LIKE ? ORDER BY jnj_id LIMIT 200",
                                          [q + "%"])]
        out = []
        for j in ids:
            terrs = [r["territory"] for r in query("SELECT DISTINCT territory FROM jib_aws.jnj_territory_index WHERE jnj_id = ?", [j])]
            terrs = [t for t in terrs if u.ctx.can_see(t) and (not team or t.startswith(team))]
            if terrs:
                m = query("SELECT full_name, city FROM jib_aws.hcp_master WHERE jnj_id = ?", [j])
                out.append({"jnj_id": j, "full_name": m[0]["full_name"] if m else "", "city": m[0]["city"] if m else "", "territories": sorted(terrs)})
            if len(out) >= 8:
                break
        return {"results": out}
    return {"results": find_names(u.ctx, q, "", team)}


@app.get("/api/territories")
def territories(team: str = "", hcp_only: bool = False, u: User = Depends(current_user)):
    rows = query("""SELECT territory, any_value(territory_name) AS name, any_value(selling_div_code) AS team,
                    COUNT(*) AS records, SUM(CASE WHEN cp_tgt_flag='TRUE' THEN 1 ELSE 0 END) AS targets
                    FROM jib_aws.iconnect_final_call_plan_out GROUP BY territory ORDER BY territory""")
    hcp_teams = {r["team_id"] for r in query("SELECT team_id FROM jib_aws.team_type WHERE customer_type = 'PROF'")}
    rows = [r for r in rows if u.ctx.can_see(r["territory"]) and (not team or r["team"] == team) and (not hcp_only or r["team"] in hcp_teams)]
    return {"territories": [{**r, "records": int(r["records"]), "targets": int(r["targets"])} for r in rows[:2000]]}


@app.get("/api/overlaps")
def get_overlaps(territory: str = "", team: str = "", kind: str = "", u: User = Depends(current_user)):
    if territory and not u.ctx.can_see(territory):
        raise HTTPException(403, "not your territory")
    return summary.overlaps(u.ctx, territory, team, kind)


@app.get("/api/hcp/{jnj_id}/history")
def hcp_hist(jnj_id: str, u: User = Depends(current_user)):
    terrs = [r["territory"] for r in query("SELECT DISTINCT territory FROM jib_aws.jnj_territory_index WHERE jnj_id = ?", [jnj_id])]
    if not terrs:
        raise HTTPException(404, f"{jnj_id} is not in any pipeline table this quarter")
    if not any(u.ctx.can_see(t) for t in terrs):
        raise HTTPException(403, "this HCP is not in your teams")
    h = summary.hcp_history(u.ctx, jnj_id)
    h["pipeline_territories"] = [t for t in sorted(terrs) if u.ctx.can_see(t)]
    name = query("SELECT full_name, primary_spec, city, acct_typ, customer_status FROM jib_aws.hcp_master WHERE jnj_id = ?", [jnj_id])
    return {**h, "profile": name[0] if name else {}, "coverage": whatif.coverage(u.ctx, jnj_id)}


@app.get("/api/hcp/{jnj_id}/coverage")
def hcp_coverage(jnj_id: str, u: User = Depends(current_user)):
    return {"coverage": whatif.coverage(u.ctx, jnj_id)}


# ================================================================ plan explorer (clickable dashboards)
@app.get("/api/plan/territories")
def plan_territories(u: User = Depends(current_user)):
    return {"territories": summary.territories_for(u.ctx)}


@app.get("/api/plan/changes")
def plan_changes(rule: str = "", territory: str = "", action: str = "", limit: int = 60, u: User = Depends(current_user)):
    if territory and not u.ctx.can_see(territory):
        raise HTTPException(403, "not your territory")
    return summary.changes_for(u.ctx, rule, territory, action, min(limit, 200))


# ================================================================ JCPM window insights
def _day(day):
    d = int(day or jw.current_day())
    return max(1, min(int(jw.config()["days"]) + 1, d))


@app.get("/api/window/meta")
def window_meta(u: User = Depends(current_user)):
    c = jw.config()
    return {"days": int(c["days"]), "start": c["start"], "end": c["end"], "current_day": jw.current_day()}


@app.get("/api/window/brief")
def window_brief(day: int | None = None, use_ai: bool = True, u: User = Depends(rep_only)):
    return jw.brief(u.ctx, _day(day), use_llm=use_ai and llm_enabled())


@app.get("/api/window/overview")
def window_overview(day: int | None = None, u: User = Depends(current_user)):
    return jw.overview(u.ctx, _day(day))


@app.get("/api/window/team")
def window_team(team: str, day: int | None = None, u: User = Depends(current_user)):
    if not u.ctx.can_see(team):
        raise HTTPException(403, "not your team")
    me = None
    if u.role == "rep":
        t = jw.home_territory(u.ctx)
        r = jw.roster()[jw.roster().territory == t]
        me = r.rep_id.iloc[0] if len(r) else None
    return jw.team_view(u.ctx, team, _day(day), me)


@app.get("/api/window/ta")
def window_ta(ta: str, day: int | None = None, u: User = Depends(current_user)):
    if u.role == "rep" and not any(t.startswith(ta) for t in u.ctx.teams):
        raise HTTPException(403, "not your therapeutic area")
    return jw.ta_view(u.ctx, ta, _day(day))


@app.get("/api/window/report")
def window_report(period: str = "daily", day: int | None = None, team: str = "", format: str = "pdf", u: User = Depends(current_user)):
    d = _day(day)
    if d <= 1:
        raise HTTPException(400, "the window has just opened: there is no activity to report yet")
    if team and not u.ctx.can_see(team):
        raise HTTPException(403, "not your team")
    frames = jw.report_frames(u.ctx, "daily" if period == "daily" else "wtd", d, team or None)
    when = f"day {d - 1} ({jw.date_of(d - 1)})" if period == "daily" else f"days 1 to {d - 1} ({jw.config()['start']} to {jw.date_of(d - 1)})"
    title = f"JCPM window {'daily' if period == 'daily' else 'window-to-date'} report, {when}"
    fname = f"jcpm_window_{'daily' if period == 'daily' else 'to_date'}_day{d - 1}.{format}"
    if format == "xlsx":
        return Response(reports.excel(frames), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={fname}"})
    body = reports.pdf(title, u.name + (" (teammates anonymised)" if u.role == "rep" else ""), [(k, v) for k, v in frames.items() if len(v)])
    return Response(body, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={fname}"})


# ================================================================ HCP advisor and quarter trends
@app.get("/api/advisor")
def get_advisor(territory: str, u: User = Depends(rep_only)):
    try:
        return advisor.territory_advice(u.ctx, territory)
    except AccessDenied as e:
        raise HTTPException(403, str(e))


@app.get("/api/advisor/hcp")
def get_advisor_hcp(jnj_id: str, territory: str, use_ai: bool = True, u: User = Depends(rep_only)):
    try:
        return advisor.hcp_advice(u.ctx, jnj_id, territory, use_llm=use_ai and llm_enabled())
    except AccessDenied as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/trend")
def get_trend(u: User = Depends(current_user)):
    return {"quarters": advisor.quarter_trend(u.ctx)}


# ================================================================ dashboards and usage
@app.get("/api/dashboard")
def get_dashboard(u: User = Depends(current_user)):
    return dashboard.rep(u.ctx) if u.role == "rep" else dashboard.zs(u.ctx)


@app.get("/api/usage")
def get_usage(u: User = Depends(current_user)):
    return usage.snapshot()


# ================================================================ review and learning
@app.get("/api/review")
def review_list(status: str = "pending", u: User = Depends(analyst)):
    rows = memory.all_turns(400)
    rows = [r for r in rows if r.get("review") in ("Pending", "Verified", "Needs correction", "Corrected")]
    if status == "pending":
        rows = [r for r in rows if r.get("review") == "Pending"]
    elif status == "routed":
        rows = [r for r in rows if r.get("status") == "ROUTED_TO_ANALYST"]
    users = list_users()
    return {"items": [{**{k: r.get(k) for k in ("user_id", "sk", "id", "time", "question", "answer", "status", "confidence",
                                                 "written_by", "review", "review_note", "role", "seconds", "groundedness", "rules")},
                       "user_name": users.get(r["user_id"], {}).get("name", r["user_id"])} for r in rows[:200]]}


class ReviewBody(BaseModel):
    user_id: str
    sk: str
    verdict: str                 # Verified | Corrected | Needs correction
    note: str = ""
    corrected_answer: str = ""
    expected_rule: str = ""


@app.post("/api/review")
def review(body: ReviewBody, u: User = Depends(analyst)):
    item = next((t for t in memory.recent_turns(body.user_id, 500) if t["sk"] == body.sk), None)
    if not item:
        raise HTTPException(404, "answer not found")
    memory.update_turn(body.user_id, body.sk, review=body.verdict, review_note=body.note, reviewed_by=u.id,
                       reviewed_at=memory.now_iso(), corrected_answer=body.corrected_answer or None)
    lesson = None
    if body.verdict == "Verified":
        lesson = lessons.add(item["question"], item.get("answer", ""), "Verified", u.id, ",".join(item.get("rules") or []))
    elif body.verdict == "Corrected" and body.corrected_answer.strip():
        lesson = lessons.add(item["question"], body.corrected_answer.strip(), "Corrected", u.id, body.expected_rule,
                             original=item.get("answer", ""))
    if item.get("run_id") and tracing.enabled():
        tracing.send_feedback(item["run_id"], "analyst_review", 1 if body.verdict == "Verified" else 0, body.note)
    BROKER.publish({"type": "review_updated", "user_id": body.user_id, "sk": body.sk, "verdict": body.verdict})
    return {"ok": True, "lesson": lesson}


# ================================================================ bulk
@app.post("/api/bulk")
async def post_bulk(file: UploadFile = File(...), use_ai: bool = True, u: User = Depends(current_user)):
    data = await file.read()
    if len(data) > 5_000_000:
        raise HTTPException(413, "file too large (5 MB max)")
    name = file.filename or "upload.csv"
    ai = use_ai and llm_enabled()
    return {"job_id": _submit(u, "bulk", f"Bulk file: {name}", lambda: bulk.run(u.ctx, u.id, name, data, ai))}


@app.get("/api/bulk/{job_id}/download")
def bulk_download(job_id: str, format: str = "xlsx", u: User = Depends(current_user)):
    j = JOBS.get(job_id)
    if not j or j["user_id"] != u.id or j.get("status") != "done":
        raise HTTPException(404, "not ready")
    r = j["result"]
    d = pd.DataFrame(r["rows"])
    if format == "pdf":
        body = reports.pdf("TraceIQ bulk results", u.name, [("Summary", r["summary"]), ("Results", d)])
        return Response(body, media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=traceiq_bulk.pdf"})
    body = reports.excel({"Results": d, "Summary": pd.DataFrame([{"summary": r["summary"]}])})
    return Response(body, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=traceiq_bulk.xlsx"})


# ================================================================ what-if
class WhatIfBody(BaseModel):
    scenarios: list[dict]


@app.post("/api/whatif")
def post_whatif(body: WhatIfBody, u: User = Depends(current_user)):
    try:
        return whatif.compare(u.ctx, body.scenarios[:4])
    except AccessDenied as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/whatif/report")
def whatif_report(body: WhatIfBody, format: str = "pdf", u: User = Depends(current_user)):
    res = post_whatif(body, u)
    frames = reports.whatif_frames(res)
    if format == "xlsx":
        return Response(reports.excel(frames), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=traceiq_whatif.xlsx"})
    text = f"Scenarios compared: {len(res['scenarios'])}. Best option by the numbers: {res['best']}."
    body_pdf = reports.pdf("What-if comparison for next quarter", u.name,
                           [("Summary", text)] + [(k, v) for k, v in frames.items() if len(v)])
    return Response(body_pdf, media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=traceiq_whatif.pdf"})


# ================================================================ recommendations
@app.get("/api/recommendations")
def recommendations(territory: str, n: int = 10, use_ai: bool = True, u: User = Depends(current_user)):
    try:
        return recommender.recommend(u.ctx, territory, n=min(n, 25), use_llm=use_ai and llm_enabled())
    except AccessDenied as e:
        raise HTTPException(403, str(e))


@app.get("/api/recommendations/report")
def recommendations_report(territory: str, format: str = "pdf", u: User = Depends(current_user)):
    r = recommendations(territory, 15, True, u)
    d = pd.DataFrame([{k: x.get(k) for k in ("jnj_id", "name", "specialty", "score", "currently", "engagement_score",
                                              "engagement_change", "calls_last_q", "calls_change", "reason", "ai_reason", "notes")} for x in r["recommendations"]])
    if format == "xlsx":
        return Response(reports.excel({"Recommendations": d}), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename=next_best_hcps_{territory}.xlsx"})
    m = r["model"]
    body_pdf = reports.pdf(f"Next-best HCPs for {territory}", u.name,
                           [("How these were chosen", f"Model AUC {m['auc']} on held-out history; candidates are aligned HCPs "
                             f"who are not targets yet, filtered by the business rules. Data is synthetic."), ("Recommendations", d)])
    return Response(body_pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=next_best_hcps_{territory}.pdf"})


# ================================================================ plan report (reps)
@app.get("/api/report/plan")
def plan_report(format: str = "pdf", u: User = Depends(current_user)):
    d = summary.division(u.ctx)
    funnel = pd.DataFrame(d["funnel"])
    drops = pd.DataFrame(d["drops_by_rule"])
    terr = pd.DataFrame(d["top_drop_territories"])
    under = pd.DataFrame(d["under_capacity"])
    if format == "xlsx":
        return Response(reports.excel({"Funnel": funnel, "Drops by rule": drops, "Top drop territories": terr, "Under capacity": under}),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=traceiq_plan_summary.xlsx"})
    text = (f"Teams: {', '.join(d['teams'])}. {d['drops']} records dropped, {d['adds']} added and {d['updates']} changed during "
            f"the Q3'26 pipeline. {d['under_capacity_count']} territories are under capacity.")
    body_pdf = reports.pdf("Q3'26 call plan summary", u.name, [("Overview", text), ("Pipeline funnel", funnel),
                                                                ("Drops by rule", drops), ("Territories with most drops", terr),
                                                                ("Under-capacity territories", under)])
    return Response(body_pdf, media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=traceiq_plan_summary.pdf"})


# ================================================================ websites
DIST = os.path.join(ROOT, "frontend", "dist")
if os.path.isdir(os.path.join(DIST, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")


@app.get("/favicon.ico")
@app.get("/favicon.svg")
def favicon():
    p = os.path.join(DIST, "favicon.svg")
    if not os.path.exists(p):
        raise HTTPException(404, "no favicon")
    return FileResponse(p, media_type="image/svg+xml")


@app.get("/")
def root():
    return RedirectResponse("/zs")


@app.get("/zs")
def zs_site():
    p = os.path.join(DIST, "zs.html")
    return FileResponse(p) if os.path.exists(p) else JSONResponse({"error": "build the frontend: cd frontend && npm run build"}, 503)


@app.get("/rep")
def rep_site():
    p = os.path.join(DIST, "rep.html")
    return FileResponse(p) if os.path.exists(p) else JSONResponse({"error": "build the frontend: cd frontend && npm run build"}, 503)


@app.get("/api/health")
def health():
    return {"ok": True, "time": dt.datetime.now().isoformat(timespec="seconds")}
