"""The JCPM window: activity log, morning brief, anonymity, team and TA views, reports; and no TRx or decile anywhere."""
import pandas as pd
from fastapi.testclient import TestClient

from server.api import app
from traceiq import window as jw
from traceiq.access import load_user
from traceiq.db import query


def test_activity_log_adds_up_to_the_final_changes():
    a = jw.activity()
    assert sorted(a.window_day.unique()) == list(range(1, 11))
    mstr = {(r["jnj_id"], r["territory"]) for r in query("SELECT jnj_id, territory FROM jib_aws.mstr_cppa_srchb_univ")}
    cp = {(r["jnj_id"], r["territory"]) for r in query("SELECT jnj_id, territory FROM jib_aws.iconnect_cp_out")}
    assert (a.action == "DROP").sum() == len(mstr - cp) and (a.action == "ADD").sum() == len(cp - mstr)
    assert set(a.rep_id) <= set(jw.roster().rep_id)


def test_brief_by_day_and_anonymity():
    rep = load_user("rep_106nr")
    b1 = jw.brief(rep, 1)
    assert b1["me"]["window_to_date"]["total"] == 0 and "opens today" in b1["summary"]
    b = jw.brief(rep, 6)
    assert b["me"]["window_to_date"]["total"] == sum(s["total"] for s in b["me"]["series"])
    assert all(r["rep"] == "You" or r["rep"].startswith("Rep ") for r in b["team_view"]["leaderboard"])
    assert all(r["territory"] in (None, b["territory"]) for r in b["team_view"]["leaderboard"])
    assert sum(r["window_to_date"] for r in b["team_view"]["leaderboard"]) <= b["team_view"]["window_to_date"]["total"]
    zs = jw.team_view(load_user("cor_analyst"), "106-NR", 6)
    assert not any(r["rep"].startswith("Rep ") for r in zs["leaderboard"])
    later = jw.brief(rep, 11)
    assert later["me"]["window_to_date"]["total"] >= b["me"]["window_to_date"]["total"] and "closed" in later["summary"]


def test_window_endpoints_and_reports(kb):
    with TestClient(app) as c:
        rh = {"Authorization": "Bearer " + c.post("/api/login", json={"user_id": "rep_106nr", "password": "rep-demo-2026", "site": "rep"}).json()["token"]}
        zh = {"Authorization": "Bearer " + c.post("/api/login", json={"user_id": "cor_analyst", "password": "cor-demo-2026", "site": "zs"}).json()["token"]}
        assert c.get("/api/window/meta", headers=rh).json()["days"] == 10
        assert c.get("/api/window/brief?day=5", headers=rh).status_code == 200
        assert c.get("/api/window/brief?day=5", headers=zh).status_code == 403          # the brief is for reps
        assert c.get("/api/window/team?team=200-SD&day=5", headers=rh).status_code == 403
        assert c.get("/api/window/ta?ta=200&day=5", headers=rh).status_code == 403
        assert c.get("/api/window/overview?day=5", headers=zh).json()["window_to_date"]["total"] > 0
        assert c.get("/api/window/report?period=daily&day=5&format=pdf", headers=rh).content[:4] == b"%PDF"
        assert c.get("/api/window/report?period=wtd&day=5&format=xlsx", headers=rh).content[:2] == b"PK"
        assert c.get("/api/window/report?period=wtd&day=5&team=106-PI&format=xlsx", headers=zh).content[:2] == b"PK"
        assert c.get("/api/window/report?period=daily&day=1&format=pdf", headers=rh).status_code == 400


def test_no_prescription_data_anywhere():
    e = pd.read_parquet(__import__("traceiq.db", fromlist=["DATA_DIR"]).DATA_DIR + "/hcp_engagement.parquet")
    assert not any(c in e.columns for c in ("trx", "trx_growth", "potential_decile"))
    from traceiq import recommender
    assert not any("trx" in f or "decile" in f for f in recommender.FEATURES)
