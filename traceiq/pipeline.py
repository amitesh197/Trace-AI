"""Pipeline structure and per-customer replays.

The real pipeline updates post_proc and iconnect_final_call_plan_out in place, so the state
*between* rules is not stored. These replays rebuild it for ONE customer at a time (every
rule except the under-capacity flag depends only on that customer's own rows), so a check
reads a few dozen rows instead of whole tables, whatever the table size.
"""
from functools import lru_cache

import pandas as pd

from .db import frame, query

KEY = ["selling_div_code", "territory", "jnj_id"]
NSS, NSR = {"106-NA", "106-NB"}, {"106-NR"}
BAD_STATUS = {"INACTV", "RETRD", "DEAD"}

TRACE_STAGES = [
    ("lnd", "iConnect landing (lnd_iconnect_call_plan_hcp / _account)"),
    ("stg", "Staging copy (stg_iconnect_call_plan_hcp / _account)"),
    ("inp_cppa_srchb_univ", "Input universe"),
    ("pre_proc_cppa_srchb_univ", "After alignment refresh"),
    ("proc_cppa_srchb_univ", "Processed universe"),
    ("post_proc_cppa_srchb_univ", "After forced ins/del and the 3 input rules"),
    ("mstr_cppa_srchb_univ", "Universe shown in the JCPM UI"),
    ("iconnect_cp_out", "Received after the JCPM window"),
    ("iconnect_final_call_plan_out", "Final iConnect output after the 6 output rules"),
]
SEGMENTS = {
    ("stg", "inp_cppa_srchb_univ"): ("UNIVERSE_BUILD", []),
    ("inp_cppa_srchb_univ", "pre_proc_cppa_srchb_univ"): ("ALIGNMENT_REFRESH", ["check_alignment_refresh"]),
    ("proc_cppa_srchb_univ", "post_proc_cppa_srchb_univ"): (
        "FORCED_AND_INPUT_RULES",
        ["check_forced_delete", "check_forced_insert", "check_customer_status", "check_specialty", "check_kaiser_affiliation"]),
    ("mstr_cppa_srchb_univ", "iconnect_cp_out"): ("JCPM_WINDOW", ["check_jcpm_changes"]),
    ("iconnect_cp_out", "iconnect_final_call_plan_out"): (
        "OUTPUT_RULES",
        ["check_itci_exclusion", "check_invalid_veeva", "check_caplyta_tier", "check_onc_vsap", "check_derm_mirroring"]),
}


def _one(table: str, jnj_id: str) -> pd.DataFrame:
    return frame(table, "jnj_id = ?", [jnj_id])


# ---------------------------------------------------------------- reference data (small, cached)
@lru_cache(maxsize=1)
def spec_rules() -> dict:
    sp = frame("spec_incl_excl")
    out = {}
    for team, g in sp.groupby("team_id"):
        out[team] = {"INCL": set(g[g.incl_excl == "INCL"].spec), "EXCL": set(g[g.incl_excl == "EXCL"].spec)}
    return out


@lru_cache(maxsize=1)
def vsap_territories() -> frozenset:
    return frozenset(frame("onc_vsap_q326").territory)


@lru_cache(maxsize=1)
def mirror_pairs() -> tuple:
    p = frame("imm_derm_mapping")
    return tuple(zip(p.base_terr, p.mirror_terr))


def specialty_drop(r: dict) -> tuple[bool, str]:
    if r.get("acct_typ") != "PROF":
        return False, "specialty rule applies to PROF only"
    rule = spec_rules().get(r["selling_div_code"])
    if not rule:
        return False, f"no specialty list for {r['selling_div_code']}"
    specs = {r["primary_spec"], r["secondary_spec"]}
    if rule["INCL"] and not (specs & rule["INCL"]):
        return True, f"neither {r['primary_spec']} nor {r['secondary_spec']} is in the INCL list {sorted(rule['INCL'])}"
    if rule["EXCL"] and (specs & rule["EXCL"]):
        return True, f"{sorted(specs & rule['EXCL'])} is in the EXCL list {sorted(rule['EXCL'])}"
    return False, "specialties pass the team's list"


def is_kaiser(jnj_id: str) -> bool:
    return bool(query("SELECT 1 FROM jib_aws.jnj_affiliation WHERE jnj_id = ? AND upper(account_name) LIKE '%KAISER%' LIMIT 1",
                      [jnj_id]))


def kaiser_names(jnj_id: str) -> list[str]:
    return [r["account_name"] for r in query("SELECT account_name FROM jib_aws.jnj_affiliation WHERE jnj_id = ?", [jnj_id])]


