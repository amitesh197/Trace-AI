"""HCP advisor: what a rep should do with each HCP in a territory next quarter, and what happens either way.

For every HCP on the territory's plan (and every aligned HCP who isn't), the advisor reads three
quarters of history (Q1'26 to Q3'26: on the plan or not, target or not, calls, engagement score),
the model's prediction of productive engagement next quarter, and the business rules, then advises:

  ADD      aligned but not on the plan, likely to engage, and the rules would keep it
  TARGET   on the plan as a non-target, likely to engage: make it a target
  KEEP     a target that is likely to keep engaging
  WATCH    a target with mixed signals
  DROP     a target unlikely to engage, with falling engagement or calls: consider freeing the slot
  BLOCKED  likely to engage, but a business rule would remove it (so adding it would be wasted)
  NONE     non-target with little to gain from targeting

For one HCP it also simulates the change (and, for keep advice, the alternative) with the what-if
engine: whether it survives the rules, which other reps' territories change, and the territory's
target count and capacity before and after; and it states what happens if the rep does nothing.
"""
import json

import numpy as np
import pandas as pd
from pydantic import BaseModel

from . import whatif
from .db import df, quarters, query, schema
from .recommender import _eligibility, _scores

LABEL = {"ADD": "Add to your plan", "TARGET": "Make a target", "KEEP": "Keep as a target", "WATCH": "Keep, but watch",
         "DROP": "Consider dropping", "BLOCKED": "A rule would remove it", "NONE": "Leave as a non-target"}
ACTION = {"ADD": "add", "TARGET": "target", "DROP": "drop", "KEEP": "drop", "WATCH": "drop", "NONE": "target", "BLOCKED": "add"}


def _plan_by_quarter(territory: str) -> dict:
    """quarter -> {jnj_id: target flag} on that quarter's final output, for one territory."""
    out = {}
    for q in quarters():
        rows = query(f"SELECT jnj_id, cp_tgt_flag FROM {schema(q)}.iconnect_final_call_plan_out WHERE territory = ?", [territory])
        out[q] = {r["jnj_id"]: r["cp_tgt_flag"] for r in rows}
    return out


def _engagement(team: str, ids: list[str]) -> pd.DataFrame:
    if not ids:
        return pd.DataFrame()
    return df(f"""SELECT jnj_id, quarter, calls, engagement_score FROM jib_aws.hcp_engagement
                  WHERE selling_div_code = ? AND jnj_id IN ({','.join('?' * len(ids))})""", [team, *ids])


def _trend(vals: list[float]) -> float:
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return 0.0
    return round((vals[-1] - vals[0]) / max(abs(vals[0]), 1), 3)


def _advise(status: str, score: float | None, eng_trend: float, calls_trend: float, eligible: bool) -> str:
    if score is None:
        return "NONE" if status != "target" else "KEEP"
    if status == "not on plan":
        return ("ADD" if eligible else "BLOCKED") if score >= 0.6 else ""
    if status == "non-target":
        return ("TARGET" if eligible else "BLOCKED") if score >= 0.6 else "NONE"
    if score >= 0.6:
        return "KEEP"
    if score < 0.35 and (eng_trend < 0 or calls_trend < 0):
        return "DROP"
    return "WATCH"


def _reason(code, score, eng, eng_trend, calls, calls_trend, quarters_on, notes):
    s = f"{score:.0%} chance of productive engagement next quarter" if score is not None else "no engagement history"
    if eng:
        e = "engagement rising" if eng_trend > 0.05 else ("engagement falling" if eng_trend < -0.05 else "engagement steady")
        s += f"; {e} over three quarters ({eng[0]:.2f} to {eng[-1]:.2f})"
    if calls:
        c = "calls rising" if calls_trend > 0.05 else ("calls falling" if calls_trend < -0.05 else "calls steady")
        s += f", {c} ({calls[0]} to {calls[-1]})"
    if quarters_on:
        s += f"; on this plan {quarters_on} of the last 3 quarters"
    if code == "BLOCKED" and notes:
        s += f". {notes[0][0].upper() + notes[0][1:]}"
    return s


