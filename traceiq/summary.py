"""Dashboard analytics: every change in the quarter, attributed to its rule, computed in bulk.

This is the deterministic engine behind the dashboards (counts per rule, team and territory).
It applies the same rule logic as the per-customer checks, vectorised over the whole quarter,
and is cached on the server per data version. Answers to questions never come from here: the
agents still trace and check each customer themselves.
"""
import os
import threading
from functools import lru_cache

import numpy as np
import pandas as pd

from .db import df, frame
from .llm_cache import data_version
from .pipeline import BAD_STATUS, NSR, NSS
from .usage import STATE_DIR

CACHE = os.path.join(STATE_DIR, "summary")
_locks = {}
_lock_guard = threading.Lock()


def _disk_cached(name):
    """Compute once per data version, keep on disk (fast restarts) and in memory, one thread at a time."""
    def deco(fn):
        memo = {}

        def wrap():
            if "v" in memo:
                return memo["v"]
            with _lock_guard:
                lock = _locks.setdefault(name, threading.Lock())
            with lock:
                if "v" in memo:
                    return memo["v"]
                os.makedirs(CACHE, exist_ok=True)
                path = os.path.join(CACHE, f"{name}_{data_version()}.pkl")
                if os.path.exists(path):
                    try:
                        memo["v"] = pd.read_pickle(path)
                        return memo["v"]
                    except Exception:
                        pass
                v = fn()
                pd.to_pickle(v, path)
                memo["v"] = v
                return v
        wrap.cache_clear = memo.clear
        return wrap
    return deco
COLS = "selling_div_code, territory, jnj_id, acct_typ, cp_tgt_flag, customer_status, primary_spec, secondary_spec, sales_direction"


def _t(table):
    return df(f"SELECT {COLS} FROM jib_aws.{table}")


def _key(d):
    return d.jnj_id + "|" + d.territory


def _ev(d, stage, rule, action):
    if d.empty:
        return pd.DataFrame(columns=["stage", "rule", "action", "selling_div_code", "territory", "jnj_id"])
    e = d[["selling_div_code", "territory", "jnj_id"]].copy()
    e.insert(0, "action", action); e.insert(0, "rule", rule); e.insert(0, "stage", stage)
    return e


