"""Fixes from review: analyst search and history, ID prefixes, recommendations, knowledge-base filtering and rule detail."""
from fastapi.testclient import TestClient

from server.api import app


def _h(c, user="cor_analyst", pw="cor-demo-2026", site="zs"):
    return {"Authorization": "Bearer " + c.post("/api/login", json={"user_id": user, "password": pw, "site": site}).json()["token"]}


def test_analyst_sees_any_hcp_and_partial_ids(kb):
    with TestClient(app) as c:
        H = _h(c)
        r = c.get("/api/hcp/search?q=416", headers=H).json()["results"]
        assert r and all(x["jnj_id"].startswith("416") for x in r)
        j = r[0]["jnj_id"]
        assert c.get(f"/api/hcp/{j}/history", headers=H).status_code == 200
        assert c.get("/api/hcp/99999999/history", headers=H).status_code == 404


def test_next_best_skips_account_only_teams(kb):
    with TestClient(app) as c:
        H = _h(c)
        terrs = c.get("/api/territories?hcp_only=true", headers=H).json()["territories"]
        assert terrs and not any(t["team"] in ("106-KS", "106-KM", "200-SB", "250-AB") for t in terrs)
        r = c.get(f"/api/recommendations?territory={terrs[0]['territory']}&n=5", headers=H).json()
        assert r["recommendations"] and r["note"] is None
        km = c.get("/api/territories?team=106-KM", headers=H).json()["territories"][0]["territory"]
        assert "accounts only" in c.get(f"/api/recommendations?territory={km}", headers=H).json()["note"]


def test_knowledge_base_filters_by_team_and_area(kb):
    with TestClient(app) as c:
        H = _h(c)
        ks = c.get("/api/rules?q=106-KS", headers=H).json()["rules"]
        assert ks and all(r["scope"] in ("every team", "106-KS") or "106-KS" in r["scope"] for r in ks)
        assert not any("106-PI" in r["scope"] and "106-KS" not in r["scope"] for r in ks)
        area = c.get("/api/rules?q=106", headers=H).json()["rules"]
        assert {"106-PI", "106-NR"} <= {s for r in area for s in r["scope"].split(", ")}
        assert not any(r["scope"].startswith("200-") for r in area)
        cap = next(r for r in c.get("/api/rules?q=Caplyta tier", headers=H).json()["rules"] if r["rule"] == "CAPLYTA_HCP_TIER")
        assert len(cap["detail"]) > 150 and "tier" in cap["example"]
