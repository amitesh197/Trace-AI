"""Next-best-HCP recommendations for next quarter's call plan (field force intelligence).

1. A gradient-boosting model learns from engagement history (calls, engagement score and their
   changes, past targeting, specialty) which HCPs went on to productive engagement next quarter
   (hcp_engagement, Q1'26 and Q2'26 -> outcome). No prescription data (TRx) or deciles are used.
2. It scores this quarter's HCPs (Q3'26) to predict next quarter's productive engagement.
3. For a territory, candidates are HCPs aligned to it who are not targets yet (non-targets on the
   plan, plus aligned HCPs iConnect did not send). Anyone the business rules would remove is
   filtered out, and conflicts with other teams are flagged.
4. The AI writes a short reason for every recommendation in ONE call (cached).

The data is synthetic, so this proves the approach, not real-world accuracy.
"""
import json
import os
from functools import lru_cache

import joblib
import numpy as np
import pandas as pd
from pydantic import BaseModel

from .db import df, query
from .pipeline import BAD_STATUS, NSR, NSS, specialty_drop, vsap_territories
from .usage import STATE_DIR

MODEL_DIR = os.path.join(STATE_DIR, "models")
MODEL_PATH = os.path.join(MODEL_DIR, "recommender.joblib")
META_PATH = os.path.join(MODEL_DIR, "recommender_meta.json")
FEATURES = ["calls", "engagement_score", "was_target_n", "spec_code", "prev_target_n", "quarters_targeted",
            "calls_change", "engagement_change", "engagement_trend"]
SPECS = ["PSY", "NP", "PA", "NEU", "IM", "FM", "PED", "DER", "RHU", "GAS", "ONC", "HEM", "URO"]


def _prep(h: pd.DataFrame) -> pd.DataFrame:
    """Features per customer-team-quarter, including how the customer looked in earlier quarters."""
    h = h.sort_values(["jnj_id", "selling_div_code", "quarter"]).copy()
    h["was_target_n"] = (h.was_target == "TRUE").astype(int)
    h["spec_code"] = h.primary_spec.map({s: i for i, s in enumerate(SPECS)}).fillna(-1).astype(int)
    g = h.groupby(["jnj_id", "selling_div_code"])
    h["prev_target_n"] = g.was_target_n.shift(1).fillna(0).astype(int)
    h["quarters_targeted"] = g.was_target_n.cumsum() - h.was_target_n
    h["calls_change"] = (h.calls - g.calls.shift(1)).fillna(0)
    h["engagement_change"] = (h.engagement_score - g.engagement_score.shift(1)).fillna(0)
    h["engagement_trend"] = (h.engagement_score - g.engagement_score.shift(2)).fillna(h["engagement_change"])
    return h


@lru_cache(maxsize=1)
def _all_history() -> pd.DataFrame:
    return _prep(df("""SELECT e.*, m.primary_spec FROM jib_aws.hcp_engagement e LEFT JOIN jib_aws.hcp_master m USING (jnj_id)"""))


def _history(quarter: str) -> pd.DataFrame:
    h = _all_history()
    return h[h.quarter == quarter]