def _compute() -> pd.DataFrame:
    inp, pre, proc, post, mstr, cp, fin = (_t(t) for t in ("inp_cppa_srchb_univ", "pre_proc_cppa_srchb_univ", "proc_cppa_srchb_univ",
                                                          "post_proc_cppa_srchb_univ", "mstr_cppa_srchb_univ", "iconnect_cp_out",
                                                          "iconnect_final_call_plan_out"))
    ev = []
    ev.append(_ev(inp[~_key(inp).isin(set(_key(pre)))], "INPUT", "ALIGNMENT_REFRESH", "DROP"))
    fdel = set(_key(frame("lnd_ce_forced_del")))
    fins = set(_key(frame("lnd_ce_forced_ins")))
    spec = frame("spec_incl_excl")
    kaiser = set(df("SELECT DISTINCT jnj_id FROM jib_aws.jnj_affiliation WHERE upper(account_name) LIKE '%KAISER%'").jnj_id)
    gone = proc[~_key(proc).isin(set(_key(post)))].copy()
    rule = pd.Series("UNEXPLAINED", index=gone.index)
    rule[_key(gone).isin(fdel)] = "FORCED_DELETE"
    m = (rule == "UNEXPLAINED") & (gone.acct_typ == "PROF") & gone.customer_status.isin(BAD_STATUS)
    rule[m] = "CUSTOMER_STATUS"
    for team, g in spec.groupby("team_id"):
        specs = set(g.spec)
        tm = (rule == "UNEXPLAINED") & (gone.selling_div_code == team) & (gone.acct_typ == "PROF")
        hit = gone.primary_spec.isin(specs) | gone.secondary_spec.isin(specs)
        if (g.incl_excl == "INCL").any():
            rule[tm & ~hit] = "SPEC_INCL"
        else:
            rule[tm & hit] = "SPEC_EXCL"
    rule[(rule == "UNEXPLAINED") & (gone.selling_div_code == "200-SI") & gone.jnj_id.isin(kaiser)] = "KAISER_AFFILIATION"
    for r, g in gone.groupby(rule):
        ev.append(_ev(g, "INPUT", r, "DROP"))
    new = post[~_key(post).isin(set(_key(proc)))]
    ev.append(_ev(new[_key(new).isin(fins)], "INPUT", "FORCED_INSERT", "ADD"))
    ev.append(_ev(mstr[~_key(mstr).isin(set(_key(cp)))], "JCPM", "REP_DROP", "DROP"))
    ev.append(_ev(cp[~_key(cp).isin(set(_key(mstr)))], "JCPM", "REP_ADD", "ADD"))
    both = mstr.merge(cp, on=["selling_div_code", "territory", "jnj_id"], suffixes=("_b", "_a"))
    ev.append(_ev(both[both.cp_tgt_flag_b != both.cp_tgt_flag_a], "JCPM", "REP_TARGET_CHANGE", "UPDATE"))
    ev.append(_ev(both[both.sales_direction_b != both.sales_direction_a], "JCPM", "SALES_DIRECTION_CHANGE", "UPDATE"))
    itci = set(frame("itci_jnj_exclusion").jnj_id)
    veeva = set(frame("mstr_jcpm_employee_veeva").jnj_id)
    tiers = dict(zip(*[frame("caplyta_hcp_tier")[c] for c in ("jnj_id", "tier")]))
    vsap = set(frame("onc_vsap_q326").territory)
    s1 = cp[~(cp.selling_div_code.isin(NSS | NSR) & (cp.acct_typ == "PROF") & cp.jnj_id.isin(itci))]
    s2 = s1[s1.jnj_id.isin(veeva)]
    tg = s2[(s2.acct_typ == "PROF") & (s2.cp_tgt_flag == "TRUE")]
    common = set(tg[tg.selling_div_code.isin(NSS)].jnj_id) & set(tg[tg.selling_div_code.isin(NSR)].jnj_id)
    tier = s2.jnj_id.map(tiers).astype(float)
    base = s2.jnj_id.isin(common) & (s2.acct_typ == "PROF") & (s2.cp_tgt_flag == "TRUE") & tier.notna()
    cap_drop = set(_key(s2[base & ((s2.selling_div_code.isin(NSR) & (tier <= 3)) | (s2.selling_div_code.isin(NSS) & (tier >= 4)))]))
    gone = cp[~_key(cp).isin(set(_key(fin)))].copy()
    rule = pd.Series("UNEXPLAINED", index=gone.index)
    rule[~_key(gone).isin(set(_key(s1)))] = "ITCI_EXCLUSION"
    rule[(rule == "UNEXPLAINED") & ~gone.jnj_id.isin(veeva)] = "INVALID_VEEVA"
    rule[(rule == "UNEXPLAINED") & _key(gone).isin(cap_drop)] = "CAPLYTA_HCP_TIER"
    rule[(rule == "UNEXPLAINED") & gone.territory.isin(vsap)] = "ONC_VSAP_REMOVAL"
    for r, g in gone.groupby(rule):
        ev.append(_ev(g, "OUTPUT", r, "DROP"))
    ev.append(_ev(fin[~_key(fin).isin(set(_key(cp)))], "OUTPUT", "IMM_DERM_MIRRORING", "ADD"))
    caps = frame("under_capacity_terr")
    for team, c in zip(caps.team, caps.capacity.astype(int)):
        terrs = cp[cp.selling_div_code == team].territory.unique()
        n = fin[(fin.selling_div_code == team) & (fin.cp_tgt_flag == "TRUE")].groupby("territory").jnj_id.nunique()
        n = n.reindex(terrs, fill_value=0)
        low = pd.DataFrame({"territory": n[n < c].index, "selling_div_code": team, "jnj_id": ""})
        ev.append(_ev(low, "OUTPUT", "UNDER_CAPACITY", "FLAG"))
    return pd.concat([e for e in ev if len(e)], ignore_index=True)