def territory_advice(ctx, territory: str) -> dict:
    ctx.require(territory)
    team = territory[:6]
    plans = _plan_by_quarter(territory)
    cur = plans.get(quarters()[-1], {})
    aligned = [r["jnj_id"] for r in query("SELECT jnj_id FROM jib_aws.mstr_cust_terr_zip WHERE territory = ?", [territory])]
    ids = sorted(set(cur) | set(aligned))
    masters = {r["jnj_id"]: r for r in query(
        f"SELECT * FROM jib_aws.hcp_master WHERE jnj_id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    eng = _engagement(team, ids)
    scores = _scores()
    items = []
    for j in ids:
        m = masters.get(j, {})
        status = ("target" if cur[j] == "TRUE" else "non-target") if j in cur else "not on plan"
        e = eng[eng.jnj_id == j].sort_values("quarter") if len(eng) else pd.DataFrame()
        eng_v = [round(float(x), 3) for x in e.engagement_score] if len(e) else []
        calls = [int(x) for x in e.calls] if len(e) else []
        score = float(scores.loc[(j, team)].score) if (j, team) in scores.index else None
        tt, ct = _trend(eng_v), _trend(calls)
        quarters_on = sum(1 for q in plans if j in plans[q])
        eligible, notes = True, []
        if m.get("acct_typ") == "PROF" and status != "target" and score is not None and score >= 0.6:
            eligible, notes = _eligibility(j, territory, m)
        code = _advise(status, score, tt, ct, eligible) if m.get("acct_typ") == "PROF" else ("KEEP" if status == "target" else "NONE")
        if not code:
            continue
        items.append({"jnj_id": j, "name": m.get("full_name") or j, "type": "HCP" if m.get("acct_typ") == "PROF" else "Account",
                      "specialty": m.get("primary_spec", ""), "city": m.get("city", ""), "status": status, "advice": code,
                      "label": LABEL[code], "score": None if score is None else round(score, 3), "engagement": eng_v, "calls": calls,
                      "engagement_trend": tt, "calls_trend": ct, "quarters_on_plan": quarters_on,
                      "history": [{"quarter": q, "on_plan": j in plans[q], "target": plans[q].get(j) == "TRUE"} for q in plans],
                      "reason": _reason(code, score, eng_v, tt, calls, ct, quarters_on, notes), "notes": notes})
    order = {"ADD": 0, "TARGET": 1, "DROP": 2, "BLOCKED": 3, "WATCH": 4, "KEEP": 5, "NONE": 6}
    items.sort(key=lambda x: (order[x["advice"]], -(x["score"] or 0)))
    counts = {k: sum(i["advice"] == k for i in items) for k in LABEL}
    return {"territory": territory, "quarters": list(plans), "counts": counts, "labels": LABEL, "items": items}


class _Summary(BaseModel):
    summary: str


def hcp_advice(ctx, jnj_id: str, territory: str, use_llm: bool = False) -> dict:
    """One HCP: history, prediction, advice, and what happens if the rep acts or not."""
    ctx.require(territory)
    adv = next((i for i in territory_advice(ctx, territory)["items"] if i["jnj_id"] == jnj_id), None)
    if adv is None:
        raise ValueError(f"{jnj_id} is neither on {territory}'s plan nor aligned to it")
    code, act = adv["advice"], ACTION[adv["advice"]]
    sim = whatif.simulate(ctx, {"name": "advice", "actions": [{"action": act, "jnj_id": jnj_id, "territory": territory}]})
    a = sim["actions"][0]
    t = next((x for x in sim["territories"] if x["territory"] == territory), None)
    eng = _engagement(territory[:6], [jnj_id]).sort_values("quarter")
    timeline = []
    for h in adv["history"]:
        r = eng[eng.quarter == h["quarter"]]
        timeline.append({**h, "calls": int(r.calls.iloc[0]) if len(r) else None,
                         "engagement": float(r.engagement_score.iloc[0]) if len(r) else None})
    score = adv["score"]
    last_eng = adv["engagement"][-1] if adv["engagement"] else None
    cover = [c for c in whatif.coverage(ctx, jnj_id) if c.get("territory") != territory]
    verb = {"add": "add", "target": "make a target", "drop": "drop"}[act]
    done = {"title": f"If you {verb} {adv['name']}", "outcome": a["outcome"], "rule": a.get("rule"), "reason": a["reason"],
            "warnings": a.get("warnings", []), "effects": sim["effects"],
            "targets_before": t["targets_before"] if t else None, "targets_after": t["targets_after"] if t else None,
            "capacity": t["capacity"] if t else None, "under_capacity_after": t["under_capacity_after"] if t else None}
    if act in ("add", "target"):
        done["expected"] = (f"{score:.0%} chance of productive engagement next quarter (engagement score now {last_eng:.2f})"
                            if score is not None and last_eng is not None else None)
        not_done = {"title": "If you do nothing", "points": [
            f"{adv['name']} stays {'off your plan' if adv['status'] == 'not on plan' else 'a non-target'}.",
            (f"A predicted {score:.0%} chance of productive engagement goes unused." if score is not None else ""),
            (f"Covered elsewhere by {len(cover)} other territor{'y' if len(cover) == 1 else 'ies'}." if cover else "No other territory on the final output covers this HCP.")]}
    else:
        done["expected"] = "Frees a target slot for a higher-potential HCP."
        not_done = {"title": f"If you keep {adv['name']}", "points": [
            f"Stays a target with a predicted {score:.0%} chance of productive engagement next quarter." if score is not None else "Stays a target.",
            (f"Engagement was {adv['engagement'][0]:.2f} in {adv['history'][0]['quarter']} and {adv['engagement'][-1]:.2f} in {adv['history'][-1]['quarter']}; "
             f"calls went from {adv['calls'][0]} to {adv['calls'][-1]}." if adv["engagement"] and adv["calls"] else "")]}
    not_done["points"] = [p for p in not_done["points"] if p]
    if code in ("KEEP", "WATCH"):          # the alternative to keeping is dropping
        done["title"] = f"If you drop {adv['name']} instead"
    summary = None
    if use_llm:
        from .agents.llm import QuotaExceeded, structured
        try:
            facts = {k: adv[k] for k in ("name", "status", "label", "score", "engagement", "calls", "quarters_on_plan", "notes")}
            facts.update(if_done=done, if_not=not_done)
            out = structured(_Summary, "You advise a pharma sales rep planning next quarter's call plan. In two plain sentences, say what "
                             "to do with this HCP and why, using only the facts given (numbers exactly as written).", json.dumps(facts, default=str))
            summary = out.summary if out else None
        except QuotaExceeded:
            summary = None
    return {**adv, "timeline": timeline, "if_done": done, "if_not": not_done,
            "coverage": cover, "action": act, "ai_summary": summary}


def quarter_trend(ctx) -> list[dict]:
    """Records and targets on the final output, per quarter, for the teams a user can see."""
    out = []
    for q in quarters():
        where = "" if ctx.all_teams else f"WHERE selling_div_code IN ({','.join('?' * len(ctx.teams))})"
        r = query(f"""SELECT COUNT(*) AS records, SUM(CASE WHEN cp_tgt_flag='TRUE' THEN 1 ELSE 0 END) AS targets,
                      COUNT(DISTINCT territory) AS territories FROM {schema(q)}.iconnect_final_call_plan_out {where}""",
                  [] if ctx.all_teams else sorted(ctx.teams))[0]
        out.append({"quarter": q, **{k: int(v or 0) for k, v in r.items()}})
    return out
