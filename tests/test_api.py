"""The API server behind both websites: sign-in rules, live events, isolation and every feature endpoint."""
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from server.api import app


@pytest.fixture(scope="module")
def client(kb):
    with TestClient(app) as c:
        yield c


def token(c, user, pw, site):
    return c.post("/api/login", json={"user_id": user, "password": pw, "site": site}).json()["token"]


def H(t):
    return {"Authorization": f"Bearer {t}"}


def wait(c, t, job):
    for _ in range(200):
        j = c.get(f"/api/jobs/{job}", headers=H(t)).json()
        if j["status"] != "running":
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_sign_in_rules(client):
    assert client.post("/api/login", json={"user_id": "rep_106nr", "password": "rep-demo-2026", "site": "zs"}).status_code == 403
    assert client.post("/api/login", json={"user_id": "cor_analyst", "password": "cor-demo-2026", "site": "rep"}).status_code == 403
    assert client.post("/api/login", json={"user_id": "cor_analyst", "password": "wrong", "site": "zs"}).status_code == 401
    assert client.get("/api/me").status_code == 401


def test_rep_question_appears_live_on_zs_site_and_nothing_leaks(client):
    zs, rep = token(client, "cor_analyst", "cor-demo-2026", "zs"), token(client, "rep_106nr", "rep-demo-2026", "rep")
    with client.websocket_connect(f"/ws?token={zs}") as wz, client.websocket_connect(f"/ws?token={rep}") as wr:
        wz.receive_json(); wr.receive_json()
        q = client.get("/api/examples", headers=H(rep)).json()["examples"][0]
        job = client.post("/api/ask", json={"question": q, "conversation_id": "t1"}, headers=H(rep)).json()["job_id"]
        got = []

        def read(ws, out):
            try:
                while True:
                    e = json.loads(ws.receive_text()); out.append(e)
                    if e["type"] == "job_done":
                        return
            except Exception:
                return
        th = threading.Thread(target=read, args=(wz, got), daemon=True); th.start(); th.join(30)
        assert got[0]["type"] == "job_started" and got[0]["role"] == "rep" and got[0]["job_id"] == job
        assert any(e["type"] == "step" for e in got) and got[-1]["type"] == "job_done"
        mine = []
        th = threading.Thread(target=read, args=(wr, mine), daemon=True); th.start(); th.join(10)
        assert mine and mine[-1]["type"] == "job_done"
        job2 = client.post("/api/ask", json={"question": "Is territory 250-OK-1111111 under capacity?"}, headers=H(zs)).json()["job_id"]
        wait(client, zs, job2)
        leak = []
        def listen():
            try:
                leak.append(wr.receive_text())
            except Exception:      # the socket closes when the test ends; that is the expected outcome
                pass
        th = threading.Thread(target=listen, daemon=True); th.start(); th.join(1.5)
        assert leak == [], "an analyst's question reached the rep"
    res = wait(client, rep, job)["result"]
    assert res["status"] == "ANSWERED" and res["trace_path"] and res["steps"]


def test_feature_endpoints(client):
    rep, zs = token(client, "rep_106nr", "rep-demo-2026", "rep"), token(client, "cor_analyst", "cor-demo-2026", "zs")
    d = client.get("/api/dashboard", headers=H(rep)).json()
    assert d["kind"] == "rep" and d["teams"] == ["106-NR"]
    assert client.get("/api/dashboard", headers=H(zs)).json()["kind"] == "zs"
    terr = client.get("/api/territories", headers=H(rep)).json()["territories"][0]["territory"]
    assert terr.startswith("106-NR")
    recs = client.get(f"/api/recommendations?territory={terr}&n=3", headers=H(rep)).json()["recommendations"]
    sc = [{"name": "A", "actions": [{"action": "add", "jnj_id": recs[0]["jnj_id"], "territory": terr}]}]
    assert client.post("/api/whatif", json={"scenarios": sc}, headers=H(rep)).status_code == 200
    bad = [{"name": "X", "actions": [{"action": "add", "jnj_id": "12345678", "territory": "200-SD-1234567"}]}]
    assert client.post("/api/whatif", json={"scenarios": bad}, headers=H(rep)).status_code == 403
    assert client.post("/api/whatif/report?format=pdf", json={"scenarios": sc}, headers=H(rep)).content[:4] == b"%PDF"
    assert client.get("/api/report/plan?format=xlsx", headers=H(rep)).content[:2] == b"PK"
    assert client.get(f"/api/recommendations/report?territory={terr}", headers=H(rep)).content[:4] == b"%PDF"
    bj = client.post("/api/bulk", files={"file": ("ids.csv", ("jnj_id\n" + "\n".join(r["jnj_id"] for r in recs)).encode())}, headers=H(rep)).json()["job_id"]
    assert wait(client, rep, bj)["status"] == "done"
    assert client.get(f"/api/bulk/{bj}/download?format=xlsx", headers=H(rep)).content[:2] == b"PK"
    assert client.get("/api/review", headers=H(rep)).status_code == 403
    items = client.get("/api/review", headers=H(zs)).json()["items"]
    assert items
    r = client.post("/api/review", json={"user_id": items[0]["user_id"], "sk": items[0]["sk"], "verdict": "Verified"}, headers=H(zs))
    assert r.json()["ok"]
    assert client.get("/api/rules?q=tier", headers=H(zs)).json()["rules"]
    assert client.get("/api/hcp/search?q=Evelyn Marchetti", headers=H(zs)).json()["results"][0]["full_name"] == "Dr. Evelyn Marchetti"
    assert client.get("/api/hcp/search?q=Evelyn Marchetti", headers=H(rep)).json()["results"] == []   # 106-NA is not the rep's
    assert client.get("/api/usage", headers=H(zs)).json()["items"]
