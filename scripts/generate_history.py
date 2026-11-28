"""Build Q2'26 and Q1'26 pipeline data, consistent with the Q3'26 data, plus engagement history.

  python scripts/generate_history.py      (also run automatically at the end of generate_data.py)

Each earlier quarter is "rewound" from the quarter after it: about 4% of customer-team pairs had not
joined yet, about 4% were on the plan then and left later, about 6% of target flags differ, and some
HCPs who are inactive or retired today were still active. Every pipeline rule is then applied to
that quarter's iConnect universe, so all tables of a quarter are consistent with each other.

Outputs
  data/parquet/history/Q2_26/<table>/<team>.parquet and data/parquet/history/Q2_26/<reference>.parquet
  data/parquet/history/Q1_26/...
  data/parquet/hcp_engagement.parquet   Q1'26, Q2'26 and Q3'26 engagement (outcome known for Q1'26 and Q2'26)
  evals/answer_key/history_audit_log.csv
"""
import json
import os
import shutil
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, "data", "parquet")
HIST = os.path.join(PQ, "history")
KEY = os.path.join(ROOT, "evals", "answer_key")
COLS = ["selling_div_code", "territory", "jnj_id", "cp_tgt_flag", "territory_name", "acct_typ",
        "customer_status", "primary_spec", "secondary_spec", "sales_direction"]
LND_COLS = [c for c in COLS if c != "acct_typ"]
CALL_PLAN = ["lnd_iconnect_call_plan_hcp", "lnd_iconnect_call_plan_account", "stg_iconnect_call_plan_hcp",
             "stg_iconnect_call_plan_account", "inp_cppa_srchb_univ", "pre_proc_cppa_srchb_univ", "proc_cppa_srchb_univ",
             "post_proc_cppa_srchb_univ", "mstr_cppa_srchb_univ", "iconnect_cp_out", "iconnect_final_call_plan_out"]
NSS, NSR = {"106-NA", "106-NB"}, {"106-NR"}
BAD = {"INACTV", "RETRD", "DEAD"}
QUARTERS = [("Q2'26", "Q2_26", 2025_2, 0.35), ("Q1'26", "Q1_26", 2025_1, 0.6)]   # (label, folder, seed, share of today's inactive HCPs still active then)


def read(name):
    p = os.path.join(PQ, name)
    return pd.read_parquet(p if os.path.isdir(p) else p + ".parquet").astype(str)


def key(d):
    return d.jnj_id + "|" + d.territory


def rewind(U, master, products, terr_names, sd_pairs, rng, recover):
    """The iConnect universe one quarter earlier."""
    pairs = U[["jnj_id", "selling_div_code"]].drop_duplicates()
    new_next = pairs.sample(frac=0.04, random_state=int(rng.integers(1e9)))
    gone = set(new_next.jnj_id + "|" + new_next.selling_div_code)
    prev = U[~(U.jnj_id + "|" + U.selling_div_code).isin(gone)].copy()
    # customers who were on the plan then and left later
    in_team = set(U.jnj_id + "|" + U.selling_div_code)
    adds = []
    mirror_of = dict(sd_pairs + [(b, a) for a, b in sd_pairs])
    for team, g in prev.groupby("selling_div_code"):
        n = max(1, int(len(g) * 0.04))
        typ = g.acct_typ.value_counts().idxmax()
        pool = master[(master.ta == team[:3]) & (master.acct_typ == typ)].jnj_id.values
        terrs = g.territory.unique()
        for cid in rng.choice(pool, min(n, len(pool)), replace=False):
            if f"{cid}|{team}" in in_team:
                continue
            t = terrs[int(rng.integers(len(terrs)))]
            ts = [t, mirror_of[t]] if team == "200-SD" and t in mirror_of else [t]
            for tt in ts:
                adds.append((team, tt, cid))
    a = pd.DataFrame(adds, columns=["selling_div_code", "territory", "jnj_id"])
    m = master.set_index("jnj_id")
    a["cp_tgt_flag"] = np.where(rng.random(len(a)) < 0.7, "TRUE", "FALSE")
    a["territory_name"] = a.territory.map(terr_names)
    for c in ("acct_typ", "customer_status", "primary_spec", "secondary_spec"):
        a[c] = a.jnj_id.map(m[c])
    a["sales_direction"] = [products[t][int(rng.integers(len(products[t])))] for t in a.selling_div_code]
    prev = pd.concat([prev, a[COLS]], ignore_index=True)
    # target flags differ, and some of today's inactive HCPs were still active
    flip = rng.random(len(prev)) < 0.06
    prev.loc[flip, "cp_tgt_flag"] = np.where(prev.loc[flip, "cp_tgt_flag"] == "TRUE", "FALSE", "TRUE")
    back = prev.customer_status.isin(BAD) & (rng.random(len(prev)) < recover)
    prev.loc[back, "customer_status"] = "ACTV"
    return prev.reset_index(drop=True)


