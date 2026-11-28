"""The AI paths, with a scripted model standing in for Gemini (no key or network needed)."""
import json

import litellm
import pytest

from fake_llm import Script, msg
from traceiq import usage, writer
from traceiq.agents.graph import ask


def good_answer(j, t, rule):
    return (f"Customer HCP {j} was dropped from territory {t} due to the {rule} rule. As per the business rule, the record "
            f"is removed. Therefore, the record was excluded from the Q3'26 iConnect Output.")


@pytest.fixture
def model(monkeypatch):
    holder = {}

    def install(replies):
        s = Script(replies)
        monkeypatch.setattr(litellm, "completion", s)
        holder["s"] = s
        return s
    return install


def test_new_question_uses_four_calls_and_repeat_uses_none(cases, model, kb):
    c = cases.loc["TC17"]; j, t = c.jnj_id, c.territory
    s = model([
        msg(json.dumps({"questions": [{"question": c.question, "jnj_id": j, "territory": t, "intent": "EXPLAIN"}]})),
        msg(calls=[("locate_change", {"jnj_id": j, "territory": t})]),
        msg(calls=[("check_invalid_veeva", {"jnj_id": j, "territory": t})]),
        msg(json.dumps({"answer": good_answer(j, t, "INVALID_VEEVA")})),
    ])
    out = ask(c.question, "cor_analyst", use_llm=True)
    assert out["response"]["written_by"] == "LLM (attempt 1)" and out["quality"]["confidence"] == "HIGH"
    assert out["metrics"]["llm_calls"] == 4 and out["metrics"]["prompt_tokens"] > 0
    assert out["metrics"]["groundedness"] == 1.0 and not out["metrics"]["hallucinated"]
    again = ask(c.question, "cor_analyst", use_llm=True)        # nothing scripted left: must not call the model
    assert again["response"].get("cached") and again["metrics"]["llm_calls"] == 0


def test_invented_fact_is_caught_then_revised(cases, model):
    c = cases.loc["TC15"]; j, t = c.jnj_id, c.territory
    s = model([
        msg(json.dumps({"questions": [{"question": c.question, "jnj_id": j, "territory": t, "intent": "EXPLAIN"}]})),
        msg(calls=[("locate_change", {"jnj_id": j, "territory": t})]),
        msg(calls=[("check_itci_exclusion", {"jnj_id": j, "territory": t})]),
        msg(json.dumps({"answer": good_answer(j, "106-NA-9999999", "ITCI_EXCLUSION")})),    # invented territory
        msg(json.dumps({"answer": good_answer(j, t, "ITCI_EXCLUSION")})),
    ])
    out = ask(c.question, "ns_team_member", use_llm=True)
    assert out["response"]["written_by"] == "LLM (attempt 2)" and out["metrics"]["hallucinated"]
    assert "106-NA-9999999" not in out["response"]["answer"]


def test_safety_net_runs_checks_the_model_skipped(cases, model):
    c = cases.loc["TC16"]; j, t = c.jnj_id, c.territory   # ITCI list but kept (106-PI)
    model([
        msg(json.dumps({"questions": [{"question": c.question, "jnj_id": j, "territory": t, "intent": "EXPLAIN"}]})),
        msg(calls=[("locate_change", {"jnj_id": j, "territory": t})]),
        msg(calls=[]),                                       # the model forgets to call any check
        msg(json.dumps({"answer": "x"})), msg(json.dumps({"answer": "x"})),
    ])
    out = ask(c.question, "ns_team_member", use_llm=True)
    assert "check_itci_exclusion" in out["metrics"]["safety_net_checks"]
    assert out["response"]["written_by"] == "verified template"


def test_multi_question_written_in_one_batch_call(cases, model):
    c = cases.loc["TC31"]
    (ja, jb), (ta, tb) = c.jnj_id.split(";"), c.territory.split(";")
    model([
        msg(json.dumps({"questions": [{"question": f"Why was {ja} dropped from {ta}?", "jnj_id": ja, "territory": ta},
                                      {"question": f"Why was {jb} dropped from {tb}?", "jnj_id": jb, "territory": tb}]})),
        msg(calls=[("locate_change", {"jnj_id": ja, "territory": ta})]), msg(calls=[]),
        msg(calls=[("locate_change", {"jnj_id": jb, "territory": tb})]), msg(calls=[]),
        msg(json.dumps({"answers": [{"id": "0", "answer": good_answer(ja, ta, "INVALID_VEEVA")},
                                    {"id": "1", "answer": good_answer(jb, tb, "CAPLYTA_HCP_TIER")}]})),
    ])
    out = ask(c.question, "cor_analyst", use_llm=True)
    assert len(out["parts"]) == 2 and out["metrics"]["llm_calls"] == 6
    assert all(p["response"]["written_by"] == "LLM (batch)" for p in out["parts"])


def test_quota_guard_falls_back_without_calling_the_model(cases, model, monkeypatch):
    monkeypatch.setitem(usage.LIMITS, "llm_rpd", 0)
    s = model([])
    c = cases.loc["TC07"]
    out = ask(c.question, "cor_analyst", use_llm=True)
    assert s.requests == [] and out["response"]["status"] == "ANSWERED"
    assert out["response"]["written_by"] == "verified template"


def test_fact_check_rules():
    facts = {"customer_id": "12345678", "territory": "106-NR-1234567", "events": [{"rule": "CAPLYTA_HCP_TIER"}]}
    ok = "Customer 12345678 in 106-NR-1234567 was dropped by CAPLYTA_HCP_TIER."
    assert writer.check(ok, facts, ok) == []
    assert writer.check(ok + " Tier 9 applies.", facts, ok)