def train() -> dict:
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.inspection import permutation_importance
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import train_test_split
    h = _all_history()
    h = h[h.quarter.isin(["Q1'26", "Q2'26"]) & h.productive_next_quarter.notna()]
    X, y = h[FEATURES].astype(float), h.productive_next_quarter.astype(int)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=2026, stratify=y)
    model = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.08, random_state=2026)
    model.fit(Xtr, ytr)
    auc = float(roc_auc_score(yte, model.predict_proba(Xte)[:, 1]))
    sample = Xte.sample(min(5000, len(Xte)), random_state=1)
    imp = permutation_importance(model, sample, yte.loc[sample.index], n_repeats=3, random_state=1, scoring="roc_auc")
    importance = sorted(zip(FEATURES, imp.importances_mean.round(4).tolist()), key=lambda x: -x[1])
    os.makedirs(MODEL_DIR, exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    cur = _history("Q3'26").copy()
    cur["score"] = model.predict_proba(cur[FEATURES].astype(float))[:, 1].round(4)
    cur[["jnj_id", "selling_div_code", "score", "calls", "calls_change", "engagement_score", "engagement_change", "was_target",
         "quarters_targeted"]].to_parquet(os.path.join(MODEL_DIR, "scores.parquet"), index=False)
    meta = {"auc": round(auc, 3), "trained_rows": int(len(Xtr)), "test_rows": int(len(Xte)), "positive_rate": round(float(y.mean()), 3),
            "feature_importance": importance, "trained_on": "Q1'26 and Q2'26 engagement -> next-quarter outcome",
            "scores_for": "Q4'26 planning"}
    with open(META_PATH, "w") as f:
        json.dump(meta, f, indent=2)
    _scores.cache_clear()
    return meta


@lru_cache(maxsize=1)
def _scores() -> pd.DataFrame:
    p = os.path.join(MODEL_DIR, "scores.parquet")
    if not os.path.exists(p):
        train()
    s = pd.read_parquet(p)
    s["pct"] = s.groupby("selling_div_code").score.rank(pct=True)
    return s.set_index(["jnj_id", "selling_div_code"])


def model_info() -> dict:
    if not os.path.exists(META_PATH):
        train()
    with open(META_PATH) as f:
        return json.load(f)


def _eligibility(jnj_id: str, territory: str, master: dict) -> tuple[bool, list[str]]:
    """Would the HCP survive next quarter's rules in this territory? Returns (eligible, notes)."""
    team, notes = territory[:6], []
    if master.get("customer_status") in BAD_STATUS:
        return False, [f"status {master.get('customer_status')}"]
    drop, why = specialty_drop({"acct_typ": "PROF", "selling_div_code": team, "primary_spec": master.get("primary_spec", ""),
                                "secondary_spec": master.get("secondary_spec", "")})
    if drop:
        return False, [f"specialty rule: {why}"]
    if not query("SELECT 1 FROM jib_aws.mstr_jcpm_employee_veeva WHERE jnj_id = ? LIMIT 1", [jnj_id]):
        return False, ["no valid Veeva ID"]
    if team in NSS | NSR and query("SELECT 1 FROM jib_aws.itci_jnj_exclusion WHERE jnj_id = ? LIMIT 1", [jnj_id]):
        return False, ["on the ITCI exclusion list"]
    if territory in vsap_territories():
        return False, ["territory is an ONC VSAP"]
    if team == "200-SI" and query("""SELECT 1 FROM jib_aws.jnj_affiliation WHERE jnj_id = ?
                                     AND upper(account_name) LIKE '%KAISER%' LIMIT 1""", [jnj_id]):
        return False, ["Kaiser affiliation (200-SI)"]
    if team in NSS | NSR:
        other = NSR if team in NSS else NSS
        tier = query("SELECT tier FROM jib_aws.caplyta_hcp_tier WHERE jnj_id = ?", [jnj_id])
        other_tgt = query(f"""SELECT territory FROM jib_aws.iconnect_final_call_plan_out WHERE jnj_id = ? AND cp_tgt_flag = 'TRUE'
                              AND selling_div_code IN ({','.join('?' * len(other))})""", [jnj_id, *sorted(other)])
        if tier and other_tgt:
            t = int(tier[0]["tier"])
            loses = (team in NSR and t <= 3) or (team in NSS and t >= 4)
            if loses:
                return False, [f"Caplyta tier {t}: the {'NSS' if team in NSR else 'NSR'} team keeps this HCP"]
            notes.append(f"Caplyta tier {t}: targeting here removes the HCP from the {'NSR' if team in NSS else 'NSS'} team's plan")
    return True, notes


def _reason(r) -> str:
    bits = [f"predicted engagement {r['score']:.0%} (top {max(1, int(round((1 - r['pct']) * 100)))}% in the team)",
            f"engagement score {r['engagement_score']:.2f}" + (" and rising" if r["engagement_change"] > 0.03 else " and falling" if r["engagement_change"] < -0.03 else "")]
    if r["calls_change"] > 0:
        bits.append(f"calls up by {int(r['calls_change'])} last quarter")
    elif r["calls_change"] < 0:
        bits.append(f"calls down by {int(-r['calls_change'])} last quarter")
    q = int(r.get("quarters_targeted") or 0)
    bits.append("not targeted this quarter" if r["was_target"] != "TRUE" else "already engaged")
    if q:
        bits.append(f"targeted in {q} earlier quarter{'s' if q > 1 else ''}")
    return ", ".join(bits)


class _Why(BaseModel):
    jnj_id: str
    why: str


class _WhyList(BaseModel):
    items: list[_Why]


def recommend(ctx, territory: str, n: int = 10, use_llm: bool = False) -> dict:
    ctx.require(territory)
    team = territory[:6]
    scores = _scores()
    plan = {r["jnj_id"]: r["cp_tgt_flag"] for r in query(
        "SELECT jnj_id, cp_tgt_flag FROM jib_aws.iconnect_final_call_plan_out WHERE territory = ?", [territory])}
    aligned = [r["jnj_id"] for r in query("SELECT jnj_id FROM jib_aws.mstr_cust_terr_zip WHERE territory = ?", [territory])]
    cands = sorted({j for j, f in plan.items() if f == "FALSE"} | {j for j in aligned if j not in plan})
    rows = []
    for j in cands:
        if (j, team) not in scores.index:
            continue
        s = scores.loc[(j, team)]
        rows.append({"jnj_id": j, **{k: (float(v) if isinstance(v, (np.floating, float, int, np.integer)) else v)
                                     for k, v in s.items()}, "on_plan": j in plan})
    rows.sort(key=lambda r: -r["score"])
    recs, skipped = [], []
    for r in rows:
        if len(recs) >= n:
            break
        m = query("SELECT * FROM jib_aws.hcp_master WHERE jnj_id = ?", [r["jnj_id"]])
        m = m[0] if m else {}
        if m.get("acct_typ") != "PROF":
            continue
        ok, notes = _eligibility(r["jnj_id"], territory, m)
        item = {"jnj_id": r["jnj_id"], "name": m.get("full_name", ""), "specialty": m.get("primary_spec", ""),
                "city": m.get("city", ""), "score": round(r["score"], 3), "calls_last_q": int(r["calls"]),
                "calls_change": int(r["calls_change"]), "engagement_score": r["engagement_score"],
                "engagement_change": round(r["engagement_change"], 3),
                "currently": "non-target on plan" if r["on_plan"] else "aligned, not on plan",
                "reason": _reason(r), "notes": notes}
        (recs if ok else skipped).append({**item, "excluded_because": notes} if not ok else item)
    ai = False
    if use_llm and recs:
        from .agents.llm import QuotaExceeded, structured
        try:
            out = structured(_WhyList, "You advise a pharma sales rep planning next quarter's call plan. For each HCP, write one "
                             "short, plain sentence on why they are worth targeting, using ONLY the numbers given. Keep jnj_id.",
                             json.dumps([{k: r[k] for k in ("jnj_id", "name", "specialty", "score", "engagement_score", "engagement_change",
                                                            "calls_last_q", "calls_change", "currently", "notes")} for r in recs]))
            whys = {w.jnj_id: w.why for w in (out.items if out else [])}
            for r in recs:
                if whys.get(r["jnj_id"]):
                    r["ai_reason"] = whys[r["jnj_id"]]; ai = True
        except QuotaExceeded:
            pass
    note = None
    if not rows:
        note = (f"{team} covers accounts only, so there are no HCPs to recommend." if not any(m for m in query(
            "SELECT 1 FROM jib_aws.team_type WHERE team_id = ? AND customer_type = 'PROF'", [team]))
            else "No aligned HCPs are left to add in this territory.")
    return {"territory": territory, "team": team, "recommendations": recs, "excluded": skipped[:10], "note": note,
            "candidates_scored": len(rows), "model": model_info(), "ai_reasons": ai}