@_disk_cached("change_events")
def change_events() -> pd.DataFrame:
    return _compute()


@_disk_cached("funnel_counts")
def funnel_counts() -> pd.DataFrame:
    """Records and targets per team at each pipeline stage."""
    parts = []
    for label, t in (("iConnect input", "inp_cppa_srchb_univ"), ("JCPM UI", "mstr_cppa_srchb_univ"),
                     ("After JCPM window", "iconnect_cp_out"), ("Final output", "iconnect_final_call_plan_out")):
        d = df(f"""SELECT selling_div_code, COUNT(*) AS records, SUM(CASE WHEN cp_tgt_flag='TRUE' THEN 1 ELSE 0 END) AS targets,
                   COUNT(DISTINCT territory) AS territories FROM jib_aws.{t} GROUP BY 1""")
        d["stage"] = label
        parts.append(d)
    return pd.concat(parts, ignore_index=True)


def division(ctx) -> dict:
    """Plain-language numbers for the teams a user can see."""
    e = change_events()
    f = funnel_counts()
    if not ctx.all_teams:
        e = e[e.selling_div_code.isin(ctx.teams)]
        f = f[f.selling_div_code.isin(ctx.teams)]
    stage = f.groupby("stage")[["records", "targets", "territories"]].sum()
    order = ["iConnect input", "JCPM UI", "After JCPM window", "Final output"]
    stage = stage.reindex(order).fillna(0).astype(int)
    drops = e[e.action == "DROP"].groupby("rule").size().sort_values(ascending=False)
    by_team = e.groupby(["selling_div_code", "action"]).size().unstack(fill_value=0)
    top_terr = e[e.action == "DROP"].groupby("territory").size().sort_values(ascending=False).head(8)
    under = e[e.rule == "UNDER_CAPACITY"]
    return {"teams": sorted(f.selling_div_code.unique()),
            "funnel": [{"stage": s, **stage.loc[s].to_dict()} for s in order],
            "drops_by_rule": [{"rule": k, "count": int(v)} for k, v in drops.items()],
            "adds": int((e.action == "ADD").sum()), "drops": int((e.action == "DROP").sum()),
            "updates": int((e.action == "UPDATE").sum()),
            "by_team": [{"team": t, **{k: int(v) for k, v in r.items()}} for t, r in by_team.iterrows()],
            "top_drop_territories": [{"territory": k, "drops": int(v)} for k, v in top_terr.items()],
            "under_capacity": [{"territory": t, "team": tm} for t, tm in zip(under.territory, under.selling_div_code)][:50],
            "under_capacity_count": int(len(under))}


@_disk_cached("territory_stats")
def territory_stats() -> pd.DataFrame:
    """Per territory: final records and targets, drops and adds this quarter, capacity flag."""
    fin = df("""SELECT territory, any_value(territory_name) AS name, any_value(selling_div_code) AS team, COUNT(*) AS records,
                SUM(CASE WHEN cp_tgt_flag='TRUE' THEN 1 ELSE 0 END) AS targets FROM jib_aws.iconnect_final_call_plan_out GROUP BY 1""")
    e = change_events()
    drops = e[e.action == "DROP"].groupby("territory").size().rename("dropped")
    adds = e[e.action == "ADD"].groupby("territory").size().rename("added")
    changed = e[e.action == "UPDATE"].groupby("territory").size().rename("changed")
    under = set(e[e.rule == "UNDER_CAPACITY"].territory)
    caps = dict(zip(frame("under_capacity_terr").team, frame("under_capacity_terr").capacity.astype(int)))
    out = fin.set_index("territory").join([drops, adds, changed]).fillna(0).reset_index()
    out["capacity"] = out.team.map(caps)
    out["under_capacity"] = out.territory.isin(under)
    for c in ("records", "targets", "dropped", "added", "changed"):
        out[c] = out[c].astype(int)
    return out


