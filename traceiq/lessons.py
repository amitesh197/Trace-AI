"""Learning from analysts.

When an analyst verifies an answer or corrects it in the review queue, the approved text is
stored as a lesson in ChromaDB. The Response agent receives the most similar lessons as
examples, and corrections are also written to learned_cases.jsonl in the server's state folder so they become new
test cases. Nothing is retrained: the agent learns from approved examples.
"""
import datetime as dt
import json
import os

from . import vectors
from .usage import STATE_DIR

LEARNED = os.path.join(STATE_DIR, "learned_cases.jsonl")   # server side; export into evals/ to grow the test set


def add(question: str, answer: str, verdict: str, analyst: str, expected_rule: str = "", original: str = "") -> dict:
    lid = f"lesson-{abs(hash((question, answer))) % 10**10}"
    meta = {"verdict": verdict, "analyst": analyst, "expected_rule": expected_rule,
            "time": dt.datetime.now().isoformat(timespec="seconds")}
    vectors.add_doc("lessons", lid, f"Question: {question}\nApproved answer: {answer}", meta)
    if verdict == "Corrected":
        os.makedirs(os.path.dirname(LEARNED), exist_ok=True)
        with open(LEARNED, "a", encoding="utf-8") as f:
            f.write(json.dumps({"question": question, "expected_rule": expected_rule, "approved_answer": answer,
                                "original_answer": original, **meta}) + "\n")
    return {"id": lid, **meta}


def similar(question: str, k: int = 2, min_score: float = 0.55) -> list[dict]:
    out = []
    for h in vectors.search("lessons", question, k=k):
        if h["score"] >= min_score:
            q, a = (h["text"].split("\nApproved answer: ", 1) + [""])[:2]
            out.append({"question": q.replace("Question: ", ""), "answer": a, "score": h["score"], **h["meta"]})
    return out


def count() -> int:
    return vectors.count("lessons")


def learned_cases() -> list[dict]:
    if not os.path.exists(LEARNED):
        return []
    with open(LEARNED, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
