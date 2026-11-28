"""The agents in offline mode: every seeded case, follow-ups, access and division scoping."""
from evals.run_eval import grade
from traceiq.access import load_user
from traceiq.agents.graph import ask


def test_all_seeded_cases(cases, kb):
    failed = []
    for cid, c in cases.iterrows():
        ok, why = grade({**c.to_dict(), "case_id": cid}, ask(c.question, use_llm=False))
        if not ok:
            failed.append((cid, why))
    assert not failed, failed


def test_follow_up_reuses_customer(cases):
    c = cases.loc["TC18"]
    first = ask(c.question, "ns_team_member", use_llm=False)
    ctx = {"question": c.question, "jnj_id": first["intake"]["jnj_id"], "territory": first["intake"]["territory"]}
    out = ask("Is it still in 106-NA?", "ns_team_member", use_llm=False, context=ctx)
    assert out["intake"]["jnj_id"] == c.jnj_id and "customer" in out["intake"]["from_memory"]
    assert out["response"]["status"] in ("ANSWERED", "CLARIFY")


def test_access_denied_outside_teams(cases):
    c = cases.loc["TC02"]   # an IMM territory
    out = ask(c.question, "ns_team_member", use_llm=False)
    assert out["response"]["status"] == "DENIED"


def test_rep_never_sees_other_divisions_territories(cases):
    c = cases.loc["TC18"]   # NR record dropped because the NSS (106-NA) record is kept
    rep = ask(c.question, "rep_106nr", use_llm=False, ctx=load_user("rep_106nr"))
    analyst = ask(c.question, "cor_analyst", use_llm=False)
    nss = cases.loc["TC19"].territory
    assert nss in analyst["response"]["answer"]
    assert nss not in rep["response"]["answer"] and "outside your access" in rep["response"]["answer"]
    assert nss not in str(rep["evidence"])


def test_rep_cannot_ask_about_other_division(cases):
    out = ask(cases.loc["TC19"].question, "rep_106nr", use_llm=False)
    assert out["response"]["status"] == "DENIED"


def test_progress_steps_recorded(cases):
    out = ask(cases.loc["TC12"].question, "imm_team_member", use_llm=False)   # a scope not cached yet
    names = [s["step"] for s in out["steps"]]
    assert names[:2] == ["intake", "access"] and "rules" in names and "response" in names
    assert all("seconds" in s and "rows_read" in s for s in out["steps"])


def test_answer_cache_on_repeat(cases):
    q = cases.loc["TC04"].question
    ask(q, "imm_team_member", use_llm=False)
    again = ask(q, "imm_team_member", use_llm=False)
    assert again["response"].get("cached") and "trace" not in [s["step"] for s in again["steps"]]
