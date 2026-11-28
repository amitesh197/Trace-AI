"""TraceIQ: six agents in a LangGraph workflow.

  Intake -> Access -> (answer cache) -> Trace -> Rules -> Quality -> Response
  history questions:   Intake -> Access -> Memory -> Response
  several questions in one message: Intake splits them, each runs Trace -> Rules -> Quality,
  and the Response agent writes all answers in one call.

The agents decide WHAT to check; the tools decide WHETHER a rule applied. Repeated work is
never sent to the model twice: an exact cache per LLM step, a semantic cache for Intake,
an answer cache shared across users with the same access, single-turn tool planning, and
batched writing. Every step emits live progress events for the website.
"""
import json
import os
import re
import threading
import time
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from .. import db, llm_cache, names, progress, usage, vectors, writer
from ..access import AccessDenied, load_user
from ..answers import answer_facts, build_answer, build_email
from ..pipeline import SEGMENTS
from ..tools.registry import RULE_TOOLS, TRACE_TOOLS, run_tool, schemas
from ..tracing import current_run_id, enabled as tracing_enabled, feedback_later, traced
from .llm import QuotaExceeded, llm_enabled, start_token_count, structured, tool_loop

with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "skills", "traceiq_rules_skill.md"), encoding="utf-8") as _f:
    SKILL = _f.read()
QUARTER = "Q3'26"
RE_JNJ = re.compile(r"\b\d{8}\b")
RE_TERR = re.compile(r"\b\d{3}-[A-Z0-9]{2}-\d{7}\b")
RE_TEAM = re.compile(r"\b\d{3}-[A-Z0-9]{2}\b")
SUSPECT_WORDS = {
    "inactiv": "check_customer_status", "retired": "check_customer_status", "status": "check_customer_status",
    "kaiser": "check_kaiser_affiliation", "itci": "check_itci_exclusion", "veeva": "check_invalid_veeva",
    "nss": "check_caplyta_tier", "nsr": "check_caplyta_tier", "tier": "check_caplyta_tier",
    "vsap": "check_onc_vsap", "mirror": "check_derm_mirroring", "special": "check_specialty",
    "forced": "check_forced_insert", "never sent": "check_not_in_iconnect",
}
HISTORY_WORDS = ("did i ask", "have i asked", "i asked", "my questions", "my history", "my previous", "asked before",
                 "my past", "what did i", "show my", "search my")
FOLLOW_UP_WORDS = ("it", "this hcp", "this customer", "that hcp", "that customer", "the hcp", "the customer", "same",
                   "this account", "that one", "this one", "there")
STEP_LABELS = {"intake": "Reading the question", "access": "Checking access", "cache": "Looking for an earlier answer",
               "memory": "Searching your history", "trace": "Tracing through the pipeline",
               "rules": "Testing the business rules", "quality": "Checking the evidence", "response": "Writing the answer"}


class State(TypedDict, total=False):
    question: str
    user_id: str
    use_llm: bool
    ctx: Any
    context: dict
    history: dict
    intake: dict
    intake_prefilled: dict
    defer_response: bool
    access: dict
    cached: bool
    trace: dict
    rules: dict
    quality: dict
    response: dict
    evidence: list
    timings: dict
    steps: list
    notes: list


# ================================================================ helpers
def _ckey(name, args):
    return (name, tuple(sorted((a, str(v)) for a, v in args.items())))


def _evidence(state, calls):
    out, seen = [], set()
    for c in list(state.get("evidence", [])) + calls:
        k = _ckey(c["tool"], c["args"])
        if k not in seen:
            seen.add(k); out.append(c)
    return out


def _runner(ctx, state, allowed: dict):
    cache = {_ckey(c["tool"], c["args"]): c["result"] for c in state.get("evidence", [])}

    def run(name, args):
        if name not in allowed:
            return {"error": "TOOL_NOT_ALLOWED", "detail": f"{name} is not one of this agent's tools: {', '.join(allowed)}"}
        k = _ckey(name, args)
        if k not in cache:
            cache[k] = run_tool(ctx, name, args)
        return cache[k]
    return run