# ---------------------------------------------------------------- input replay (one customer)
@lru_cache(maxsize=2048)
def input_states(jnj_id: str) -> dict:
    """The customer's post_proc rows before each input step."""
    proc = _one("proc_cppa_srchb_univ", jnj_id)
    inp = _one("inp_cppa_srchb_univ", jnj_id)
    dels = _one("lnd_ce_forced_del", jnj_id)
    ins = _one("lnd_ce_forced_ins", jnj_id)
    post = _one("post_proc_cppa_srchb_univ", jnj_id)
    states = {"before_forced_delete": proc.copy()}
    del_pairs = set(zip(dels.jnj_id, dels.territory))
    df = proc[[(j, t) not in del_pairs for j, t in zip(proc.jnj_id, proc.territory)]].copy()
    states["before_forced_insert"] = df.copy()
    have = set(zip(df.jnj_id, df.territory))
    add_rows = []
    for j, t in zip(ins.jnj_id, ins.territory):
        if (j, t) not in have:
            row = post[(post.jnj_id == j) & (post.territory == t)]
            if len(row):
                add_rows.append(row.iloc[0].to_dict())
            elif len(inp):
                r = inp.iloc[0].to_dict()
                r.update(territory=t, selling_div_code=t[:6], cp_tgt_flag="TRUE")
                add_rows.append(r)
    if add_rows:
        df = pd.concat([df, pd.DataFrame(add_rows)], ignore_index=True)
    states["before_customer_status"] = df.copy()
    if len(df):
        df = df[~((df.acct_typ == "PROF") & (df.customer_status.isin(BAD_STATUS)))]
    states["before_specialty"] = df.copy()
    if len(df):
        df = df[[not specialty_drop(r)[0] for r in df.to_dict("records")]]
    states["before_kaiser"] = df.copy()
    if len(df) and is_kaiser(jnj_id):
        df = df[~((df.selling_div_code == "200-SI") & (df.acct_typ == "PROF"))]
    states["after_input_rules"] = df.copy()
    return states


# ---------------------------------------------------------------- output replay (one customer)
def caplyta_decisions(df: pd.DataFrame) -> dict:
    """Records dropped by the Caplyta tier rule -> reason, for the rows given (one customer's rows suffice)."""
    if df.empty:
        return {}
    ids = sorted(set(df.jnj_id))
    tiers = {r["jnj_id"]: r["tier"] for r in query(
        f"SELECT jnj_id, tier FROM jib_aws.caplyta_hcp_tier WHERE jnj_id IN ({','.join('?' * len(ids))})", ids)}
    tg = df[(df.acct_typ == "PROF") & (df.cp_tgt_flag == "TRUE")]
    common = set(tg[tg.selling_div_code.isin(NSS)].jnj_id) & set(tg[tg.selling_div_code.isin(NSR)].jnj_id)
    out = {}
    for r in tg[tg.jnj_id.isin(common)].to_dict("records"):
        t = tiers.get(r["jnj_id"])
        if not t:
            continue
        t = int(t)
        if t <= 3 and r["selling_div_code"] in NSR:
            out[(r["selling_div_code"], r["territory"], r["jnj_id"])] = f"tier {t} (1-3): NSR record dropped"
        if t >= 4 and r["selling_div_code"] in NSS:
            out[(r["selling_div_code"], r["territory"], r["jnj_id"])] = f"tier {t} (4-6): NSS record dropped"
    return out


def apply_output_rules(df: pd.DataFrame, itci: bool, has_veeva: bool) -> dict:
    """Run the six output rules in order on a customer's rows; returns the state before each rule."""
    states = {"before_itci": df.copy()}
    if itci and len(df):
        df = df[~((df.selling_div_code.isin(NSS | NSR)) & (df.acct_typ == "PROF"))]
    states["before_veeva"] = df.copy()
    if not has_veeva:
        df = df.iloc[0:0]
    states["before_caplyta"] = df.copy()
    drops = caplyta_decisions(df)
    if drops:
        df = df[[k not in drops for k in map(tuple, df[KEY].values.tolist())]]
    states["before_vsap"] = df.copy()
    if len(df):
        df = df[~df.territory.isin(vsap_territories())]
    states["before_mirroring"] = df.copy()
    for b, m in mirror_pairs():
        for a, c in ((b, m), (m, b)):
            in_a = df[df.territory == a]
            in_c = set(df[df.territory == c].jnj_id)
            add = in_a[~in_a.jnj_id.isin(in_c)].copy()
            if len(add):
                add["territory"] = c
                name = query("SELECT territory_name FROM jib_aws.iconnect_cp_out WHERE territory = ? LIMIT 1", [c])
                if name:
                    add["territory_name"] = name[0]["territory_name"]
                df = pd.concat([df, add], ignore_index=True)
    states["after_output_rules"] = df.copy()
    return states


@lru_cache(maxsize=2048)
def output_states(jnj_id: str) -> dict:
    cp = _one("iconnect_cp_out", jnj_id)
    itci = bool(query("SELECT 1 FROM jib_aws.itci_jnj_exclusion WHERE jnj_id = ? LIMIT 1", [jnj_id]))
    veeva = bool(query("SELECT 1 FROM jib_aws.mstr_jcpm_employee_veeva WHERE jnj_id = ? LIMIT 1", [jnj_id]))
    return apply_output_rules(cp, itci, veeva)


def present(df: pd.DataFrame, jnj_id: str, territory: str) -> dict | None:
    if df.empty:
        return None
    m = df[(df.jnj_id == jnj_id) & (df.territory == territory)]
    return m.iloc[0].to_dict() if len(m) else None


def clear_caches():
    for f in (input_states, output_states, spec_rules, vsap_territories, mirror_pairs):
        f.cache_clear()