def territories_for(ctx) -> list[dict]:
    t = territory_stats()
    t = t[[ctx.can_see(x) for x in t.territory]] if not ctx.all_teams else t
    return [{k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()} for r in t.sort_values("territory").to_dict("records")]


def changes_for(ctx, rule: str = "", territory: str = "", action: str = "", limit: int = 60) -> dict:
    """Individual customers behind a dashboard number (click a bar to see who), with names."""
    e = change_events()
    e = e[e.jnj_id != ""]
    if not ctx.all_teams:
        e = e[e.selling_div_code.isin(ctx.teams)]
    if rule:
        e = e[e.rule == rule]
    if territory:
        e = e[e.territory == territory]
    if action:
        e = e[e.action == action]
    total = len(e)
    e = e.head(limit)
    names = {}
    if len(e):
        ids = sorted(set(e.jnj_id))
        m = df(f"SELECT jnj_id, full_name, city FROM jib_aws.hcp_master WHERE jnj_id IN ({','.join('?' * len(ids))})", ids)
        names = {r.jnj_id: (r.full_name, r.city) for r in m.itertuples()}
    rows = [{"jnj_id": r.jnj_id, "name": names.get(r.jnj_id, ("", ""))[0], "city": names.get(r.jnj_id, ("", ""))[1],
             "territory": r.territory, "team": r.selling_div_code, "stage": r.stage, "rule": r.rule, "action": r.action}
            for r in e.itertuples()]
    return {"total": int(total), "rows": rows}


# ---------------------------------------------------------------- command-center and overlap analytics
NSS_T, NSR_T = {"106-NA", "106-NB"}, {"106-NR"}


@_disk_cached("final")
def _final() -> pd.DataFrame:
    return df("SELECT selling_div_code, territory, jnj_id, acct_typ, cp_tgt_flag FROM jib_aws.iconnect_final_call_plan_out")


@lru_cache(maxsize=1)
def _mirror_of() -> dict:
    m = frame("imm_derm_mapping")
    return {**dict(zip(m.base_terr, m.mirror_terr)), **dict(zip(m.mirror_terr, m.base_terr))}


def universe(ctx) -> dict:
    f = _final()
    if not ctx.all_teams:
        f = f[f.selling_div_code.isin(ctx.teams)]
    e = change_events()
    e = e if ctx.all_teams else e[e.selling_div_code.isin(ctx.teams)]
    seg = e[e.action != "FLAG"].groupby(["stage", "action"]).size()
    return {"hcps": int(f[f.acct_typ == "PROF"].jnj_id.nunique()), "accounts": int(f[f.acct_typ == "ACCT"].jnj_id.nunique()),
            "records": int(len(f)), "targets": int((f.cp_tgt_flag == "TRUE").sum()), "territories": int(f.territory.nunique()),
            "teams": int(f.selling_div_code.nunique()),
            "by_stage": [{"stage": s, "dropped": int(seg.get((s, "DROP"), 0)), "added": int(seg.get((s, "ADD"), 0)),
                          "changed": int(seg.get((s, "UPDATE"), 0))} for s in ("INPUT", "JCPM", "OUTPUT")],
            "unexplained": int((e.rule == "UNEXPLAINED").sum())}


@_disk_cached("overlap_table")
def _overlap_table() -> pd.DataFrame:
    """One row per customer on the final output in more than one territory, classified once and cached."""
    f = _final()
    n = f.groupby("jnj_id").territory.nunique()
    g = f[f.jnj_id.isin(n[n > 1].index)].sort_values(["jnj_id", "territory"])
    agg = g.groupby("jnj_id").agg(terrs=("territory", tuple), teams=("selling_div_code", lambda x: frozenset(x)),
                                  targets=("cp_tgt_flag", tuple))
    mo = _mirror_of()
    has_nss = agg.teams.map(lambda t: bool(t & NSS_T)); has_nsr = agg.teams.map(lambda t: bool(t & NSR_T))
    pair = agg.terrs.map(lambda t: len(t) == 2 and mo.get(t[0]) == t[1])
    agg["kind"] = np.select([has_nss & has_nsr, pair, agg.teams.map(len) > 1],
                            ["Caplyta NSS and NSR", "200-SD mirror pair", "Several teams"], "Several territories in one team")
    agg["count"] = agg.terrs.map(len)
    return agg.reset_index()


