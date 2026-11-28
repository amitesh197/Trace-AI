"""What-if, recommendations, bulk files, dashboards, reports, loaders and analyst lessons."""
import io

import pandas as pd

from traceiq import bulk, lessons, recommender, reports, summary, whatif
from traceiq.access import load_user
from traceiq.db import query
from traceiq.loaders import load_rule_documents
from traceiq.db import ROOT


def _sc(name, action, j, t):
    return {"name": name, "actions": [{"action": action, "jnj_id": j, "territory": t}]}


def test_whatif_rules_and_side_effects(cases):
    ctx = load_user("cor_analyst")
    low = cases.loc["TC18"]
    other_nr = [r["territory"] for r in query("SELECT DISTINCT territory FROM jib_aws.iconnect_cp_out WHERE selling_div_code='106-NR' AND territory <> ? LIMIT 1", [low.territory])][0]
    r = whatif.compare(ctx, [_sc("add NR", "add", low.jnj_id, other_nr), _sc("drop NA", "drop", low.jnj_id, cases.loc["TC19"].territory),
                             _sc("no veeva", "add", cases.loc["TC17"].jnj_id, cases.loc["TC17"].territory)])
    a, b, c = r["scenarios"]
    assert a["actions"][0]["outcome"] == "removed" and a["actions"][0]["rule"] == "CAPLYTA_HCP_TIER"
    assert any(e["change"] == "added to" and e["territory"] == low.territory for e in b["effects"])   # NR rep gets the HCP back
    assert c["actions"][0]["rule"] == "INVALID_VEEVA"
    assert len(r["comparison"]) == 3 and r["best"]


def test_whatif_mirroring_and_access(cases):
    mir = cases.loc["TC23"]
    base = query("SELECT base_terr FROM jib_aws.imm_derm_mapping WHERE mirror_terr = ?", [mir.territory])[0]["base_terr"]
    r = whatif.simulate(load_user("imm_team_member"), _sc("drop base", "drop", mir.jnj_id, base))
    assert any(e["because"] == "200-SD mirroring" for e in r["effects"])
    try:
        whatif.simulate(load_user("rep_106nr"), _sc("x", "add", mir.jnj_id, base))
        assert False, "rep changed another division"
    except Exception as e:
        assert "cannot" in str(e)


def test_recommender_filters_by_rules():
    meta = recommender.model_info()
    assert meta["auc"] > 0.7
    terr = query("SELECT territory FROM jib_aws.iconnect_final_call_plan_out WHERE selling_div_code='106-NR' LIMIT 1")[0]["territory"]
    r = recommender.recommend(load_user("rep_106nr"), terr, n=8)
    assert r["recommendations"] and all(x["score"] >= y["score"] for x, y in zip(r["recommendations"], r["recommendations"][1:]))
    for x in r["recommendations"]:
        assert query("SELECT 1 FROM jib_aws.mstr_jcpm_employee_veeva WHERE jnj_id = ?", [x["jnj_id"]])


def test_bulk_csv_and_pdf(cases):
    ids = [j for j in cases.jnj_id if j and ";" not in j][:12]
    r = bulk.run(load_user("cor_analyst"), "cor_analyst", "ids.csv", ("jnj_id\n" + "\n".join(ids) + "\n99999999\n").encode(), use_llm=False)
    assert r["count"] >= 12 and any(x["status"] == "NOT FOUND" for x in r["rows"])
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf)
    for i, j in enumerate(ids[:4]):
        c.drawString(50, 800 - 20 * i, f"HCP {j} please check")
    c.save()
    assert [p[0] for p in bulk.extract("x.pdf", buf.getvalue())] == ids[:4]


def test_dashboard_counts_match_answer_key():
    e = summary.change_events()
    key = pd.read_csv(f"{ROOT}/evals/answer_key/pipeline_audit_log.csv", dtype=str)
    mine, theirs = e.groupby(["stage", "rule"]).size(), key.groupby(["stage", "rule"]).size()
    assert mine.sort_index().to_dict() == theirs.sort_index().to_dict()


def test_division_summary_is_scoped():
    d = summary.division(load_user("rep_106nr"))
    assert d["teams"] == ["106-NR"]


def test_reports():
    df = pd.DataFrame([{"a": 1, "b": "x"}])
    assert reports.excel({"S": df})[:2] == b"PK"
    assert reports.pdf("T", "sub", [("Text", "hello"), ("Table", df)])[:4] == b"%PDF"


def test_rule_documents_load_and_split():
    chunks = load_rule_documents(f"{ROOT}/knowledge/docs")
    assert len(chunks) >= 2 and all(c.metadata.get("quarter") == "Q3'26" for c in chunks)


def test_lessons_round_trip():
    lessons.add("Why was 11111111 dropped from 106-NR-1111111?", "Approved wording.", "Corrected", "cor_analyst", "CAPLYTA_HCP_TIER")
    assert lessons.similar("Why was 11111111 dropped from 106-NR-1111111?", min_score=0.5)
    assert lessons.learned_cases()[-1]["expected_rule"] == "CAPLYTA_HCP_TIER"
