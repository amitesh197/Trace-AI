"""The Response agent's writing step: turns verified facts into the answer, with a fact check.

Single answers and batches (several questions in one message, bulk files) both go through here.
A batch is written in ONE model call. Every answer is checked: it may not contain any ID,
territory, rule name or number that isn't in the verified facts, and it must name the customer,
territory and deciding rule. A failed answer gets one revision with the feedback; if that also
fails, the verified wording is used.
"""
import json
import re

from pydantic import BaseModel

from . import lessons
from .agents.llm import QuotaExceeded, complete, parse_json, structured

RE_JNJ = re.compile(r"\b\d{8}\b")
RE_TERR = re.compile(r"\b\d{3}-[A-Z0-9]{2}-\d{7}\b")
RE_RULE = re.compile(r"\b[A-Z]+(?:_[A-Z0-9]+)+\b")
RE_NUM = re.compile(r"\b\d+(?:-\d+)?\b")

ONE_SHOT_FACTS = {
    "quarter": "Q3'26", "question": "Why was 12345678 dropped from 106-NR-1234567?", "territory": "106-NR-1234567",
    "team": "106-NR", "customer_id": "12345678", "customer_type": "HCP", "in_final_output": False,
    "events": [{"order": 1, "rule": "CAPLYTA_HCP_TIER", "action": "DROP", "pipeline_step": "OUTPUT_RULES",
                "evidence": {"nss_target_territories": ["106-NA-7654321"], "nsr_target_territories": ["106-NR-1234567"],
                             "tier": "2", "present_on_final_output": {"106-NA-7654321": True}},
                "business_rule": "For HCPs that are targets in both NSS (106-NA/NB) and NSR (106-NR): tiers 1-3 keep the "
                                 "NSS record and the NSR record is removed; tiers 4-6 keep the NSR record and the NSS record is removed."}]}
ONE_SHOT_ANSWER = ("Customer HCP 12345678 was dropped from territory 106-NR-1234567 due to the CAPLYTA_HCP_TIER rule. "
                   "The HCP was present as a target in both the NSS territory 106-NA-7654321 and the NSR territory "
                   "106-NR-1234567, and has Caplyta tier 2. As per the business rule, NSR records for customers in tiers "
                   "1-3 are removed when the customer is also a target in NSS. Therefore, the NSR record was excluded from "
                   "the Q3'26 iConnect Output. The NSS record in 106-NA-7654321 is present on the Q3'26 iConnect Output.")
STYLE = (
    "Structure for each event, in order: (1) what happened to the customer in which territory and the rule name, "
    "(2) the evidence, (3) 'As per the business rule, ...' in plain words, (4) 'Therefore, ...' the outcome on the "
    "quarter's JCPM universe or iConnect Output, (5) where the customer still remains, if the facts show it. Use one "
    "paragraph per event. If no_change is true, say the customer is on the output as sent by iConnect, then explain why "
    "each rule in rules_checked_that_did_not_apply did not remove it. For capacity_check, state the target count, the "
    "minimum and whether it is flagged. If routed_to_analyst is true, end by saying an analyst will confirm.\n"
    "Rules: use ONLY the facts given. Use IDs, territories, rule names, tiers and counts exactly as written; add none. "
    "No internal words like MATCH, segment or tool. Professional, clear, concise.")


def key_facts(text: str) -> set:
    t = RE_TERR.sub(" ", text)
    return set(RE_JNJ.findall(text)) | set(RE_TERR.findall(text)) | set(RE_RULE.findall(text)) | set(RE_NUM.findall(RE_JNJ.sub(" ", t)))


def check(answer: str, facts: dict, verified: str) -> list:
    allowed = key_facts(json.dumps(facts, default=str)) | key_facts(verified) | {"26"}
    found = key_facts(answer)
    problems = [f"'{x}' is not in the facts" for x in sorted(found - allowed)]
    must = {facts.get("customer_id"), facts.get("territory")} | {e["rule"] for e in facts.get("events", [])}
    problems += [f"missing '{x}'" for x in sorted(m for m in must if m) if x not in answer]
    problems += outcome_problems(answer, facts)
    return problems


NEG = re.compile(r"\b(?:was|has been|were|is|got) (?:dropped|removed|excluded|deleted)\b|\bis not (?:present|on|in|part of|included)\b"
                 r"|\bno longer (?:present|on|in)\b|\bis missing\b", re.I)
POS = re.compile(r"\b(?:is present|remains|stays on|is on the|is included|is part of)\b", re.I)