def _step(name):
    """Times the agent and emits live progress (start, done, seconds, rows read, tool calls)."""
    def deco(fn):
        def wrap(state):
            t0 = time.time()
            r0 = db.read_count()
            ev0 = len(state.get("evidence", []))
            progress.emit(type="step", step=name, label=STEP_LABELS.get(name, name), status="running")
            out = fn(state)
            secs = round(time.time() - t0, 3)
            r1 = db.read_count()
            tools = max(len(out.get("evidence", state.get("evidence", []))) - ev0, 0)
            info = {"step": name, "label": STEP_LABELS.get(name, name), "status": "done", "seconds": secs,
                    "rows_read": r1["rows"] - r0["rows"], "queries": r1["queries"] - r0["queries"], "tool_calls": tools}
            if out.pop("_note", None):
                info["note"] = True
            out.setdefault("timings", dict(state.get("timings", {})))[name] = secs
            out["steps"] = list(state.get("steps", [])) + [info]
            progress.emit(type="step", **info)
            return out
        return wrap
    return deco


def _note(state, text):
    return list(state.get("notes", [])) + [text]


# ================================================================ 1. Intake
class IntakeItem(BaseModel):
    question: str = Field(description="the single question, as asked")
    jnj_id: str | None = Field(None, description="8-digit customer ID if given")
    territory: str | None = Field(None, description="territory like 106-NR-1234567 if given")
    team: str | None = Field(None, description="team/selling division like 106-NR if given")
    hcp_name: str | None = Field(None, description="HCP or account name if the customer is named instead of an ID")
    city: str | None = Field(None, description="city if mentioned")
    intent: Literal["EXPLAIN", "CAPACITY", "HISTORY"] = "EXPLAIN"
    follow_up: bool = Field(False, description="true if it refers to the customer or territory of the previous question")
    suspected_checks: list[str] = Field(default_factory=list)


class IntakeOut(BaseModel):
    questions: list[IntakeItem]


def _since_days(q: str):
    ql = q.lower()
    for w, d in (("today", 0), ("yesterday", 1), ("this week", 7), ("last week", 7), ("past week", 7),
                 ("last 2 weeks", 14), ("this month", 31), ("last month", 31)):
        if w in ql:
            return d
    m = re.search(r"last (\d+) days", ql)
    return int(m.group(1)) if m else None


def _split(q: str) -> list[str]:
    """Offline split of a message into separate questions (each with its own customer or territory)."""
    parts = [p.strip() for p in re.split(r"(?<=\?)\s+|\s+(?:also|and also|additionally),?\s+", q, flags=re.I) if p and p.strip()]
    keyed = [p for p in parts if RE_JNJ.search(p) or RE_TERR.search(p) or names.NAME_IN_TEXT.search(p)]
    return keyed if len(keyed) > 1 else [q]


def _offline_item(q: str) -> dict:
    ql = q.lower()
    name, city = ("", "") if RE_JNJ.search(q) else names.name_from_text(q)
    return {"question": q, "jnj_id": (RE_JNJ.findall(q) or [None])[0], "territory": (RE_TERR.findall(q) or [None])[0],
            "team": next((t for t in RE_TEAM.findall(q) if not any(x.startswith(t) for x in RE_TERR.findall(q))), None),
            "hcp_name": name or None, "city": city or None,
            "intent": "HISTORY" if any(w in ql for w in HISTORY_WORDS) else ("CAPACITY" if "capacity" in ql else "EXPLAIN"),
            "follow_up": False, "suspected_checks": []}


def _normalise(item: dict, full_q: str, ctx_prev: dict) -> dict:
    q = item.get("question") or full_q
    ql = q.lower()
    ids, terrs = set(RE_JNJ.findall(full_q)), set(RE_TERR.findall(full_q))
    allowed_ids = ids | ({ctx_prev.get("jnj_id")} if ctx_prev.get("jnj_id") else set())
    allowed_terrs = terrs | ({ctx_prev.get("territory")} if ctx_prev.get("territory") else set())
    it = {"question": q, "jnj_id": item.get("jnj_id") if item.get("jnj_id") in allowed_ids else None,
          "territory": item.get("territory") if item.get("territory") in allowed_terrs else None,
          "team": item.get("team") if item.get("team") and RE_TEAM.fullmatch(str(item.get("team"))) else None,
          "hcp_name": item.get("hcp_name") or None, "city": item.get("city") or None,
          "intent": item.get("intent") or "EXPLAIN", "since_days": _since_days(q), "from_memory": [],
          "suspected_checks": sorted({c for w, c in SUSPECT_WORDS.items() if w in ql} |
                                     {c for c in item.get("suspected_checks", []) if c in RULE_TOOLS})}
    if any(w in ql for w in HISTORY_WORDS):
        it["intent"] = "HISTORY"
    if it["intent"] != "HISTORY" and ctx_prev:
        words = set(re.findall(r"[a-z]+", ql))
        refers = item.get("follow_up") or any((w in words) if " " not in w else (w in ql) for w in FOLLOW_UP_WORDS)
        if not it["jnj_id"] and not it["hcp_name"] and ctx_prev.get("jnj_id") and it["intent"] == "EXPLAIN" \
                and (refers or not RE_TERR.search(q)):
            it["jnj_id"] = ctx_prev["jnj_id"]
        if not it["territory"] and not it["team"] and ctx_prev.get("territory") and it["jnj_id"] == ctx_prev.get("jnj_id"):
            it["territory"] = ctx_prev["territory"]
        if it["intent"] == "CAPACITY" and not it["territory"] and ctx_prev.get("territory"):
            it["territory"] = ctx_prev["territory"]
    if it["jnj_id"] and it["jnj_id"] not in ids:
        it["from_memory"].append("customer")
    if it["territory"] and it["territory"] not in terrs:
        it["from_memory"].append("territory")
    if it["territory"] and not it["team"]:
        it["team"] = it["territory"][:6]
    return it