def pipeline(inp, refs, rng, quarter):
    """Apply every documented rule to one quarter's universe. Returns all tables and the change log."""
    log = []

    def ev(stage, rule, action, d):
        if len(d):
            e = d[["selling_div_code", "territory", "jnj_id", "acct_typ"]].copy()
            e.insert(0, "action", action); e.insert(0, "rule", rule); e.insert(0, "stage", stage); e["quarter"] = quarter
            log.append(e)
    k = key(inp)
    drop = rng.random(len(inp)) < 0.01
    valid = set(k[~drop])
    zip_df = pd.DataFrame(sorted(valid), columns=["k"])
    zip_df[["jnj_id", "territory"]] = zip_df.k.str.split("|", expand=True)
    zip_df = pd.concat([zip_df[["jnj_id", "territory"]], refs["zip_extra"]]).drop_duplicates().sort_values(["territory", "jnj_id"])
    ev("INPUT", "ALIGNMENT_REFRESH", "DROP", inp[drop])
    pre = inp[~drop].copy(); proc = pre.copy()
    fd = proc.sample(30, random_state=int(rng.integers(1e9)))[["jnj_id", "territory"]]
    pk = key(proc)
    ev("INPUT", "FORCED_DELETE", "DROP", proc[pk.isin(set(key(fd)))])
    post = proc[~pk.isin(set(key(fd)))].copy()
    m = (post.acct_typ == "PROF") & post.customer_status.isin(BAD)
    ev("INPUT", "CUSTOMER_STATUS", "DROP", post[m]); post = post[~m]
    dropm = pd.Series(False, index=post.index)
    for team, g in refs["spec"].groupby("team_id"):
        specs = set(g.spec); ie = g.incl_excl.iloc[0]
        tm = (post.selling_div_code == team) & (post.acct_typ == "PROF")
        hit = post.primary_spec.isin(specs) | post.secondary_spec.isin(specs)
        rd = tm & (~hit if ie == "INCL" else hit)
        ev("INPUT", f"SPEC_{ie}", "DROP", post[rd]); dropm |= rd
    post = post[~dropm]
    m = (post.selling_div_code == "200-SI") & (post.acct_typ == "PROF") & post.jnj_id.isin(refs["kaiser"])
    ev("INPUT", "KAISER_AFFILIATION", "DROP", post[m]); post = post[~m]
    mstr = post.copy().reset_index(drop=True)
    cp = mstr.copy()
    u = rng.random(len(cp))
    d = u < 0.02
    ev("JCPM", "REP_DROP", "DROP", cp[d])
    fl = (u >= 0.02) & (u < 0.04)
    cp.loc[fl, "cp_tgt_flag"] = np.where(cp.loc[fl, "cp_tgt_flag"] == "TRUE", "FALSE", "TRUE")
    ev("JCPM", "REP_TARGET_CHANGE", "UPDATE", cp[fl])
    cp = cp[~d]
    fin = cp.copy()
    m = fin.selling_div_code.isin(NSS | NSR) & (fin.acct_typ == "PROF") & fin.jnj_id.isin(refs["itci"])
    ev("OUTPUT", "ITCI_EXCLUSION", "DROP", fin[m]); fin = fin[~m]
    m = ~fin.jnj_id.isin(refs["veeva"])
    ev("OUTPUT", "INVALID_VEEVA", "DROP", fin[m]); fin = fin[~m]
    tg = fin[(fin.acct_typ == "PROF") & (fin.cp_tgt_flag == "TRUE")]
    common = set(tg[tg.selling_div_code.isin(NSS)].jnj_id) & set(tg[tg.selling_div_code.isin(NSR)].jnj_id)
    t = fin.jnj_id.map(refs["tiers"]).astype(float)
    base = fin.jnj_id.isin(common) & (fin.acct_typ == "PROF") & (fin.cp_tgt_flag == "TRUE") & t.notna()
    cap = base & ((fin.selling_div_code.isin(NSR) & (t <= 3)) | (fin.selling_div_code.isin(NSS) & (t >= 4)))
    ev("OUTPUT", "CAPLYTA_HCP_TIER", "DROP", fin[cap]); fin = fin[~cap]
    m = fin.territory.isin(refs["vsap"])
    ev("OUTPUT", "ONC_VSAP_REMOVAL", "DROP", fin[m]); fin = fin[~m]
    added = []
    sd = fin[fin.selling_div_code == "200-SD"]
    have = {t: set(g.jnj_id) for t, g in sd.groupby("territory")}
    for b, mm in refs["pairs"]:
        for a_, c in ((b, mm), (mm, b)):
            ina = sd[sd.territory == a_]
            miss = ina[~ina.jnj_id.isin(have.get(c, set()))].copy()
            if len(miss):
                miss["territory"] = c; miss["territory_name"] = refs["names"].get(c, "")
                added.append(miss); have.setdefault(c, set()).update(miss.jnj_id); sd = pd.concat([sd, miss])
    if added:
        am = pd.concat(added, ignore_index=True)
        ev("OUTPUT", "IMM_DERM_MIRRORING", "ADD", am); fin = pd.concat([fin, am], ignore_index=True)
    lnd_h = inp[inp.acct_typ == "PROF"][LND_COLS]; lnd_a = inp[inp.acct_typ == "ACCT"][LND_COLS]
    tables = {"lnd_iconnect_call_plan_hcp": (lnd_h, LND_COLS), "lnd_iconnect_call_plan_account": (lnd_a, LND_COLS),
              "stg_iconnect_call_plan_hcp": (lnd_h, LND_COLS), "stg_iconnect_call_plan_account": (lnd_a, LND_COLS),
              "inp_cppa_srchb_univ": (inp, COLS), "pre_proc_cppa_srchb_univ": (pre, COLS), "proc_cppa_srchb_univ": (proc, COLS),
              "post_proc_cppa_srchb_univ": (mstr, COLS), "mstr_cppa_srchb_univ": (mstr, COLS), "iconnect_cp_out": (cp, COLS),
              "iconnect_final_call_plan_out": (fin, COLS)}
    ref = {"mstr_cust_terr_zip": zip_df, "lnd_ce_forced_del": fd, "lnd_ce_forced_ins": pd.DataFrame(columns=["jnj_id", "territory"]),
           "itci_jnj_exclusion": pd.DataFrame({"jnj_id": sorted(refs["itci"])}),
           "mstr_jcpm_employee_veeva": refs["veeva_df"], "onc_vsap_q326": pd.DataFrame({"territory": sorted(refs["vsap"])})}
    return tables, ref, pd.concat(log, ignore_index=True)