@_disk_cached("heatmap")
def _heatmap() -> list:
    f = _final()
    o = _overlap_table()
    g = f[f.jnj_id.isin(set(o.jnj_id))][["jnj_id", "selling_div_code"]].drop_duplicates()
    pairs = g.merge(g, on="jnj_id")
    pairs = pairs[pairs.selling_div_code_x < pairs.selling_div_code_y]
    hm = pairs.groupby(["selling_div_code_x", "selling_div_code_y"]).jnj_id.nunique().sort_values(ascending=False).head(40)
    return [{"a": a, "b": b, "count": int(c)} for (a, b), c in hm.items()]


def overlaps(ctx, territory: str = "", team: str = "", kind: str = "", limit: int = 80) -> dict:
    """Customers on the final output in more than one territory: who else covers them, and why it matters."""
    o = _overlap_table()
    if territory:
        o = o[o.terrs.map(lambda t: territory in t)]
    elif team:
        o = o[o.teams.map(lambda t: team in t)]
    elif not ctx.all_teams:
        o = o[o.teams.map(lambda t: bool(t & ctx.teams))]
    counts = o.kind.value_counts().to_dict()
    if kind:
        o = o[o.kind == kind]
    o = o.sort_values(["count", "jnj_id"], ascending=[False, True])
    total = int(len(o))
    sel = o.head(limit)
    rows = []
    for r in sel.itertuples():
        rows.append({"jnj_id": r.jnj_id, "kind": r.kind, "count": int(r.count),
                     "where": [{"territory": t if ctx.can_see(t) else None, "team": t[:6],
                                "label": t if ctx.can_see(t) else f"a {t[:6]} territory outside your access",
                                "target": f == "TRUE"} for t, f in zip(r.terrs, r.targets)]})
    if rows:
        ids2 = [r["jnj_id"] for r in rows]
        m = df(f"SELECT jnj_id, full_name, primary_spec, city FROM jib_aws.hcp_master WHERE jnj_id IN ({','.join('?' * len(ids2))})", ids2)
        nm = {r.jnj_id: (r.full_name, r.primary_spec, r.city) for r in m.itertuples()}
        for r in rows:
            r["name"], r["specialty"], r["city"] = nm.get(r["jnj_id"], ("", "", ""))
    heat = _heatmap() if ctx.all_teams and not territory and not team else []
    return {"total": total, "counts": {k: int(v) for k, v in counts.items()}, "rows": rows, "heatmap": heat}


def hcp_history(ctx, jnj_id: str) -> dict:
    """Where an HCP sat on the final output in each quarter, plus engagement per team."""
    from .db import quarters, schema
    out = []
    for q in quarters():
        r = df(f"SELECT territory, selling_div_code, cp_tgt_flag FROM {schema(q)}.iconnect_final_call_plan_out WHERE jnj_id = ?", [jnj_id])
        out.append({"quarter": q, "placements": [{"territory": t if ctx.can_see(t) else None, "team": t[:6],
                                                  "label": t if ctx.can_see(t) else f"a {t[:6]} territory outside your access",
                                                  "target": f == "TRUE"} for t, f in zip(r.territory, r.cp_tgt_flag)]})
    e = df("SELECT selling_div_code AS team, quarter, calls, engagement_score FROM jib_aws.hcp_engagement WHERE jnj_id = ? ORDER BY quarter", [jnj_id])
    if not ctx.all_teams:
        e = e[e.team.isin(ctx.teams)]
    return {"jnj_id": jnj_id, "quarters": out, "engagement": e.to_dict("records")}