def outcome_problems(answer: str, facts: dict) -> list:
    """The answer must not reverse the outcome for the territory asked about: a customer on the final output
    can't be described there as dropped, and a dropped customer can't be described there as present."""
    final, terr = facts.get("in_final_output"), facts.get("territory")
    if final is None or not terr or facts.get("capacity_check"):
        return []
    hedges = re.compile(r"\b(?:not|no|only|would|if|unless|neither|nothing|never|did not|isn't|wasn't)\b", re.I)
    about = [x for x in sentences(answer) if terr in x]
    drops = [e for e in facts.get("events", []) if e.get("action") == "DROP"]
    if final and not drops and any(NEG.search(x) and not hedges.search(NEG.sub("", x)) for x in about):
        return ["the customer is on the final output, but the answer says it was removed or is missing"]
    last = about[-1] if about else ""
    if final and drops and NEG.search(last) and not POS.search(last):
        return ["the customer is on the final output, but the answer ends saying it is not"]
    if final is False and POS.search(last) and not NEG.search(last):
        return ["the customer is not on the final output, but the answer ends saying it is"]
    return []


def sentences(text: str) -> list:
    return [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x]


def groundedness(answer: str, facts: dict, verified: str) -> float:
    """Share of the answer's factual tokens (IDs, territories, rules, numbers) that are supported by the facts."""
    found = key_facts(answer)
    if not found:
        return 1.0
    allowed = key_facts(json.dumps(facts, default=str)) | key_facts(verified) | {"26"}
    return round(len(found & allowed) / len(found), 3)


def _examples(question: str) -> str:
    ex = f"Example facts:\n{json.dumps(ONE_SHOT_FACTS)}\n\nExample answer:\n{ONE_SHOT_ANSWER}"
    for les in lessons.similar(question):
        ex += f"\n\nAnalyst-approved answer to a similar question ({les['question']}):\n{les['answer']}"
    return ex


def write_one(facts: dict, verified: str) -> dict:
    """One answer. Returns {answer, written_by, fact_check, groundedness, hallucinated}."""
    system = ("You are the RESPONSE agent for the ZS COR call plan team. You receive verified facts as JSON. Write the "
              "answer a ZS analyst would send to a sales rep or client.\n" + STYLE +
              "\nReply with JSON only: {\"answer\": \"...\"}\n\n" + _examples(facts.get("question", "")))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(facts, default=str)}]
    review, hallucinated = [], False
    for attempt in (1, 2):
        try:
            reply = complete(messages, json_mode=True).choices[0].message.content
        except QuotaExceeded as e:
            review.append(f"AI paused near the free limit ({e}); verified answer used")
            break
        except Exception as e:
            review.append(f"attempt {attempt}: LLM call failed ({type(e).__name__})")
            break
        cand = (parse_json(reply).get("answer") or "").strip()
        problems = check(cand, facts, verified) if cand else ["empty answer"]
        if any("not in the facts" in p for p in problems):
            hallucinated = True
        if not problems:
            return {"answer": cand, "written_by": f"LLM (attempt {attempt})", "fact_check": review,
                    "groundedness": groundedness(cand, facts, verified), "hallucinated": hallucinated}
        review.append(f"attempt {attempt}: " + "; ".join(problems))
        messages += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": "Your answer failed the fact check: " + "; ".join(problems) +
                      ". Rewrite it using only the facts given, keeping the same structure. Reply with JSON only."}]
    return {"answer": verified, "written_by": "verified template", "fact_check": review, "groundedness": 1.0,
            "hallucinated": hallucinated}


class _Item(BaseModel):
    id: str
    answer: str


class _Batch(BaseModel):
    answers: list[_Item]


def write_batch(items: list[dict], use_llm: bool, short: bool = False) -> list[dict]:
    """items: [{id, facts, verified}] -> [{id, answer, written_by, groundedness, hallucinated}] in ONE model call."""
    if not use_llm or not items:
        return [{"id": i["id"], "answer": i["verified"], "written_by": "verified template", "groundedness": 1.0,
                 "hallucinated": False} for i in items]
    style = ("Write ONE or TWO plain sentences per item: what happened and the rule, with the key evidence."
             if short else STYLE)
    system = ("You are the RESPONSE agent for the ZS COR call plan team. You receive a list of items, each with verified "
              "facts. Write an answer for every item, keeping each item's id.\n" + style +
              "\n\n" + _examples(items[0]["facts"].get("question", "")))
    user = json.dumps([{"id": i["id"], "facts": i["facts"]} for i in items], default=str)
    out = {}
    try:
        res = structured(_Batch, system, user)
        out = {a.id: a.answer for a in (res.answers if res else [])}
    except QuotaExceeded:
        out = {}
    except Exception:
        out = {}
    results = []
    for i in items:
        cand = (out.get(i["id"]) or "").strip()
        problems = check(cand, i["facts"], i["verified"]) if cand else ["no answer"]
        if cand and not problems:
            results.append({"id": i["id"], "answer": cand, "written_by": "LLM (batch)",
                            "groundedness": groundedness(cand, i["facts"], i["verified"]), "hallucinated": False})
        else:
            results.append({"id": i["id"], "answer": i["verified"], "written_by": "verified template",
                            "groundedness": 1.0, "hallucinated": any("not in the facts" in p for p in problems)})
    return results