def write(folder, tables, ref, shared):
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(folder)
    for name, (d, cols) in tables.items():
        os.makedirs(os.path.join(folder, name))
        d = d[cols].astype(str)
        for team, g in d.groupby("selling_div_code"):
            g.sort_values(["territory", "jnj_id"]).to_parquet(os.path.join(folder, name, f"{team}.parquet"), index=False, row_group_size=4000)
    for name, d in {**shared, **ref}.items():
        d.astype(str).to_parquet(os.path.join(folder, f"{name}.parquet"), index=False)


def engagement(universes, finals, zip_extra, rng):
    """Three quarters of calls and engagement per customer-team, with the next quarter's outcome where known."""
    pairs = pd.concat([u[u.acct_typ == "PROF"][["jnj_id", "selling_div_code"]] for u in universes.values()] +
                      [zip_extra.assign(selling_div_code=zip_extra.territory.str[:6])[["jnj_id", "selling_div_code"]]]).drop_duplicates()
    n = len(pairs)
    z = rng.normal(0, 1, n)
    out, order = [], ["Q1'26", "Q2'26", "Q3'26"]
    zq = z.copy()
    for i, q in enumerate(order):
        zq = zq * 0.85 + rng.normal(0, 0.35, n) + 0.15 * z        # engagement drifts but persists
        f = finals[q]
        tgt = set(f[f.cp_tgt_flag == "TRUE"].jnj_id + "|" + f[f.cp_tgt_flag == "TRUE"].selling_div_code)
        was_t = (pairs.jnj_id + "|" + pairs.selling_div_code).isin(tgt).values
        calls = rng.poisson(np.exp(np.where(was_t, 1.3, 0.2) + 0.35 * zq))
        eng = 1 / (1 + np.exp(-(0.9 * zq + rng.normal(0, 0.35, n))))
        out.append(pd.DataFrame({"jnj_id": pairs.jnj_id.values, "selling_div_code": pairs.selling_div_code.values, "quarter": q,
                                 "calls": calls, "engagement_score": np.round(eng, 3),
                                 "was_target": np.where(was_t, "TRUE", "FALSE"), "_z": zq}))
    h = pd.concat(out, ignore_index=True)
    h = h.sort_values(["jnj_id", "selling_div_code", "quarter"])
    nxt = h.groupby(["jnj_id", "selling_div_code"])._z.shift(-1)
    p = 1 / (1 + np.exp(-(1.4 * nxt + 0.5 * (h.engagement_score - 0.5) - 0.3)))   # engagement only, no prescription data
    h["productive_next_quarter"] = np.where(nxt.isna(), np.nan, (rng.random(len(h)) < p.fillna(0)).astype(float))
    h["productive_next_quarter"] = h["productive_next_quarter"].astype("Int64")
    return h.drop(columns="_z").reset_index(drop=True)