INTAKE_PROMPT = ("You read call plan questions for the ZS COR team. Split the message into separate questions (one per "
                 "customer, territory or topic) and extract each one's details. Use only IDs, territories, teams and names "
                 "that appear in the message (or in the previous question context for follow-ups). intent: EXPLAIN for why "
                 "a customer was dropped/added/changed/kept, CAPACITY for under-capacity questions about a territory, "
                 "HISTORY for questions about the user's own past questions. suspected_checks: names from "
                 + ", ".join(RULE_TOOLS) + " that the user hints at.")


def _literal(q):
    return sorted(set(RE_JNJ.findall(q)) | set(RE_TERR.findall(q)))


@_step("intake")
def intake_agent(state: State) -> dict:
    if state.get("intake_prefilled"):
        return {"intake": state["intake_prefilled"]}
    q, ctx_prev = state["question"], state.get("context") or {}
    items, source = None, "rules"
    if state.get("use_llm"):
        hits = vectors.search("intake_cache", q, k=1)
        if hits and hits[0]["score"] >= 0.97 and json.loads(hits[0]["meta"].get("literal", "[]")) == _literal(q) \
                and not ctx_prev:
            items, source = json.loads(hits[0]["meta"]["items"]), "semantic cache"
        else:
            try:
                ctxt = json.dumps({k: ctx_prev.get(k) for k in ("question", "jnj_id", "territory")})
                out = structured(IntakeOut, INTAKE_PROMPT, f"Message: {q}\nPrevious question context: {ctxt}")
                if out and out.questions:
                    items, source = [i.model_dump() for i in out.questions], "LLM"
                    if not ctx_prev:
                        vectors.add_doc("intake_cache", llm_cache.key("intake", q), q,
                                        {"items": json.dumps(items), "literal": json.dumps(_literal(q))})
            except QuotaExceeded:
                state = {**state, "notes": _note(state, "AI paused near the free limit; question read with rules")}
    if not items:
        items = [_offline_item(p) for p in _split(q)]
    norm = [_normalise(i, q, ctx_prev) for i in items]
    if len(norm) > 1:
        return {"intake": {"intent": "MULTI", "items": norm, "source": source}}
    return {"intake": {**norm[0], "source": source}}


# ================================================================ 2. Access
@_step("access")
def access_agent(state: State) -> dict:
    ctx, source = state.get("ctx"), "remembered for this session"
    if ctx is None or ctx.user_id != state["user_id"]:
        try:
            ctx, source = load_user(state["user_id"]), "loaded from the user directory"
        except AccessDenied as e:
            return {"access": {"allowed": False, "reason": str(e)}}
    if ctx.is_expired():
        return {"ctx": ctx, "access": {"allowed": False, "reason": f"access for {ctx.name} expired on {ctx.expires}"}}
    it = state["intake"]
    scopes = [x.get("territory") or x.get("team") for x in it.get("items", [it])]
    for scope in scopes:
        if scope and not ctx.can_see(scope):
            return {"ctx": ctx, "access": {"allowed": False, "reason": f"{ctx.name} cannot view {scope[:6]}"}}
    return {"ctx": ctx, "access": {"allowed": True, "user": ctx.name, "role": ctx.role, "source": source,
                                   "checked": "every request"}}


# ================================================================ answer cache (shared, access-scoped)
def _scope(ctx):
    return "ALL" if ctx.all_teams else ",".join(sorted(ctx.teams))


def _answer_key(state):
    it = state["intake"]
    return llm_cache.key("answer", it.get("intent"), it.get("jnj_id"), it.get("territory"), it.get("team"),
                         it.get("hcp_name"), it.get("suspected_checks"), _scope(state["ctx"]), bool(state.get("use_llm")))


