"""Dashboard payloads: detailed for ZS analysts, simple and division-scoped for reps."""
import datetime as dt
import os
from collections import Counter

from . import lessons, memory, recommender, summary, usage

MINUTES_PER_REQUEST = float(os.environ.get("TRACEIQ_MINUTES_PER_REQUEST", "45"))   # manual effort per request today


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def _turn_stats(turns):
    ans = [t for t in turns if t.get("status") in ("ANSWERED", "ROUTED_TO_ANALYST")]
    llm = [t for t in ans if str(t.get("written_by", "")).startswith("LLM")]
    reviewed = [t for t in ans if t.get("review") in ("Verified", "Needs correction", "Corrected")]
    secs = _avg([t.get("seconds") for t in ans])
    hours = round(len(ans) * max(MINUTES_PER_REQUEST - (secs or 0) / 60, 0) / 60, 1)
    by_day = Counter(t["time"][:10] for t in turns)
    days = [(dt.date.today() - dt.timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    rules = Counter(r for t in ans for r in (t.get("rules") or []))
    return {"questions": len(turns), "answered": len(ans), "avg_seconds": secs, "hours_saved": hours,
            "minutes_per_request_assumed": MINUTES_PER_REQUEST,
            "routed_to_analyst": sum(t.get("status") == "ROUTED_TO_ANALYST" for t in ans),
            "verified_accuracy": round(sum(t["review"] == "Verified" for t in reviewed) / len(reviewed), 3) if reviewed else None,
            "reviewed": len(reviewed),
            "hallucination_rate": round(sum(bool(t.get("hallucinated")) for t in llm) / len(llm), 3) if llm else None,
            "groundedness": _avg([t.get("groundedness") for t in ans]),
            "retrieval_hit_rate": _avg([t.get("retrieval_hit") for t in ans]),
            "llm_calls_per_question": _avg([t.get("llm_calls") for t in ans]),
            "cache_hit_rate": round(sum(bool(t.get("answer_cached")) for t in ans) / len(ans), 3) if ans else None,
            "tokens": sum((t.get("prompt_tokens") or 0) + (t.get("completion_tokens") or 0) for t in turns),
            "est_cost": round(sum(t.get("est_cost") or 0 for t in turns), 4),
            "per_day": [{"day": d, "questions": by_day.get(d, 0)} for d in days],
            "top_rules": [{"rule": k, "count": v} for k, v in rules.most_common(8)]}


def zs(ctx) -> dict:
    turns = memory.all_turns(1000)
    stats = _turn_stats(turns)
    stats["from_reps"] = sum(t.get("role") == "rep" for t in turns)
    try:
        model = recommender.model_info()
    except Exception:
        model = None
    turns_routed = sum(t.get("status") == "ROUTED_TO_ANALYST" for t in turns)
    denied = sum(t.get("status") == "DENIED" for t in turns)
    pending = sum(t.get("review") == "Pending" for t in turns)
    uni = summary.universe(ctx)
    ov = summary.overlaps(ctx, limit=0)
    exceptions = [
        {"key": "under_capacity", "label": "Territories under capacity", "count": summary.division(ctx)["under_capacity_count"], "tone": "warn", "go": "intel"},
        {"key": "overlaps", "label": "HCPs covered by more than one territory", "count": ov["total"], "tone": "info", "go": "intel"},
        {"key": "routed", "label": "Answers sent to an analyst", "count": turns_routed, "tone": "warn", "go": "review"},
        {"key": "pending", "label": "Answers waiting for review", "count": pending, "tone": "info", "go": "review"},
        {"key": "denied", "label": "Access-denied questions", "count": denied, "tone": "danger", "go": "live"},
        {"key": "unexplained", "label": "Changes no rule explains", "count": uni["unexplained"], "tone": "danger" if uni["unexplained"] else "ok", "go": "intel"},
    ]
    return {"kind": "zs", "questions": stats, "pipeline": summary.division(ctx), "usage": usage.snapshot(),
            "universe": uni, "exceptions": exceptions, "overlap_counts": ov["counts"],
            "lessons": lessons.count(), "learned_cases": len(lessons.learned_cases()), "recommender": model,
            "recent": [{k: t.get(k) for k in ("time", "user_id", "role", "question", "status", "confidence", "seconds", "written_by")}
                       for t in turns[:12]]}


def rep(ctx) -> dict:
    turns = memory.recent_turns(ctx.user_id, 200)
    stats = _turn_stats(turns)
    d = summary.division(ctx)
    top = d["drops_by_rule"][:4]
    plain = {"ALIGNMENT_REFRESH": "not aligned this quarter", "CUSTOMER_STATUS": "inactive, retired or deceased HCPs",
             "SPEC_INCL": "specialty not on the team list", "SPEC_EXCL": "specialty excluded for the team",
             "KAISER_AFFILIATION": "Kaiser affiliation", "REP_DROP": "dropped by reps in the JCPM window",
             "ITCI_EXCLUSION": "ITCI exclusion list", "INVALID_VEEVA": "no valid Veeva ID",
             "CAPLYTA_HCP_TIER": "kept by the other Caplyta team (tier rule)", "ONC_VSAP_REMOVAL": "VSAP territory",
             "FORCED_DELETE": "removed on request (forced delete)", "UNEXPLAINED": "other"}
    return {"kind": "rep", "teams": d["teams"], "funnel": d["funnel"],
            "drops_by_reason": [{"reason": plain.get(x["rule"], x["rule"].replace("_", " ").lower()), "rule": x["rule"],
                                 "count": x["count"]} for x in d["drops_by_rule"]],
            "headline": {"in_plan": d["funnel"][-1]["records"], "targets": d["funnel"][-1]["targets"],
                         "dropped": d["drops"], "added": d["adds"], "changed": d["updates"],
                         "territories": d["funnel"][-1]["territories"], "under_capacity": d["under_capacity_count"]},
            "top_reasons": top, "my_questions": {"asked": stats["questions"], "avg_seconds": stats["avg_seconds"]},
            "recent": [{k: t.get(k) for k in ("time", "question", "status")} for t in turns[:8]]}