def main():
    t0 = time.time()
    rng = np.random.default_rng(20250101)
    master = read("hcp_master")
    if "ta" not in master.columns:
        raise SystemExit("Run scripts/generate_data.py first (hcp_master needs the ta column).")
    cfg = json.load(open(os.path.join(ROOT, "data", "quarter_config.json")))
    products = {t: [";".join(p), p[0]] for t, p in cfg["products"].items()}
    cur = {t: read(t) for t in ("inp_cppa_srchb_univ", "iconnect_final_call_plan_out", "mstr_cust_terr_zip")}
    names = dict(zip(cur["iconnect_final_call_plan_out"].territory, cur["iconnect_final_call_plan_out"].territory_name))
    names.update(dict(zip(cur["inp_cppa_srchb_univ"].territory, cur["inp_cppa_srchb_univ"].territory_name)))
    pairs = list(zip(*[read("imm_derm_mapping")[c] for c in ("base_terr", "mirror_terr")]))
    shared = {n: read(n) for n in ("team_type", "spec_incl_excl", "jnj_affiliation", "caplyta_hcp_tier", "imm_derm_mapping", "under_capacity_terr")}
    aff = shared["jnj_affiliation"]
    kaiser = set(aff[aff.account_name.str.upper().str.contains("KAISER")].jnj_id)
    tiers = dict(zip(shared["caplyta_hcp_tier"].jnj_id, shared["caplyta_hcp_tier"].tier.astype(int)))
    itci_now = set(read("itci_jnj_exclusion").jnj_id)
    veeva_now = read("mstr_jcpm_employee_veeva")
    inp_keys = set(key(cur["inp_cppa_srchb_univ"]))
    zip_extra = cur["mstr_cust_terr_zip"][~key(cur["mstr_cust_terr_zip"]).isin(inp_keys)][["jnj_id", "territory"]]
    onc_terrs = sorted({t for t in cur["inp_cppa_srchb_univ"].territory if t.startswith("250-")})
    universes, finals, logs = {"Q3'26": cur["inp_cppa_srchb_univ"]}, {"Q3'26": cur["iconnect_final_call_plan_out"]}, []
    U = cur["inp_cppa_srchb_univ"]
    os.makedirs(HIST, exist_ok=True)
    for label, folder, seed, recover in QUARTERS:
        r = np.random.default_rng(seed)
        U = rewind(U, master, products, names, pairs, r, recover)
        itci = set(r.choice(sorted(itci_now), int(len(itci_now) * (0.85 if label == "Q2'26" else 0.7)), replace=False))
        ids = sorted(set(veeva_now.jnj_id) | set(master.jnj_id))
        miss = set(r.choice(ids, len(ids) // 300, replace=False))
        vdf = veeva_now[~veeva_now.jnj_id.isin(miss)]
        refs = {"spec": shared["spec_incl_excl"], "kaiser": kaiser, "itci": itci, "veeva": set(vdf.jnj_id), "veeva_df": vdf,
                "tiers": tiers, "vsap": set(r.choice(onc_terrs, 18, replace=False)), "pairs": pairs, "names": names,
                "zip_extra": zip_extra}
        tables, ref, log = pipeline(U, refs, r, label)
        write(os.path.join(HIST, folder), tables, ref, shared)
        universes[label], finals[label] = tables["inp_cppa_srchb_univ"][0], tables["iconnect_final_call_plan_out"][0]
        logs.append(log)
        print(f"{label}: {len(U):,} iConnect rows, {len(finals[label]):,} on the final output, {len(log):,} changes")
    h = engagement(universes, finals, zip_extra, rng)
    h.to_parquet(os.path.join(PQ, "hcp_engagement.parquet"), index=False)
    pd.concat(logs, ignore_index=True).to_csv(os.path.join(KEY, "history_audit_log.csv"), index=False)
    keep = len(set(key(universes["Q1'26"])) & set(key(universes["Q3'26"]))) / len(set(key(universes["Q3'26"])))
    print(f"Engagement history: {len(h):,} rows. Q3'26 records already present in Q1'26: {keep:.0%}. ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