CACHED_FIELDS = ("trace", "rules", "quality", "response", "evidence")


@_step("cache")
def cache_agent(state: State) -> dict:
    it = state["intake"]
    if it.get("intent") in ("HISTORY", "MULTI") or state.get("defer_response") or it.get("from_memory"):
        return {"cached": False}
    hit = llm_cache.get("answers", _answer_key(state))
    if not hit:
        return {"cached": False}
    hit["response"] = {**hit["response"], "cached": True}
    return {"cached": True, **{k: hit[k] for k in CACHED_FIELDS if k in hit}}


# ================================================================ Memory (history questions)
@_step("memory")
def memory_agent(state: State) -> dict:
    it, q = state["intake"], state["question"]
    text = re.sub(r"\b(what|did|i|ask|asked|about|show|my|questions|history|previous|last|week|month|today|yesterday|search)\b",
                  " ", q.lower()).strip() or q
    hits = vectors.search_history(state["user_id"], text, k=5, since_days=it.get("since_days"))
    if it.get("jnj_id"):
        exact = [h for h in hits if h.get("jnj_id") == it["jnj_id"]]
        hits = exact or hits
    return {"history": {"query": text, "since_days": it.get("since_days"), "hits": hits}}


# ================================================================ 3. Trace
TRACE_PROMPT = (SKILL + "\n\nYou are the TRACE agent. Plan ALL your tool calls in ONE turn. Always call locate_change for "
                "the customer and territory. If the territory is unknown, call find_customer. If the customer is named "
                "rather than given as an ID, call find_hcp_by_name.")


@_step("trace")
def trace_agent(state: State) -> dict:
    ctx, it = state["ctx"], dict(state["intake"])
    run = _runner(ctx, state, TRACE_TOOLS)
    calls, notes = [], list(state.get("notes", []))
    if it["intent"] == "CAPACITY":
        if not it.get("territory"):
            return {"trace": {"needs_clarification": "Which territory should I check?"}}
        a = {"territory": it["territory"]}
        r = run("territory_summary", a)
        calls.append({"tool": "territory_summary", "args": a, "result": r})
        return {"trace": {"summary": r}, "evidence": _evidence(state, calls)}

    if not it.get("jnj_id") and it.get("hcp_name"):        # customer named instead of an ID
        a = {"name": it["hcp_name"], "city": it.get("city") or "", "team": it.get("team") or ""}
        r = run("find_hcp_by_name", a)
        calls.append({"tool": "find_hcp_by_name", "args": a, "result": r})
        cands = r.get("candidates", [])
        if not cands:
            return {"trace": {"needs_clarification": f"I couldn't find {it['hcp_name']} in the teams you can access. "
                                                     "Could you give the 8-digit JNJ ID?"}, "evidence": _evidence(state, calls)}
        if len(cands) > 1:
            opts = "; ".join(f"{c['full_name']} ({c['jnj_id']}, {c['city']}, {', '.join(c['territories'][:2])})" for c in cands)
            return {"trace": {"needs_clarification": f"More than one customer matches {it['hcp_name']}: {opts}. Which one?",
                              "candidates": cands}, "evidence": _evidence(state, calls)}
        it["jnj_id"] = cands[0]["jnj_id"]
        it["resolved_name"] = cands[0]["full_name"]
        if not it.get("territory") and len(cands[0]["territories"]) == 1:
            it["territory"] = cands[0]["territories"][0]; it["team"] = it["territory"][:6]
    if not it.get("jnj_id"):
        return {"trace": {"needs_clarification": "Which customer is this about? Give the 8-digit JNJ ID or the HCP's name."}}

    if state.get("use_llm"):
        try:
            _, calls2 = tool_loop(TRACE_PROMPT, json.dumps({"question": state["question"], "intake": it}),
                                  schemas(TRACE_TOOLS), run, max_steps=1)
            calls += calls2
        except QuotaExceeded:
            notes.append("AI paused near the free limit; trace planned with rules")
    if not it.get("territory"):
        fc = next((c["result"] for c in calls if c["tool"] == "find_customer"), None) or run("find_customer", {"jnj_id": it["jnj_id"]})
        calls.append({"tool": "find_customer", "args": {"jnj_id": it["jnj_id"]}, "result": fc})
        terrs = [t for t in fc.get("territories", {}) if not it.get("team") or t.startswith(it["team"])]
        if not terrs:
            return {"trace": {"needs_clarification": f"I couldn't find {it['jnj_id']} in any territory you can access"
                                                     + (f" in {it['team']}" if it.get("team") else "") + "."},
                    "evidence": _evidence(state, calls)}
        if len(terrs) > 1:
            return {"trace": {"needs_clarification": f"{it['jnj_id']} appears in {len(terrs)} territories you can access: "
                                                     f"{', '.join(terrs)}. Which one?"}, "evidence": _evidence(state, calls)}
        it["territory"] = terrs[0]; it["team"] = terrs[0][:6]
    calls = [c for c in calls if c.get("result", {}).get("error") != "TOOL_NOT_ALLOWED"]
    lc = next((c["result"] for c in calls if c["tool"] == "locate_change" and c["args"].get("territory") == it["territory"]
               and c["args"].get("jnj_id") == it["jnj_id"]), None)
    if lc is None or "error" in lc:          # safety net: the trace must exist even if the model skipped it
        a = {"jnj_id": it["jnj_id"], "territory": it["territory"]}
        lc = run("locate_change", a)
        calls.append({"tool": "locate_change", "args": a, "result": lc})
    if "error" in lc:
        return {"trace": {"error": lc}, "evidence": _evidence(state, calls)}
    return {"intake": it, "trace": {"locate_change": lc}, "evidence": _evidence(state, calls), "notes": notes}


