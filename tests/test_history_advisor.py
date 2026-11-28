"""Earlier quarters (Q1'26, Q2'26) and the HCP advisor."""
from fastapi.testclient import TestClient

from traceiq import advisor
from traceiq.access import load_user
from traceiq.db import quarters, query, schema


def test_three_quarters_with_continuity():
    assert quarters() == ["Q1'26", "Q2'26", "Q3'26"]
    keys = {}
    for q in quarters():
        r = query(f"SELECT COUNT(*) AS n FROM {schema(q)}.iconnect_final_call_plan_out")[0]["n"]
        assert 200_000 < r < 260_000
        keys[q] = {x["k"] for x in query(f"SELECT jnj_id || '|' || territory AS k FROM {schema(q)}.inp_cppa_srchb_univ WHERE selling_div_code = '106-NR'")}
    overlap = len(keys["Q1'26"] & keys["Q3'26"]) / len(keys["Q3'26"])
    assert 0.8 < overlap < 0.99, overlap                       # mostly the same customers, with real churn


def test_history_quarters_are_internally_consistent():
    for q in ("Q1'26", "Q2'26"):
        s = schema(q)
        # nothing reaches the final output without being in the JCPM universe or mirrored in 200-SD
        stray = query(f"""SELECT COUNT(*) AS n FROM {s}.iconnect_final_call_plan_out f WHERE selling_div_code <> '200-SD' AND NOT EXISTS
                          (SELECT 1 FROM {s}.iconnect_cp_out c WHERE c.jnj_id = f.jnj_id AND c.territory = f.territory)""")[0]["n"]
        assert stray == 0
        bad = query(f"""SELECT COUNT(*) AS n FROM {s}.post_proc_cppa_srchb_univ WHERE acct_typ = 'PROF'
                        AND customer_status IN ('INACTV', 'RETRD', 'DEAD')""")[0]["n"]
        assert bad == 0


def test_engagement_covers_three_quarters():
    r = query("SELECT quarter, COUNT(*) AS n, SUM(CASE WHEN productive_next_quarter IS NULL THEN 1 ELSE 0 END) AS open FROM jib_aws.hcp_engagement GROUP BY 1 ORDER BY 1")
    q = {x["quarter"]: x for x in r}
    assert set(q) == {"Q1'26", "Q2'26", "Q3'26"} and q["Q3'26"]["open"] == q["Q3'26"]["n"] and q["Q1'26"]["open"] == 0


def test_advisor_gives_every_kind_of_advice():
    terr = query("SELECT territory FROM jib_aws.iconnect_final_call_plan_out WHERE selling_div_code = '106-NR' LIMIT 1")[0]["territory"]
    a = advisor.territory_advice(load_user("rep_106nr"), terr)
    assert a["quarters"] == ["Q1'26", "Q2'26", "Q3'26"] and a["items"]
    assert all(len(i["history"]) == 3 for i in a["items"])
    seen = {i["advice"] for i in a["items"]}
    assert {"KEEP", "WATCH"} & seen and ({"ADD", "TARGET"} & seen)
    for code, act in (("DROP", "drop"), ("ADD", "add"), ("TARGET", "target")):
        x = next((i for i in a["items"] if i["advice"] == code), None)
        if x:
            d = advisor.hcp_advice(load_user("rep_106nr"), x["jnj_id"], terr)
            assert d["action"] == act and d["if_done"]["outcome"] in ("applied", "removed", "undone")
            assert d["if_not"]["points"] and len(d["timeline"]) == 3


def test_advisor_is_scoped_and_served(kb):
    from server.api import app
    with TestClient(app) as c:
        t = c.post("/api/login", json={"user_id": "rep_106nr", "password": "rep-demo-2026", "site": "rep"}).json()["token"]
        H = {"Authorization": f"Bearer {t}"}
        mine = c.get("/api/plan/territories", headers=H).json()["territories"][0]["territory"]
        assert c.get(f"/api/advisor?territory={mine}", headers=H).status_code == 200
        other = query("SELECT territory FROM jib_aws.iconnect_final_call_plan_out WHERE selling_div_code = '200-SD' LIMIT 1")[0]["territory"]
        assert c.get(f"/api/advisor?territory={other}", headers=H).status_code == 403
        zs = c.post("/api/login", json={"user_id": "cor_analyst", "password": "cor-demo-2026", "site": "zs"}).json()["token"]
        assert c.get(f"/api/advisor?territory={mine}", headers={"Authorization": f"Bearer {zs}"}).status_code == 403   # reps only
        tr = c.get("/api/trend", headers=H).json()["quarters"]
        assert [x["quarter"] for x in tr] == ["Q1'26", "Q2'26", "Q3'26"]
