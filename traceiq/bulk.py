"""Bulk questions: a CSV or PDF of jnj_ids (optionally with territories) answered in one go.

Each ID is traced and checked by the same tools as single questions, within the user's access.
The Response agent then writes the explanations in batches (one model call per 20 IDs) plus one
summary, so a 100-ID file costs about six model calls, not hundreds.
"""
import re
import time

import pandas as pd

from . import progress, writer
from .agents.graph import _graph
from .agents.llm import QuotaExceeded, complete, parse_json
from .loaders import CSVRowLoader, PDFLoader

RE_JNJ = re.compile(r"\b\d{8}\b")
RE_TERR = re.compile(r"\b\d{3}-[A-Z0-9]{2}-\d{7}\b")
BATCH = 20


def extract(filename: str, data: bytes, limit: int = 300) -> list[tuple[str, str | None]]:
    """(jnj_id, territory or None) pairs found in the file, in order, without duplicates."""
    pairs = []
    if filename.lower().endswith(".pdf"):
        for d in PDFLoader(data, filename).load():
            for line in d.page_content.splitlines():
                t = RE_TERR.findall(line)
                pairs += [(j, t[0] if t else None) for j in RE_JNJ.findall(RE_TERR.sub(" ", line))]
    else:
        for d in CSVRowLoader(data, filename).load():
            t = RE_TERR.findall(d.page_content)
            pairs += [(j, t[0] if t else None) for j in RE_JNJ.findall(RE_TERR.sub(" ", d.page_content))]
    seen, out = set(), []
    for p in pairs:
        if p not in seen:
            seen.add(p); out.append(p)
    return out[:limit]


def run(ctx, user_id: str, filename: str, data: bytes, use_llm: bool) -> dict:
    t0 = time.time()
    pairs = extract(filename, data)
    if not pairs:
        return {"rows": [], "summary": "No 8-digit JNJ IDs were found in the file.", "count": 0}
    from .db import query
    work = []
    for j, t in pairs:
        if t:
            work.append((j, t))
        else:
            terrs = [r["territory"] for r in query("SELECT DISTINCT territory FROM jib_aws.jnj_territory_index WHERE jnj_id = ?", [j])]
            vis = [x for x in terrs if ctx.can_see(x)]
            work += [(j, x) for x in vis] if vis else [(j, None)]
    rows, deferred = [], []
    for i, (j, t) in enumerate(work, 1):
        progress.emit(type="bulk", done=i - 1, total=len(work), jnj_id=j)
        if t is None:
            rows.append({"jnj_id": j, "territory": "", "status": "NOT FOUND", "in_final_output": "",
                         "rules": "", "answer": "Not found in any territory you can access."})
            continue
        if not ctx.can_see(t):
            rows.append({"jnj_id": j, "territory": t, "status": "DENIED", "in_final_output": "", "rules": "",
                         "answer": f"You don't have access to {t[:6]}."})
            continue
        item = {"question": f"Why is {j} where it is in {t}?", "jnj_id": j, "territory": t, "team": t[:6], "intent": "EXPLAIN",
                "since_days": None, "from_memory": [], "suspected_checks": [], "hcp_name": None, "city": None}
        out = _graph().invoke({"question": item["question"], "user_id": user_id, "use_llm": False, "ctx": ctx,
                               "intake_prefilled": item, "defer_response": True, "evidence": [], "timings": {}, "steps": [],
                               "context": {}, "notes": []})
        r = out.get("response", {})
        rules = [m["rule"] for f in out.get("quality", {}).get("findings", []) for m in f["explained_by"]]
        lc = out.get("trace", {}).get("locate_change", {})
        row = {"jnj_id": j, "territory": t, "status": r.get("status"), "in_final_output": "yes" if lc.get("in_final_plan") else "no",
               "rules": ", ".join(rules) or ("none" if lc else ""), "answer": r.get("verified") or r.get("answer", "")}
        rows.append(row)
        if r.get("deferred"):
            deferred.append((len(rows) - 1, r["facts"], r["verified"]))
    progress.emit(type="bulk", done=len(work), total=len(work), stage="writing")
    if use_llm and deferred:
        for k in range(0, len(deferred), BATCH):
            chunk = deferred[k:k + BATCH]
            res = writer.write_batch([{"id": str(idx), "facts": f, "verified": v} for idx, f, v in chunk], True, short=True)
            for (idx, _, _), w in zip(chunk, res):
                rows[idx]["answer"] = w["answer"]
                rows[idx]["written_by"] = w["written_by"]
    df = pd.DataFrame(rows)
    counts = df[df.rules.astype(bool) & (df.rules != "none")].rules.str.split(", ").explode().value_counts()
    summary = (f"{len(df)} customer-territories checked: {(df.in_final_output == 'yes').sum()} on the final iConnect Output, "
               f"{(df.in_final_output == 'no').sum()} not. " +
               ("Most common reasons: " + ", ".join(f"{k} ({v})" for k, v in counts.head(4).items()) + "." if len(counts) else ""))
    if use_llm:
        try:
            r = complete([{"role": "system", "content": "Summarise these call plan results for a ZS analyst in 2-3 plain sentences. "
                                                        "Use only the numbers given. Reply with JSON {\"summary\": \"...\"}."},
                          {"role": "user", "content": summary + " Counts by rule: " + counts.to_json()}], json_mode=True)
            s = parse_json(r.choices[0].message.content).get("summary")
            if s and set(re.findall(r"\d+", s)) <= set(re.findall(r"\d+", summary + counts.to_json())):
                summary = s
        except QuotaExceeded:
            pass
    return {"rows": rows, "summary": summary, "count": len(rows), "by_rule": counts.to_dict(), "seconds": round(time.time() - t0, 1)}