# ================================================================ 4. Rules
def _plan(it: dict, trace: dict) -> list:
    """Every check that could explain the trace (used as the safety net and in offline mode)."""
    if it["intent"] == "CAPACITY":
        return [("check_under_capacity", {"territory": it["territory"]})]
    lc = trace["locate_change"]
    args = {"jnj_id": it["jnj_id"], "territory": it["territory"]}
    plan = []
    if not lc["changes"] and not lc.get("in_iconnect_input"):
        plan.append("check_not_in_iconnect")
    for ch in lc["changes"]:
        plan += ch["candidate_checks"]
    plan += it.get("suspected_checks", [])
    if not lc["changes"] and lc.get("in_iconnect_input"):
        team = it["territory"][:6]
        plan += ["check_jcpm_changes", "check_customer_status", "check_specialty"]
        if team in ("106-NA", "106-NB", "106-NR"):
            plan += ["check_itci_exclusion", "check_caplyta_tier"]
        if team == "200-SI":
            plan.append("check_kaiser_affiliation")
        if team == "200-SD":
            plan.append("check_derm_mirroring")
        if team.startswith("250-"):
            plan.append("check_onc_vsap")
    seen, out = set(), []
    for p in plan:
        if p not in seen and p != "check_under_capacity":
            seen.add(p); out.append((p, args))
    return out


RULES_PROMPT = (SKILL + "\n\nYou are the RULES agent. Given the trace, call ALL the rule checks that could explain each "
                "change, plus checks for any rule the user suspects, in ONE turn. Never conclude a fact yourself.")


@_step("rules")
def rules_agent(state: State) -> dict:
    ctx, it, tr = state["ctx"], state["intake"], state["trace"]
    run = _runner(ctx, state, RULE_TOOLS)
    calls, notes, chosen = [], list(state.get("notes", [])), []
    segs = " ".join(f"{c['change']} in {c['segment']}" for c in tr.get("locate_change", {}).get("changes", []))
    knowledge = vectors.search_rules(f"{it.get('question') or state['question']} {segs}", QUARTER, it.get("team"), k=4)
    if state.get("use_llm"):
        kb = "\n".join(f"- [{k['rule']}] {k['text']}" for k in knowledge)
        system = RULES_PROMPT + ("\n\nBusiness rules retrieved for this team and quarter:\n" + kb if kb else "")
        try:
            _, calls = tool_loop(system, json.dumps({"question": it.get("question") or state["question"], "intake": it,
                                                     "trace": tr}, default=str), schemas(RULE_TOOLS), run, max_steps=1)
            chosen = [c["tool"] for c in calls]
        except QuotaExceeded:
            notes.append("AI paused near the free limit; checks planned with rules")
    done = {_ckey(c["tool"], c["args"]) for c in calls}
    safety = []
    for name, args in _plan(it, tr):           # safety net: run any candidate the model didn't choose
        if _ckey(name, args) not in done:
            calls.append({"tool": name, "args": args, "result": run(name, args)})
            if state.get("use_llm"):
                safety.append(name)
    if it["intent"] == "CAPACITY" and not any(c["tool"] == "check_under_capacity" for c in calls):
        a = {"territory": it["territory"]}
        calls.append({"tool": "check_under_capacity", "args": a, "result": run("check_under_capacity", a)})
    seen, unique = set(), []
    for c in calls:
        k = _ckey(c["tool"], c["args"])
        if k not in seen and c.get("result", {}).get("error") != "TOOL_NOT_ALLOWED":
            seen.add(k); unique.append(c)
    return {"rules": {"checks": unique, "chosen_by_agent": chosen, "safety_net": safety, "knowledge": knowledge},
            "evidence": _evidence(state, unique), "notes": notes}


# ================================================================ 5. Quality
@_step("quality")
def quality_agent(state: State) -> dict:
    it, tr, checks = state["intake"], state.get("trace", {}), state["rules"]["checks"]
    results = [c["result"] for c in checks if isinstance(c.get("result"), dict) and "check" in c["result"]]
    errors = [c for c in checks if "error" in c.get("result", {})]
    matches = [r for r in results if r["result"] == "MATCH"]
    findings, issues = [], []
    if it["intent"] == "CAPACITY":
        findings = [{"change": "CAPACITY", "explained_by": matches}]
    else:
        lc = tr.get("locate_change", {})
        for ch in lc.get("changes", []):
            cands = set(ch["candidate_checks"])
            hit = [m for m in matches if m["check"] in cands and
                   (m["action"] == {"DROPPED": "DROP", "ADDED": "ADD", "UPDATED": "UPDATE"}[ch["change"]])]
            findings.append({"change": f"{ch['change']} between {ch['between'][0]} and {ch['between'][1]}",
                             "segment": ch["segment"], "explained_by": hit})
            if not hit:
                issues.append(f"no rule explains {ch['change']} in {ch['segment']}")
            elif len(hit) > 1:
                issues.append(f"more than one rule matches {ch['change']} in {ch['segment']}")
        if not lc.get("changes"):
            findings.append({"change": "NO_CHANGE" if lc.get("in_iconnect_input") else "NOT_IN_PIPELINE",
                             "explained_by": [m for m in matches if m["check"] == "check_not_in_iconnect"]})
    if errors:
        issues.append(f"{len(errors)} tool call(s) failed")
    confidence = "HIGH" if not issues else ("MEDIUM" if all("more than one" in i for i in issues) else "LOW")
    return {"quality": {"findings": findings, "non_matches": [r for r in results if r["result"] != "MATCH"],
                        "issues": issues, "confidence": confidence, "route_to_analyst": confidence == "LOW"}}


# ================================================================ 6. Response
def _history_answer(state: State) -> dict:
    h = state.get("history", {})
    hits = h.get("hits", [])
    when = {None: "", 0: " today", 1: " since yesterday", 7: " in the last week", 14: " in the last two weeks",
            31: " in the last month"}.get(h.get("since_days"), f" in the last {h.get('since_days')} days")
    if not hits:
        return {"answer": f"I couldn't find any earlier questions of yours matching that{when}.", "status": "HISTORY", "hits": []}
    lines = [f"Here is what you asked{when} that matches:"]
    for x in hits:
        q, a = (x["text"].split("\nAnswer: ", 1) + [""])[:2]
        first = a.split(". ")[0].strip().rstrip(".")
        lines.append(f"- {x['time'][:16].replace('T', ' ')}: {q.replace('Question: ', '')} Answer: {first}.")
    return {"answer": "\n".join(lines), "status": "HISTORY", "hits": hits}


@_step("response")
def response_agent(state: State) -> dict:
    if not state.get("access", {}).get("allowed", False):
        return {"response": {"answer": f"Access denied: {state['access']['reason']}.", "status": "DENIED"}}
    if state.get("intake", {}).get("intent") == "HISTORY":
        return {"response": _history_answer(state)}
    tr = state.get("trace", {})
    if tr.get("needs_clarification"):
        return {"response": {"answer": tr["needs_clarification"], "status": "CLARIFY", "candidates": tr.get("candidates", [])}}
    if tr.get("error"):
        return {"response": {"answer": f"Could not trace this request: {tr['error']}", "status": "ERROR"}}
    verified = build_answer(state)
    status = "ROUTED_TO_ANALYST" if state["quality"]["route_to_analyst"] else "ANSWERED"
    facts = answer_facts(state)
    res = {"answer": verified, "written_by": "verified template", "fact_check": [], "groundedness": 1.0, "hallucinated": False}
    if state.get("defer_response"):
        res["deferred"] = True
    elif state.get("use_llm"):
        res = writer.write_one(facts, verified)
    resp = {**res, **build_email(state, res["answer"]), "status": status, "facts": facts, "verified": verified}
    it = state.get("intake", {})
    mem = it.get("from_memory")
    if mem:
        resp["memory_note"] = ("Using " + " and ".join(
            f"{'customer ' + it['jnj_id'] if m == 'customer' else 'territory ' + it['territory']}" for m in mem)
            + " from your previous question.")
    if it.get("resolved_name"):
        resp["name_note"] = f"Found {it['resolved_name']} ({it['jnj_id']}) in {it['territory']}."
    return {"response": resp}


# ================================================================ graph
def build_graph():
    g = StateGraph(State)
    for name, fn in (("intake", intake_agent), ("access", access_agent), ("cache", cache_agent), ("memory", memory_agent),
                     ("trace", trace_agent), ("rules", rules_agent), ("quality", quality_agent), ("response", response_agent)):
        g.add_node(name, fn)
    g.set_entry_point("intake")
    g.add_edge("intake", "access")
    g.add_conditional_edges("access", lambda s: "response" if not s["access"]["allowed"] else
                            ("memory" if s["intake"].get("intent") == "HISTORY" else
                             (END if s["intake"].get("intent") == "MULTI" else "cache")))
    g.add_edge("memory", "response")
    g.add_conditional_edges("cache", lambda s: END if s.get("cached") else "trace")
    g.add_conditional_edges("trace", lambda s: "response" if (s["trace"].get("needs_clarification") or s["trace"].get("error")) else "rules")
    g.add_edge("rules", "quality")
    g.add_edge("quality", "response")
    g.add_edge("response", END)
    return g.compile()


_GRAPH = None
_GLOCK = threading.Lock()


def _graph():
    global _GRAPH
    with _GLOCK:
        _GRAPH = _GRAPH or build_graph()
    return _GRAPH


RETRIEVAL_MAP = {"FORCED_INSERT": "FORCED_INSERT_DELETE", "FORCED_DELETE": "FORCED_INSERT_DELETE",
                 "REP_DROP": "JCPM_WINDOW", "REP_ADD": "JCPM_WINDOW", "REP_TARGET_CHANGE": "JCPM_WINDOW",
                 "SALES_DIRECTION_CHANGE": "JCPM_WINDOW", "SPEC_INCL": "SPECIALTY", "SPEC_EXCL": "SPECIALTY"}


def _metrics(out: dict, t0: float, tokens: dict) -> dict:
    r = out.get("response", {})
    rules = [m["rule"] for f in out.get("quality", {}).get("findings", []) for m in f["explained_by"]]
    got = {k.get("rule") for k in out.get("rules", {}).get("knowledge", [])}
    got |= {"SPECIALTY" for x in got if x in ("SPEC_INCL", "SPEC_EXCL")}
    deciding = {RETRIEVAL_MAP.get(x, x) for x in rules if x not in ("NOT_IN_ICONNECT",)}
    hit = None if not deciding or not out.get("rules", {}).get("knowledge") else int(bool(deciding & got))
    return {"seconds": round(time.time() - t0, 2), "llm_calls": tokens["calls"], "cache_hits": tokens["cache_hits"],
            "prompt_tokens": tokens["prompt"], "completion_tokens": tokens["completion"],
            "est_cost": usage.cost(tokens["prompt"], tokens["completion"]),
            "groundedness": r.get("groundedness"), "hallucinated": r.get("hallucinated"),
            "retrieval_hit": hit, "rules_retrieved": sorted(got), "deciding_rules": rules,
            "safety_net_checks": out.get("rules", {}).get("safety_net", []),
            "answer_cached": bool(r.get("cached")), "steps": out.get("steps", [])}


def _combine(parts: list, question: str) -> dict:
    status_order = ["DENIED", "ERROR", "ROUTED_TO_ANALYST", "CLARIFY", "ANSWERED"]
    statuses = [p["response"].get("status", "ANSWERED") for p in parts]
    status = next((s for s in status_order if s in statuses), "ANSWERED")
    answer = "\n\n".join(f"{i}. {p['intake'].get('question', '')}\n{p['response'].get('answer', '')}" for i, p in enumerate(parts, 1))
    subject = "Call plan query: " + ", ".join(p["intake"].get("jnj_id") or "" for p in parts if p["intake"].get("jnj_id"))
    body = f"Hi,\n\nThank you for your questions.\n\n{answer}\n\nPlease let us know if you have any further questions.\n\nBest regards,\nZS COR team"
    conf = [p.get("quality", {}).get("confidence") for p in parts if p.get("quality")]
    return {"answer": answer, "status": status, "email_subject": subject, "email_body": body,
            "written_by": ", ".join(sorted({p["response"].get("written_by", "") for p in parts if p["response"].get("written_by")})),
            "parts": len(parts), "confidence": "HIGH" if conf and all(c == "HIGH" for c in conf) else (conf[0] if conf else None)}


@traced("TraceIQ", run_type="chain", process_outputs=lambda o: {k: o.get(k) for k in ("response", "metrics")},
        process_inputs=lambda i: {"question": i.get("question"), "user_id": i.get("user_id"), "use_llm": i.get("use_llm"),
                                  "context": i.get("context")})
def _ask_traced(question, user_id, use_llm, ctx, context):
    return _ask(question, user_id, use_llm, ctx, context)


def _ask(question, user_id, use_llm, ctx, context):
    t0 = time.time()
    tokens = start_token_count()
    db.start_read_count()
    init = {"question": question, "user_id": user_id, "use_llm": use_llm, "evidence": [], "timings": {},
            "context": context or {}, "steps": [], "notes": []}
    if ctx is not None:
        init["ctx"] = ctx
    out = _graph().invoke(init)
    if out.get("intake", {}).get("intent") == "MULTI" and out.get("access", {}).get("allowed"):
        parts = []
        for item in out["intake"]["items"]:
            progress.emit(type="part", question=item.get("question"))
            p = _graph().invoke({**init, "question": item.get("question") or question, "ctx": out["ctx"],
                                 "intake_prefilled": item, "defer_response": True, "evidence": [], "steps": []})
            parts.append(p)
        progress.emit(type="step", step="response", label=STEP_LABELS["response"], status="running")
        t1 = time.time()
        writable = [(i, p) for i, p in enumerate(parts) if p["response"].get("deferred")]
        written = writer.write_batch([{"id": str(i), "facts": p["response"]["facts"], "verified": p["response"]["verified"]}
                                      for i, p in writable], use_llm)
        for (i, p), w in zip(writable, written):
            p["response"].update(answer=w["answer"], written_by=w["written_by"], groundedness=w["groundedness"],
                                 hallucinated=w["hallucinated"])
        progress.emit(type="step", step="response", label=STEP_LABELS["response"], status="done",
                      seconds=round(time.time() - t1, 3), rows_read=0, queries=0, tool_calls=0)
        out["parts"] = parts
        out["response"] = _combine(parts, question)
        out["quality"] = {"confidence": out["response"]["confidence"], "findings": [f for p in parts for f in p.get("quality", {}).get("findings", [])]}
        out["evidence"] = [c for p in parts for c in p.get("evidence", [])]
        out["steps"] = out.get("steps", []) + [s for p in parts for s in p.get("steps", [])]
        gs = [p["response"].get("groundedness") for p in parts if p["response"].get("groundedness") is not None]
        out["response"]["groundedness"] = round(sum(gs) / len(gs), 3) if gs else None
        out["response"]["hallucinated"] = any(p["response"].get("hallucinated") for p in parts)
        out["rules"] = {"knowledge": [k for p in parts for k in p.get("rules", {}).get("knowledge", [])],
                        "checks": [c for p in parts for c in p.get("rules", {}).get("checks", [])]}
    out["metrics"] = _metrics(out, t0, tokens)
    r = out.get("response", {})
    if r.get("status") in ("ANSWERED", "ROUTED_TO_ANALYST") and not r.get("cached") and out.get("intake", {}).get("intent") not in ("MULTI", "HISTORY") \
            and not out.get("intake", {}).get("from_memory"):
        llm_cache.put("answers", _answer_key(out), {k: out.get(k) for k in CACHED_FIELDS})
    out["notes"] = out.get("notes", [])
    return out


def ask(question: str, user_id: str = "cor_analyst", use_llm: bool | None = None, ctx=None,
        context: dict | None = None) -> dict:
    """Answer one message (which may contain several questions).

    ctx      the user's AccessContext remembered at sign-in (re-checked on every request)
    context  the previous turn in this conversation ({question, jnj_id, territory}) for follow-ups
    """
    use_llm = llm_enabled() if use_llm is None else use_llm
    if tracing_enabled() and usage.tracing_allowed():
        usage.record_trace()
        out = _ask_traced(question, user_id, use_llm, ctx, context)
        m = out.get("metrics", {})
        feedback_later(out.get("run_id"), {"groundedness": m.get("groundedness"), "retrieval_hit": m.get("retrieval_hit"),
                                           "hallucination": None if m.get("hallucinated") is None else float(bool(m["hallucinated"]))})
        return out
    out = _ask(question, user_id, use_llm, ctx, context)
    out["run_id"] = None
    return out


def _capture_run_id(fn):
    def wrap(*a, **k):
        out = fn(*a, **k)
        out["run_id"] = current_run_id()
        return out
    return wrap


_ask = _capture_run_id(_ask)
