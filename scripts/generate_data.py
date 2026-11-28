"""TraceIQ synthetic data generator (Q3'26 CPPA / JCPM pipeline, production-like volume).

Builds every pipeline table at roughly 2.5 lakh rows (about 4,000 territories), runs the
documented rules over it so every downstream table is consistent, plants test scenarios,
and writes Parquet files sorted by territory (Parquet's min/max statistics act as the
territory index) plus a jnj_id -> territories lookup.

All data is fake. Pipeline columns are strings, as in the source system.

  python scripts/generate_data.py            # Parquet only (default)
  python scripts/generate_data.py --csv      # also write CSV and pipe-delimited TXT copies

Outputs
  data/parquet/<call plan table>/<team>.parquet   one file per team, sorted by territory then jnj_id
  data/parquet/<reference table>.parquet
  data/parquet/jnj_territory_index.parquet         jnj_id -> every territory it appears in
  data/parquet/hcp_master.parquet                  synthetic names for HCPs and accounts
  data/parquet/hcp_engagement.parquet              synthetic engagement history (rebuilt for Q1'26-Q3'26 by generate_history.py)
  data/parquet/history/<quarter>/...               Q1'26 and Q2'26 pipelines (scripts/generate_history.py, run at the end)
  data/parquet/jcpm_rep_roster.parquet, jcpm_daily_activity.parquet  reps and the day-by-day JCPM window log (generate_window.py)
  evals/answer_key/pipeline_audit_log.csv          every change and its rule (scoring only)
  evals/answer_key/test_cases.csv                  seeded questions with expected answers
  data/quarter_config.json
"""
import argparse
import itertools
import json
import os
import shutil
import time

import numpy as np
import pandas as pd

SEED = 2026
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, "data", "parquet")
KEY = os.path.join(ROOT, "evals", "answer_key")
rng = np.random.default_rng(SEED)

COLS = ["selling_div_code", "territory", "jnj_id", "cp_tgt_flag", "territory_name", "acct_typ",
        "customer_status", "primary_spec", "secondary_spec", "sales_direction"]
LND_COLS = [c for c in COLS if c != "acct_typ"]
CALL_PLAN_TABLES = ["lnd_iconnect_call_plan_hcp", "lnd_iconnect_call_plan_account", "stg_iconnect_call_plan_hcp",
                    "stg_iconnect_call_plan_account", "inp_cppa_srchb_univ", "pre_proc_cppa_srchb_univ",
                    "proc_cppa_srchb_univ", "post_proc_cppa_srchb_univ", "mstr_cppa_srchb_univ", "iconnect_cp_out",
                    "iconnect_final_call_plan_out"]

TEAMS = {
    "106-PI": "PA", "106-KS": "A", "106-TD": "PA", "106-PR": "PA", "106-KM": "A",
    "106-NA": "P", "106-NB": "P", "106-NR": "P",
    "200-SG": "PA", "200-RM": "PA", "200-SR": "PA", "200-SD": "P", "200-SB": "A",
    "200-P2": "PA", "200-SA": "PA", "200-BM": "PA", "200-DO": "PA", "200-DI": "P",
    "200-DS": "P", "200-SI": "PA", "200-GS": "PA",
    "250-SO": "PA", "250-SU": "PA", "250-OH": "PA", "250-OI": "PA", "250-PT": "PA",
    "250-OK": "P", "250-OL": "P", "250-RS": "PA", "250-PL": "PA", "250-AB": "A",
}
NOT_LIVE = {"106-PS": "PA"}
PRODUCTS = {
    "106-PI": ["INVEGA SUSTENNA", "INVEGA HAFYERA", "INVEGA TRINZA", "CAPLYTA"],
    "106-KM": ["IS_IT_IH", "SPRAVATO"], "106-KS": ["SPRAVATO"], "106-PS": ["SPRAVATO"], "106-TD": ["SPRAVATO"],
    "106-PR": ["INVEGA SUSTENNA", "INVEGA HAFYERA", "INVEGA TRINZA", "CAPLYTA", "SYMTUZA"],
    "106-NA": ["CAPLYTA"], "106-NB": ["CAPLYTA"], "106-NR": ["CAPLYTA"],
    "200-SG": ["TREMFYA"], "200-RM": ["TREMFYA PSA"], "200-SD": ["TREMFYA"], "200-SR": ["TREMFYA PSA"],
    "200-P2": ["TREMFYA"], "200-SA": ["TREMFYA"], "200-DO": ["ICOTYDE", "TREMFYA"], "200-DI": ["ICOTYDE"],
    "200-DS": ["ICOTYDE"], "200-SI": ["IMAAVY"], "200-GS": ["TREMFYA"],
    "200-SB": ["TREMFYA"], "200-BM": ["TREMFYA"],  # ASSUMPTION: portfolio not given in the document
    "250-SU": ["ERLEADA", "INLEXZO"], "250-SO": ["ERLEADA", "BALVERSA"], "250-OH": ["TECVAYLI", "DARZALEX"],
    "250-OI": ["TALVEY", "DARZALEX"], "250-PT": ["DARZALEX", "TECVAYLI", "TALVEY"], "250-OK": ["CARVYKTI"],
    "250-OL": ["RYBREVANT_LAZCLUZE"], "250-PL": ["RYBREVANT_LAZCLUZE"], "250-RS": ["ERLEADA", "INLEXZO"],
    "250-AB": ["TECVAYLI", "TALVEY"],
}
SPEC_POOL = {
    "106": (["PSY", "NP", "PA", "NEU", "IM", "FM", "PED"], [50, 15, 10, 10, 8, 5, 2]),
    "200": (["DER", "RHU", "GAS", "NP", "PA", "IM", "PED"], [35, 25, 20, 10, 5, 3, 2]),
    "250": (["ONC", "HEM", "URO", "NP", "PA", "DER", "PED"], [30, 25, 25, 10, 5, 3, 2]),
}
ACCT_SPECS = ["HOS", "CLN", "IDN", "GRP", "INF"]
SPEC_RULES = {
    "106-PI": ("INCL", ["PSY", "NP", "PA", "NEU"]), "106-PR": ("INCL", ["PSY", "NP", "PA", "NEU", "IM"]),
    "106-NA": ("EXCL", ["PED"]), "200-SD": ("INCL", ["DER", "NP", "PA"]),
    "200-SG": ("INCL", ["DER", "RHU", "NP", "PA"]), "200-DO": ("INCL", ["GAS", "DER", "NP", "PA"]),
    "250-SU": ("EXCL", ["PED", "DER"]), "250-OH": ("EXCL", ["PED"]),
}
CAPACITY = {"106-NA": 36, "200-DO": 44, "250-OK": 34}
NSS, NSR = ("106-NA", "106-NB"), ("106-NR",)
CITIES = ["New York", "Brooklyn", "Queens", "Boston", "Worcester", "Hartford", "Providence", "Philadelphia",
          "Pittsburgh", "Newark", "Jersey City", "Baltimore", "Richmond", "Norfolk", "Charlotte", "Raleigh",
          "Atlanta", "Savannah", "Miami", "Tampa", "Orlando", "Jacksonville", "Nashville", "Memphis", "Knoxville",
          "Louisville", "Lexington", "Cleveland", "Columbus", "Cincinnati", "Detroit", "Grand Rapids", "Chicago",
          "Naperville", "Milwaukee", "Madison", "Minneapolis", "St. Paul", "St. Louis", "Kansas City", "Omaha",
          "Des Moines", "Denver", "Colorado Springs", "Dallas", "Fort Worth", "Houston", "Austin", "San Antonio",
          "El Paso", "Oklahoma City", "Tulsa", "Little Rock", "Phoenix", "Tucson", "Las Vegas", "Reno",
          "Salt Lake City", "Albuquerque", "Los Angeles", "Long Beach", "San Diego", "San Jose", "San Francisco",
          "Oakland", "Sacramento", "Fresno", "Portland", "Seattle", "Tacoma", "Spokane", "Boise", "Anchorage",
          "Honolulu", "New Orleans", "Baton Rouge", "Birmingham", "Montgomery", "Jackson", "Buffalo", "Rochester",
          "Albany", "Syracuse", "Indianapolis", "Fort Wayne", "Charleston", "Columbia", "Wichita", "Lincoln",
          "Fargo", "Sioux Falls", "Billings", "Cheyenne", "Burlington", "Manchester", "Portland ME", "Wilmington",
          "Dover", "Annapolis", "Arlington"]
FIRST = ["James", "Mary", "Robert", "Patricia", "John", "Jennifer", "Michael", "Linda", "David", "Elizabeth", "William",
         "Barbara", "Richard", "Susan", "Joseph", "Jessica", "Thomas", "Sarah", "Christopher", "Karen", "Charles", "Lisa",
         "Daniel", "Nancy", "Matthew", "Betty", "Anthony", "Sandra", "Mark", "Margaret", "Donald", "Ashley", "Steven",
         "Kimberly", "Andrew", "Emily", "Paul", "Donna", "Joshua", "Michelle", "Kenneth", "Carol", "Kevin", "Amanda",
         "Brian", "Melissa", "George", "Deborah", "Timothy", "Stephanie", "Ronald", "Rebecca", "Jason", "Laura",
         "Edward", "Helen", "Jeffrey", "Sharon", "Ryan", "Cynthia", "Jacob", "Kathleen", "Gary", "Amy", "Nicholas",
         "Angela", "Eric", "Shirley", "Jonathan", "Anna", "Stephen", "Ruth", "Larry", "Brenda", "Justin", "Pamela",
         "Scott", "Nicole", "Brandon", "Katherine", "Benjamin", "Samantha", "Samuel", "Christine", "Raymond", "Emma",
         "Gregory", "Catherine", "Alexander", "Debra", "Patrick", "Rachel", "Frank", "Carolyn", "Jack", "Janet",
         "Priya", "Arjun", "Wei", "Mei", "Carlos", "Sofia", "Ahmed", "Fatima", "Hiroshi", "Yuki", "Olga", "Ivan",
         "Aisha", "Omar", "Elena", "Mateo", "Lucia", "Raj", "Ananya", "Kwame", "Amara", "Diego", "Valentina"]
LAST = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Rodriguez", "Martinez",
        "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee",
        "Perez", "Thompson", "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker", "Young",
        "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill", "Flores", "Green", "Adams", "Nelson", "Baker",
        "Hall", "Rivera", "Campbell", "Mitchell", "Carter", "Roberts", "Gomez", "Phillips", "Evans", "Turner", "Diaz",
        "Parker", "Cruz", "Edwards", "Collins", "Reyes", "Stewart", "Morris", "Morales", "Murphy", "Cook", "Rogers",
        "Gutierrez", "Ortiz", "Morgan", "Cooper", "Peterson", "Bailey", "Reed", "Kelly", "Howard", "Ramos", "Kim",
        "Cox", "Ward", "Richardson", "Watson", "Brooks", "Chavez", "Wood", "James", "Bennett", "Gray", "Mendoza",
        "Ruiz", "Hughes", "Price", "Alvarez", "Castillo", "Sanders", "Patel", "Myers", "Long", "Ross", "Foster",
        "Jimenez", "Shah", "Sharma", "Gupta", "Chen", "Wang", "Li", "Zhang", "Liu", "Tanaka", "Sato", "Ivanova",
        "Kowalski", "Novak", "Okafor", "Mensah", "Haddad", "Khan", "Silva", "Costa", "Rossi", "Bianchi", "Muller",
        "Schmidt", "Fischer", "Weber", "Becker", "Dubois", "Laurent", "Moreau", "Larsen", "Hansen", "Berg"]
ACCOUNT_KINDS = ["Medical Center", "Health System", "Clinic", "Specialty Group", "Infusion Center", "Hospital",
                 "Physicians Group", "Care Network"]
AFFIL_NAMES = ["Mercy General Hospital", "St. Luke's Medical Center", "Riverside Health Group", "Northwell Clinic",
               "Amitesh Health Partners", "Amitesh Kaise Clinic", "Lakeside Dermatology", "Summit Specialty Care",
               "Valley Rheumatology Associates", "Harbor Medical Group", "Pinecrest Oncology", "Cedar Ridge Clinic"]
KAISER_NAMES = ["KAISER PERMANENTE", "Kaiser Foundation Hospital", "Amite Kaiser Medical Office", "Amitesh kaiser Clinic"]
P_PER, A_PER = 60, 12
POOL = {"106": 25_000, "200": 55_000, "250": 40_000}
ACCT_POOL = 6_000


# ================================================================ helpers
class Ids:
    def __init__(self):
        self.used = set()

    def take(self, n, digits=8):
        out = []
        lo, hi = 10 ** (digits - 1), 10 ** digits
        while len(out) < n:
            cand = rng.integers(lo, hi, size=(n - len(out)) * 2)
            for c in map(str, cand):
                if c not in self.used:
                    self.used.add(c); out.append(c)
                    if len(out) == n:
                        break
        return out


IDS = Ids()
events = []


def log(stage, rule, action, df, detail):
    if len(df):
        e = df[["selling_div_code", "territory", "jnj_id", "acct_typ"]].copy()
        e.insert(0, "action", action); e.insert(0, "rule", rule); e.insert(0, "stage", stage)
        e["detail"] = detail if isinstance(detail, str) else list(detail)
        events.append(e)


def key(df):
    return df["jnj_id"] + "|" + df["territory"]


def ordered_subsets(items):
    out = []
    for k in range(1, len(items) + 1):
        for comb in itertools.permutations(items, k):
            out.append(";".join(comb))
    return out


SUBSETS = {t: ordered_subsets(p) for t, p in PRODUCTS.items()}


def sales_dirs(team, n):
    opts = SUBSETS[team]
    return [opts[i] for i in rng.integers(0, len(opts), n)]


# ================================================================ customers
t0 = time.time()
people = []
for ta, n in POOL.items():
    specs, w = SPEC_POOL[ta]
    p = np.array(w) / sum(w)
    people.append(pd.DataFrame({
        "jnj_id": IDS.take(n), "ta": ta, "acct_typ": "PROF",
        "customer_status": rng.choice(["ACTV", "INACTV", "RETRD", "DEAD"], n, p=[0.97, 0.012, 0.012, 0.006]),
        "primary_spec": rng.choice(specs, n, p=p), "secondary_spec": rng.choice(specs, n, p=p),
        "first_name": rng.choice(FIRST, n), "last_name": rng.choice(LAST, n)}))
    people.append(pd.DataFrame({
        "jnj_id": IDS.take(ACCT_POOL), "ta": ta, "acct_typ": "ACCT",
        "customer_status": rng.choice(["ACTV", "INACTV"], ACCT_POOL, p=[0.97, 0.03]),
        "primary_spec": rng.choice(ACCT_SPECS, ACCT_POOL), "secondary_spec": rng.choice(ACCT_SPECS, ACCT_POOL),
        "first_name": "", "last_name": rng.choice(LAST, ACCT_POOL) + " " + rng.choice(ACCOUNT_KINDS, ACCT_POOL)}))
cust = pd.concat(people, ignore_index=True).set_index("jnj_id", drop=False)
PLANTED = set()


def new_customer(ta, typ="PROF", status="ACTV", prim=None, sec=None, first=None, last=None):
    safe = {"106": ("PSY", "NP"), "200": ("DER", "NP"), "250": ("ONC", "NP")}[ta]
    cid = IDS.take(1)[0]
    cust.loc[cid] = {"jnj_id": cid, "ta": ta, "acct_typ": typ, "customer_status": status,
                     "primary_spec": prim or (safe[0] if typ == "PROF" else "HOS"),
                     "secondary_spec": sec or (safe[1] if typ == "PROF" else "CLN"),
                     "first_name": first or (rng.choice(FIRST) if typ == "PROF" else ""),
                     "last_name": last or (rng.choice(LAST) if typ == "PROF" else rng.choice(LAST) + " Clinic")}
    PLANTED.add(cid)
    return cid


# ================================================================ territories
terr_rows = []
used7 = IDS


def new_terr_number():
    return IDS.take(1, digits=7)[0]


for team in TEAMS:
    if team == "200-SD":
        continue
    n = int(rng.integers(118, 142))
    for i in range(n):
        city = CITIES[int(rng.integers(0, len(CITIES)))]
        terr_rows.append({"territory": f"{team}-{new_terr_number()}", "team": team, "city": city,
                          "territory_name": f"{city} {int(rng.integers(1, 40)):02d}"})
SD_PAIRS = []
while len(SD_PAIRS) < 66:
    n = str(rng.integers(10 ** 6, 10 ** 7))
    base, mirror = n[:5] + "0" + n[6], n[:5] + "8" + n[6]
    if base in IDS.used or mirror in IDS.used:
        continue
    IDS.used.update({base, mirror})
    city = CITIES[int(rng.integers(0, len(CITIES)))]
    name = f"{city} {int(rng.integers(1, 40)):02d}"
    for num in (base, mirror):
        terr_rows.append({"territory": f"200-SD-{num}", "team": "200-SD", "city": city, "territory_name": name})
    SD_PAIRS.append((f"200-SD-{base}", f"200-SD-{mirror}"))
TERR = pd.DataFrame(terr_rows).set_index("territory", drop=False)
T = {team: list(g.territory) for team, g in TERR.groupby("team", sort=False)}
for team in T:
    if team != "200-SD":
        T[team] = sorted(T[team], key=lambda x: x)  # stable order for planting


# ================================================================ iConnect universe
def rows(team, terrs, ids, tgt=None, sd=None):
    c = cust.loc[ids]
    n = len(ids)
    return pd.DataFrame({
        "selling_div_code": team, "territory": terrs, "jnj_id": list(ids),
        "cp_tgt_flag": tgt if tgt is not None else np.where(rng.random(n) < 0.7, "TRUE", "FALSE"),
        "territory_name": TERR.loc[terrs, "territory_name"].values if not isinstance(terrs, str) else TERR.loc[terrs, "territory_name"],
        "acct_typ": c.acct_typ.values, "customer_status": c.customer_status.values,
        "primary_spec": c.primary_spec.values, "secondary_spec": c.secondary_spec.values,
        "sales_direction": sd if sd is not None else sales_dirs(team, n)})


parts = []
pool_p = {ta: cust[(cust.ta == ta) & (cust.acct_typ == "PROF")].jnj_id.values for ta in POOL}
pool_a = {ta: cust[(cust.ta == ta) & (cust.acct_typ == "ACCT")].jnj_id.values for ta in POOL}
for team, types in TEAMS.items():
    ta = team[:3]
    if team == "200-SD":
        for b, m in SD_PAIRS:
            ids = rng.choice(pool_p[ta], P_PER, replace=False)
            r1 = rows(team, [b] * P_PER, ids)
            r2 = r1.copy(); r2["territory"] = m
            parts += [r1, r2]
        continue
    terrs = T[team]
    if "P" in types:
        ids = rng.choice(pool_p[ta], len(terrs) * P_PER, replace=False)
        parts.append(rows(team, np.repeat(terrs, P_PER), ids))
    if "A" in types:
        ids = rng.choice(pool_a[ta], len(terrs) * A_PER, replace=len(terrs) * A_PER > len(pool_a[ta]))
        df = rows(team, np.repeat(terrs, A_PER), ids)
        parts.append(df.drop_duplicates(["selling_div_code", "jnj_id"]))
U = pd.concat(parts, ignore_index=True)

# ---------------------------------------------------------------- planted scenarios
P = {}
plant_rows = []


def plant(name, team, terr, cid, tgt="TRUE", sd=None, add=True):
    if add:
        plant_rows.append(rows(team, [terr], [cid], tgt=[tgt], sd=[sd] if sd else None))
    P[name] = {"team": team, "territory": terr, "jnj_id": cid, "acct_typ": cust.loc[cid, "acct_typ"]}
    return cid


plant("alignment_drop", "106-TD", T["106-TD"][0], new_customer("106"))
plant("forced_delete", "200-RM", T["200-RM"][1], new_customer("200"))
fi = new_customer("250")
plant("forced_insert_source", "250-OI", T["250-OI"][0], fi)
P["forced_insert"] = {"team": "250-OH", "territory": T["250-OH"][2], "jnj_id": fi, "acct_typ": "PROF"}
plant("status_drop", "200-SA", T["200-SA"][0], new_customer("200", status="RETRD"))
plant("inactive_account_kept", "250-RS", T["250-RS"][1], new_customer("250", typ="ACCT", status="INACTV"))
plant("spec_incl_drop", "106-PI", T["106-PI"][2], new_customer("106", prim="FM", sec="IM"))
plant("spec_excl_drop", "250-SU", T["250-SU"][0], new_customer("250", prim="ONC", sec="PED"))
plant("kaiser_drop", "200-SI", T["200-SI"][1], new_customer("200"))
plant("kaiser_other_team_kept", "200-SG", T["200-SG"][3], new_customer("200"))
plant("rep_drop", "200-SG", T["200-SG"][0], new_customer("200"))
ra = new_customer("106")
plant("rep_add_source", "106-PR", T["106-PR"][0], ra)
P["rep_add"] = {"team": "106-PR", "territory": T["106-PR"][3], "jnj_id": ra, "acct_typ": "PROF"}
P["rep_add_no_veeva"] = {"team": "200-GS", "territory": T["200-GS"][1], "jnj_id": new_customer("200"), "acct_typ": "PROF"}
plant("target_flip", "250-SU", T["250-SU"][2], new_customer("250"))
plant("sales_dir_change", "106-PI", T["106-PI"][1], new_customer("106"), sd="INVEGA SUSTENNA")
# the ITCI-dropped HCP has a unique name for the "find by name" test
plant("itci_drop", "106-NA", T["106-NA"][0], new_customer("106", first="Evelyn", last="Marchetti"))
itci_pi = plant("itci_other_team_kept", "106-PI", T["106-PI"][0], new_customer("106"))
plant("veeva_drop", "200-GS", T["200-GS"][0], new_customer("200"))
t2 = new_customer("106", first="Henrik", last="Valdorsson")
plant("tier_low_nss", "106-NA", T["106-NA"][1], t2); plant("tier_low_nsr", "106-NR", T["106-NR"][1], t2)
t5 = new_customer("106")
plant("tier_high_nss", "106-NB", T["106-NB"][2], t5); plant("tier_high_nsr", "106-NR", T["106-NR"][2], t5)
tn = new_customer("106")
plant("tier_nontarget_nss", "106-NA", T["106-NA"][2], tn); plant("tier_nontarget_nsr", "106-NR", T["106-NR"][3], tn, tgt="FALSE")
VSAP_TERRS = [T["250-SO"][3], T["250-PT"][1]] + list(rng.choice(
    [t for team in ("250-SO", "250-SU", "250-OH", "250-OI", "250-PT", "250-RS", "250-PL", "250-OL", "250-AB", "250-OK")
     for t in T[team][6:]], 16, replace=False))
plant("vsap_removed", "250-SO", VSAP_TERRS[0], new_customer("250"))
base0, mirror0 = SD_PAIRS[0]
plant("mirror_add", "200-SD", base0, new_customer("200"))
P["mirror_add_target"] = {"team": "200-SD", "territory": mirror0, "jnj_id": P["mirror_add"]["jnj_id"], "acct_typ": "PROF"}
plant("clean_target", "250-PL", T["250-PL"][2], new_customer("250"))
P["missing_from_universe"] = {"team": "250-SU", "territory": T["250-SU"][1], "jnj_id": new_customer("250"), "acct_typ": "PROF"}
# two HCPs with the same name in one team: a vague name question must ask which one
d1 = new_customer("106", first="Daniel", last="Okonkwo-Reyes")
d2 = new_customer("106", first="Daniel", last="Okonkwo-Reyes")
plant("same_name_1", "106-PR", T["106-PR"][5], d1); plant("same_name_2", "106-PR", T["106-PR"][6], d2)

# under-capacity territories built entirely from dedicated customers
UC_PLANT = {"106-NA": (T["106-NA"][3], 35), "200-DO": (T["200-DO"][0], 43), "250-OK": (T["250-OK"][0], 33)}
PROTECTED_TERRS = set()
for team, (terr, n_tgt) in UC_PLANT.items():
    U = U[U.territory != terr]
    ta = team[:3]
    ids = [new_customer(ta) for _ in range(n_tgt + 15)]
    tg = ["TRUE"] * n_tgt + ["FALSE"] * 15
    plant_rows.append(rows(team, [terr] * len(ids), ids, tgt=tg))
    P[f"under_capacity_{team}"] = {"team": team, "territory": terr, "jnj_id": "", "acct_typ": "PROF",
                                    "targets": n_tgt, "capacity": CAPACITY[team]}
    PROTECTED_TERRS.add(terr)
U = pd.concat([U] + plant_rows, ignore_index=True)


def protected(df):
    return df.jnj_id.isin(PLANTED) | df.territory.isin(PROTECTED_TERRS)


# ================================================================ INPUT PROCESSING
lnd_hcp = U[U.acct_typ == "PROF"][LND_COLS].copy()
lnd_acct = U[U.acct_typ == "ACCT"][LND_COLS].copy()
inp = pd.concat([lnd_hcp.assign(acct_typ="PROF"), lnd_acct.assign(acct_typ="ACCT")], ignore_index=True)[COLS]

# alignment refresh
inp_keys = key(inp)
drop_mask = (rng.random(len(inp)) < 0.01) & ~protected(inp).values
drop_mask |= ((inp.jnj_id == P["alignment_drop"]["jnj_id"]) & (inp.territory == P["alignment_drop"]["territory"])).values
valid = set(inp_keys[~drop_mask])
valid.add(f"{P['forced_insert']['jnj_id']}|{P['forced_insert']['territory']}")
# aligned customers that iConnect did not send (recommendation candidates)
extra = []
in_team = set(U.jnj_id + "|" + U.selling_div_code)
for team, types in TEAMS.items():
    if "P" not in types:
        continue
    ta = team[:3]
    for terr in T[team]:
        if terr in PROTECTED_TERRS:
            continue
        for cid in rng.choice(pool_p[ta], 12, replace=False):
            if f"{cid}|{team}" not in in_team:
                extra.append((cid, terr))
for cid, terr in extra:
    valid.add(f"{cid}|{terr}")
zip_df = pd.DataFrame(sorted(valid), columns=["k"])
zip_df[["jnj_id", "territory"]] = zip_df.k.str.split("|", expand=True)
zip_df = zip_df[["jnj_id", "territory"]].sort_values(["territory", "jnj_id"])
log("INPUT", "ALIGNMENT_REFRESH", "DROP", inp[drop_mask], "cust-terr not in mstr_cust_terr_zip for the quarter")
pre_proc = inp[~drop_mask].copy()
proc = pre_proc.copy()

# forced inserts / deletes
fd = [(P["forced_delete"]["jnj_id"], P["forced_delete"]["territory"])]
cand = proc[~protected(proc)]
for _, r in cand.sample(40, random_state=SEED).iterrows():
    fd.append((r.jnj_id, r.territory))
fi_list = [(P["forced_insert"]["jnj_id"], P["forced_insert"]["territory"])]
prof_rows = proc[(proc.acct_typ == "PROF") & ~protected(proc)]
team_of = proc.groupby("jnj_id").selling_div_code.agg(set).to_dict()
for _, r in prof_rows.sample(60, random_state=SEED + 1).iterrows():
    teams_ta = [t for t in TEAMS if t[:3] == r.selling_div_code[:3] and "P" in TEAMS[t] and t != "200-SD"
                and t not in team_of.get(r.jnj_id, set())]
    if teams_ta:
        team = teams_ta[int(rng.integers(0, len(teams_ta)))]
        terr = T[team][int(rng.integers(8, len(T[team])))]
        if terr not in PROTECTED_TERRS:
            fi_list.append((r.jnj_id, terr)); valid.add(f"{r.jnj_id}|{terr}")
        if len(fi_list) >= 21:
            break
forced_del = pd.DataFrame(fd, columns=["jnj_id", "territory"]).drop_duplicates()
forced_ins = pd.DataFrame(fi_list, columns=["jnj_id", "territory"]).drop_duplicates()
del_keys = set(key(forced_del))
pk = key(proc)
log("INPUT", "FORCED_DELETE", "DROP", proc[pk.isin(del_keys)], "listed in lnd_ce_forced_del")
post = proc[~pk.isin(del_keys)].copy()
have = set(key(post))
ins_rows = []
for cid, terr in fi_list:
    if f"{cid}|{terr}" in have:
        continue
    team = terr[:6]
    ins_rows.append(rows(team, [terr], [cid], tgt=["TRUE"], sd=[";".join(PRODUCTS[team])]))
ins_df = pd.concat(ins_rows, ignore_index=True)[COLS]
log("INPUT", "FORCED_INSERT", "ADD", ins_df, "listed in lnd_ce_forced_ins")
post = pd.concat([post, ins_df], ignore_index=True)

# rule 1: customer status (PROF only)
m = (post.acct_typ == "PROF") & post.customer_status.isin(["INACTV", "RETRD", "DEAD"])
log("INPUT", "CUSTOMER_STATUS", "DROP", post[m], "PROF with customer_status " + post[m].customer_status)
post = post[~m]

# rule 2: specialty include / exclude (PROF only)
spec_rows = [{"team_id": t, "spec": s, "incl_excl": ie} for t, (ie, specs) in SPEC_RULES.items() for s in specs]
drop = pd.Series(False, index=post.index)
for team, (ie, specs) in SPEC_RULES.items():
    tm = (post.selling_div_code == team) & (post.acct_typ == "PROF")
    hit = post.primary_spec.isin(specs) | post.secondary_spec.isin(specs)
    rule_drop = tm & (~hit if ie == "INCL" else hit)
    log("INPUT", f"SPEC_{ie}", "DROP", post[rule_drop], f"specialty rule {ie} {specs}")
    drop |= rule_drop
post = post[~drop]

# rule 3: 200-SI Kaiser affiliation
prof_ids = cust[cust.acct_typ == "PROF"].jnj_id.values
n_aff = rng.choice([0, 1, 1, 2], len(prof_ids))
aff = pd.DataFrame({"jnj_id": np.repeat(prof_ids, n_aff)})
aff["account_name"] = rng.choice(AFFIL_NAMES, len(aff))
si_ids = post[(post.selling_div_code == "200-SI") & (post.acct_typ == "PROF") & ~protected(post)].jnj_id.unique()
k_ids = rng.choice(si_ids, max(1, len(si_ids) // 100), replace=False)
aff = pd.concat([aff, pd.DataFrame({"jnj_id": k_ids, "account_name": rng.choice(KAISER_NAMES, len(k_ids))}),
                 pd.DataFrame([{"jnj_id": P["kaiser_drop"]["jnj_id"], "account_name": "KAISER PERMANENTE"},
                               {"jnj_id": P["kaiser_other_team_kept"]["jnj_id"], "account_name": "Kaiser Foundation Hospital"}])],
                ignore_index=True)
kaiser = set(aff[aff.account_name.str.upper().str.contains("KAISER")].jnj_id)
m = (post.selling_div_code == "200-SI") & (post.acct_typ == "PROF") & post.jnj_id.isin(kaiser)
log("INPUT", "KAISER_AFFILIATION", "DROP", post[m], "200-SI HCP affiliated with an account whose name contains KAISER")
post = post[~m]
mstr = post.copy()

# ================================================================ JCPM REFINEMENT WINDOW
cp = mstr.copy().reset_index(drop=True)


def find(df, team, terr, cid):
    return df.index[(df.selling_div_code == team) & (df.territory == terr) & (df.jnj_id == cid)]


i = find(cp, "200-SG", P["rep_drop"]["territory"], P["rep_drop"]["jnj_id"])
log("JCPM", "REP_DROP", "DROP", cp.loc[i], "rep dropped the customer in the JCPM window"); cp = cp.drop(i)
i = find(cp, "250-SU", P["target_flip"]["territory"], P["target_flip"]["jnj_id"])
cp.loc[i, "cp_tgt_flag"] = "FALSE"; log("JCPM", "REP_TARGET_CHANGE", "UPDATE", cp.loc[i], "rep changed target flag TRUE -> FALSE")
i = find(cp, "106-PI", P["sales_dir_change"]["territory"], P["sales_dir_change"]["jnj_id"])
cp.loc[i, "sales_direction"] = "INVEGA SUSTENNA;CAPLYTA"
log("JCPM", "SALES_DIRECTION_CHANGE", "UPDATE", cp.loc[i], "INVEGA SUSTENNA -> INVEGA SUSTENNA;CAPLYTA")
adds = [rows(P["rep_add"]["team"], [P["rep_add"]["territory"]], [P["rep_add"]["jnj_id"]], tgt=["TRUE"], sd=["CAPLYTA"]),
        rows(P["rep_add_no_veeva"]["team"], [P["rep_add_no_veeva"]["territory"]], [P["rep_add_no_veeva"]["jnj_id"]],
             tgt=["TRUE"], sd=["TREMFYA"])]
free = ~protected(cp)
u = rng.random(len(cp))
d = free & (u < 0.02)
log("JCPM", "REP_DROP", "DROP", cp[d], "rep dropped the customer in the JCPM window")
flip = free & (u >= 0.02) & (u < 0.04)
old = cp.loc[flip, "cp_tgt_flag"]
cp.loc[flip, "cp_tgt_flag"] = np.where(old == "TRUE", "FALSE", "TRUE")
log("JCPM", "REP_TARGET_CHANGE", "UPDATE", cp[flip], "rep changed target flag " + old + " -> " + cp.loc[flip, "cp_tgt_flag"])
multi = cp.selling_div_code.map(lambda t: len(PRODUCTS[t]) > 1)
sdm = free & multi & (u >= 0.04) & (u < 0.06)
olds = cp.loc[sdm, "sales_direction"].copy()
cp.loc[sdm, "sales_direction"] = [sales_dirs(t, 1)[0] for t in cp.loc[sdm, "selling_div_code"]]
changed = sdm.copy(); changed[sdm] = (olds.values != cp.loc[sdm, "sales_direction"].values)
log("JCPM", "SALES_DIRECTION_CHANGE", "UPDATE", cp[changed], olds[changed[sdm].values] + " -> " + cp.loc[changed, "sales_direction"])
cp = cp[~d]
in_cp_team = set(cp.jnj_id + "|" + cp.selling_div_code)
active = cust[(cust.acct_typ == "PROF") & (cust.customer_status == "ACTV") & ~cust.jnj_id.isin(PLANTED)]
add_terr = [t for t in TERR.territory if TEAMS[t[:6]].find("P") >= 0 and t not in PROTECTED_TERRS and t[:6] != "200-SD"]
for terr in rng.choice(add_terr, 1500, replace=True):
    team = terr[:6]
    cid = active[active.ta == team[:3]].jnj_id.values[int(rng.integers(0, (active.ta == team[:3]).sum()))]
    if f"{cid}|{team}" in in_cp_team:
        continue
    in_cp_team.add(f"{cid}|{team}")
    adds.append(rows(team, [terr], [cid], tgt=["TRUE"]))
add_df = pd.concat(adds, ignore_index=True)[COLS]
log("JCPM", "REP_ADD", "ADD", add_df, "rep added the customer to the territory in the JCPM window")
cp = pd.concat([cp, add_df], ignore_index=True)

# ================================================================ OUTPUT PROCESSING
final = cp.copy()
ns_ids = final[final.selling_div_code.isin(NSS + NSR) & (final.acct_typ == "PROF")].jnj_id.unique()
itci = {P["itci_drop"]["jnj_id"], itci_pi} | set(rng.choice([i for i in ns_ids if i not in PLANTED], 150, replace=False))
m = final.selling_div_code.isin(NSS + NSR) & (final.acct_typ == "PROF") & final.jnj_id.isin(itci)
log("OUTPUT", "ITCI_EXCLUSION", "DROP", final[m], "jnj_id on itci_jnj_exclusion list (106-NA/NB/NR PROF)")
final = final[~m]

all_ids = sorted(cust.jnj_id)
no_veeva = {P["veeva_drop"]["jnj_id"], P["rep_add_no_veeva"]["jnj_id"]}
fin_ids = [i for i in sorted(final.jnj_id.unique()) if i not in PLANTED]
no_veeva |= set(rng.choice(fin_ids, len(fin_ids) // 300, replace=False))
letters = np.array(list("ABCDEFGHJKLMNPQRSTUVWXYZ"))
vids, seen = [], set()
for _ in all_ids:
    while True:
        v = "".join(rng.choice(letters, 3)) + str(int(rng.integers(100, 1000)))
        if v not in seen:
            seen.add(v); vids.append(v); break
veeva = pd.DataFrame({"jnj_id": all_ids, "veeva_id": vids})
veeva = veeva[~veeva.jnj_id.isin(no_veeva)]
m = ~final.jnj_id.isin(set(veeva.jnj_id))
log("OUTPUT", "INVALID_VEEVA", "DROP", final[m], "jnj_id not in mstr_jcpm_employee_veeva")
final = final[~m]

tiers = pd.DataFrame({"jnj_id": sorted(ns_ids)})
tiers["tier"] = rng.integers(1, 7, len(tiers)).astype(str)
tiers = pd.concat([tiers[~tiers.jnj_id.isin([t2, t5, tn])],
                   pd.DataFrame({"jnj_id": [t2, t5, tn], "tier": ["2", "5", "2"]})]).sort_values("jnj_id")
tier_map = dict(zip(tiers.jnj_id, tiers.tier.astype(int)))
tg = final[(final.acct_typ == "PROF") & (final.cp_tgt_flag == "TRUE")]
common = set(tg[tg.selling_div_code.isin(NSS)].jnj_id) & set(tg[tg.selling_div_code.isin(NSR)].jnj_id)
t = final.jnj_id.map(tier_map)
base = final.jnj_id.isin(common) & (final.acct_typ == "PROF") & (final.cp_tgt_flag == "TRUE") & t.notna()
m_nsr = base & final.selling_div_code.isin(NSR) & (t <= 3)
m_nss = base & final.selling_div_code.isin(NSS) & (t >= 4)
log("OUTPUT", "CAPLYTA_HCP_TIER", "DROP", final[m_nsr], "target in both NSS and NSR, tier 1-3: NSR record dropped")
log("OUTPUT", "CAPLYTA_HCP_TIER", "DROP", final[m_nss], "target in both NSS and NSR, tier 4-6: NSS record dropped")
final = final[~(m_nsr | m_nss)]

m = final.territory.isin(VSAP_TERRS)
log("OUTPUT", "ONC_VSAP_REMOVAL", "DROP", final[m], "territory listed in onc_vsap_q326")
final = final[~m]

added = []
by_terr = {k: set(g.jnj_id) for k, g in final[final.selling_div_code == "200-SD"].groupby("territory")}
sd_rows = final[final.selling_div_code == "200-SD"]
for b, mm in SD_PAIRS:
    for a, c in ((b, mm), (mm, b)):
        in_a = sd_rows[sd_rows.territory == a]
        missing = in_a[~in_a.jnj_id.isin(by_terr.get(c, set()))].copy()
        if len(missing):
            missing["territory"] = c
            missing["territory_name"] = TERR.loc[c, "territory_name"]
            added.append(missing)
            by_terr.setdefault(c, set()).update(missing.jnj_id)
            sd_rows = pd.concat([sd_rows, missing])
if added:
    add_m = pd.concat(added, ignore_index=True)
    log("OUTPUT", "IMM_DERM_MIRRORING", "ADD", add_m, "present in one territory of a base/mirror pair but not the other")
    final = pd.concat([final, add_m], ignore_index=True)

cap_flags = []
for team, cap in CAPACITY.items():
    counts = final[(final.selling_div_code == team) & (final.cp_tgt_flag == "TRUE")].groupby("territory").jnj_id.nunique()
    counts = counts.reindex(T[team], fill_value=0)
    for terr, n in counts[counts < cap].items():
        cap_flags.append({"selling_div_code": team, "territory": terr, "jnj_id": "", "acct_typ": "PROF",
                          "detail": f"{n} distinct targets, below capacity {cap} (highlight in mail, no add/drop)"})
if cap_flags:
    cf = pd.DataFrame(cap_flags)
    e = cf[["selling_div_code", "territory", "jnj_id", "acct_typ"]].copy()
    e.insert(0, "action", "FLAG"); e.insert(0, "rule", "UNDER_CAPACITY"); e.insert(0, "stage", "OUTPUT")
    e["detail"] = cf.detail
    events.append(e)

# ================================================================ reference and new tables
team_type = []
for team, types in {**TEAMS, **NOT_LIVE}.items():
    live = "YES" if team in TEAMS else "NO"
    if "P" in types:
        team_type.append({"team_id": team, "acct_typ": "P", "customer_type": "PROF", "going_live": live})
    if "A" in types:
        team_type.append({"team_id": team, "acct_typ": "B", "customer_type": "ACCT", "going_live": live})
first_terr = U.drop_duplicates("jnj_id").set_index("jnj_id").territory
c = cust.reset_index(drop=True).copy()
c["city"] = c.jnj_id.map(first_terr).map(TERR.city).fillna("")
c["full_name"] = np.where(c.acct_typ == "PROF", "Dr. " + c.first_name + " " + c.last_name, c.last_name)
hcp_master = c[["jnj_id", "acct_typ", "first_name", "last_name", "full_name", "city", "primary_spec", "secondary_spec",
                "customer_status", "ta"]].sort_values("jnj_id")

# synthetic engagement history (recommendations): Q2'26 with outcome, Q3'26 for scoring next quarter
prof_pairs = pd.concat([U[U.acct_typ == "PROF"][["jnj_id", "selling_div_code", "territory"]],
                        pd.DataFrame(extra, columns=["jnj_id", "territory"]).assign(selling_div_code=lambda d: d.territory.str[:6])])
prof_pairs = prof_pairs.drop_duplicates(["jnj_id", "selling_div_code"])
n = len(prof_pairs)
z = rng.normal(0, 1, n)
spec = prof_pairs.jnj_id.map(cust.primary_spec)
z = z + np.where(spec.isin(["PSY", "DER", "ONC"]), 0.3, 0.0)
tgt_now = set(mstr[mstr.cp_tgt_flag == "TRUE"].jnj_id + "|" + mstr[mstr.cp_tgt_flag == "TRUE"].selling_div_code)
was_t = (prof_pairs.jnj_id + "|" + prof_pairs.selling_div_code).isin(tgt_now).values
hist = []
for q, (qname, drift) in enumerate((("Q2'26", 0.25), ("Q3'26", 0.15))):
    zq = z + rng.normal(0, drift, n)
    wt = was_t if q == 1 else (rng.random(n) < 1 / (1 + np.exp(-(zq + 0.6))))
    calls = rng.poisson(np.exp(np.where(wt, 1.3, 0.2) + 0.35 * zq))
    eng = 1 / (1 + np.exp(-(0.9 * zq + rng.normal(0, 0.35, n))))
    h = pd.DataFrame({"jnj_id": prof_pairs.jnj_id.values, "selling_div_code": prof_pairs.selling_div_code.values,
                      "quarter": qname, "calls": calls, "engagement_score": np.round(eng, 3),
                      "was_target": np.where(wt, "TRUE", "FALSE")})
    if q == 0:
        p = 1 / (1 + np.exp(-(1.1 * z + 0.8 * (eng - 0.5) - 0.4)))
        h["productive_next_quarter"] = (rng.random(n) < p).astype(int)
    else:
        h["productive_next_quarter"] = pd.NA
    hist.append(h)
engagement = pd.concat(hist, ignore_index=True)

# ================================================================ write
for d in (PQ, KEY):
    os.makedirs(d, exist_ok=True)
if os.path.isdir(PQ):
    shutil.rmtree(PQ)
os.makedirs(PQ)


def sort_terr(df):
    return df.sort_values(["territory", "jnj_id"], kind="stable").reset_index(drop=True)


def write_team_table(name, df, cols):
    folder = os.path.join(PQ, name)
    os.makedirs(folder)
    df = df[cols].astype(str)
    for team, g in df.groupby("selling_div_code"):
        sort_terr(g).to_parquet(os.path.join(folder, f"{team}.parquet"), index=False, row_group_size=4000)


tables = {
    "lnd_iconnect_call_plan_hcp": (lnd_hcp, LND_COLS), "lnd_iconnect_call_plan_account": (lnd_acct, LND_COLS),
    "stg_iconnect_call_plan_hcp": (lnd_hcp, LND_COLS), "stg_iconnect_call_plan_account": (lnd_acct, LND_COLS),
    "inp_cppa_srchb_univ": (inp, COLS), "pre_proc_cppa_srchb_univ": (pre_proc, COLS), "proc_cppa_srchb_univ": (proc, COLS),
    "post_proc_cppa_srchb_univ": (mstr, COLS), "mstr_cppa_srchb_univ": (mstr, COLS), "iconnect_cp_out": (cp, COLS),
    "iconnect_final_call_plan_out": (final, COLS),
}
for name, (df, cols) in tables.items():
    write_team_table(name, df, cols)
ref = {
    "team_type": pd.DataFrame(team_type), "mstr_cust_terr_zip": zip_df,
    "lnd_ce_forced_ins": forced_ins, "lnd_ce_forced_del": forced_del, "spec_incl_excl": pd.DataFrame(spec_rows),
    "jnj_affiliation": aff.sort_values("jnj_id"), "itci_jnj_exclusion": pd.DataFrame({"jnj_id": sorted(itci)}),
    "mstr_jcpm_employee_veeva": veeva, "caplyta_hcp_tier": tiers, "onc_vsap_q326": pd.DataFrame({"territory": VSAP_TERRS}),
    "imm_derm_mapping": pd.DataFrame(SD_PAIRS, columns=["base_terr", "mirror_terr"]),
    "under_capacity_terr": pd.DataFrame([{"team": t, "capacity": str(c)} for t, c in CAPACITY.items()]),
}
for name, df in ref.items():
    df.astype(str).to_parquet(os.path.join(PQ, f"{name}.parquet"), index=False)
idx = pd.concat([df[["jnj_id", "territory", "selling_div_code"]] for df, _ in tables.values()]).drop_duplicates()
idx.sort_values(["jnj_id", "territory"]).to_parquet(os.path.join(PQ, "jnj_territory_index.parquet"), index=False)
hcp_master.astype(str).to_parquet(os.path.join(PQ, "hcp_master.parquet"), index=False)
engagement.to_parquet(os.path.join(PQ, "hcp_engagement.parquet"), index=False)

audit = pd.concat(events, ignore_index=True)
audit.to_csv(os.path.join(KEY, "pipeline_audit_log.csv"), index=False)


def tc(q, s, stage, rule, outcome, **extra_fields):
    p = P[s]
    return {"case_id": "", "question": q.format(j=p["jnj_id"] or "-", t=p["territory"]), "jnj_id": p["jnj_id"],
            "selling_div_code": p["team"], "territory": p["territory"], "expected_stage": stage, "expected_rule": rule,
            "expected_outcome": outcome, **extra_fields}


cases = [
    tc("Why is {j} not in {t} in the JCPM UI?", "alignment_drop", "INPUT", "ALIGNMENT_REFRESH", "Dropped: cust-terr not valid in mstr_cust_terr_zip"),
    tc("Why was {j} removed from {t}?", "forced_delete", "INPUT", "FORCED_DELETE", "Dropped: listed in lnd_ce_forced_del"),
    tc("Why is {j} in {t} when iConnect never sent it?", "forced_insert", "INPUT", "FORCED_INSERT", "Added: listed in lnd_ce_forced_ins"),
    tc("Why was {j} dropped from {t}?", "status_drop", "INPUT", "CUSTOMER_STATUS", "Dropped: PROF with customer_status RETRD"),
    tc("Why is inactive account {j} still in {t}?", "inactive_account_kept", "NONE", "CUSTOMER_STATUS", "Kept: status rule applies to PROF only"),
    tc("Why was {j} dropped from {t}?", "spec_incl_drop", "INPUT", "SPEC_INCL", "Dropped: FM/IM not in 106-PI INCL list"),
    tc("Why was {j} dropped from {t}?", "spec_excl_drop", "INPUT", "SPEC_EXCL", "Dropped: secondary spec PED in 250-SU EXCL list"),
    tc("Why was {j} dropped from {t}?", "kaiser_drop", "INPUT", "KAISER_AFFILIATION", "Dropped: 200-SI HCP affiliated with KAISER PERMANENTE"),
    tc("{j} is affiliated with Kaiser. Why is it still in {t}?", "kaiser_other_team_kept", "NONE", "KAISER_AFFILIATION", "Kept: Kaiser rule applies to 200-SI only"),
    tc("Why is {j} missing from the final plan for {t}?", "rep_drop", "JCPM", "REP_DROP", "Dropped by the rep in the JCPM window"),
    tc("Why is {j} now in {t}?", "rep_add", "JCPM", "REP_ADD", "Added by the rep in the JCPM window"),
    tc("The rep added {j} to {t}. Why is it not in the final plan?", "rep_add_no_veeva", "OUTPUT", "INVALID_VEEVA", "Added by rep, then dropped: no valid Veeva ID"),
    tc("Why is {j} a non-target in {t}?", "target_flip", "JCPM", "REP_TARGET_CHANGE", "Rep changed target flag TRUE -> FALSE"),
    tc("Why did the sales direction for {j} in {t} change?", "sales_dir_change", "JCPM", "SALES_DIRECTION_CHANGE", "Rep changed INVEGA SUSTENNA -> INVEGA SUSTENNA;CAPLYTA"),
    tc("Why was {j} dropped from {t}?", "itci_drop", "OUTPUT", "ITCI_EXCLUSION", "Dropped: on ITCI exclusion list"),
    tc("{j} is on the ITCI list. Why is it still in {t}?", "itci_other_team_kept", "NONE", "ITCI_EXCLUSION", "Kept: ITCI exclusion applies to 106-NA/NB/NR only"),
    tc("Why was {j} dropped from {t}?", "veeva_drop", "OUTPUT", "INVALID_VEEVA", "Dropped: no valid Veeva ID"),
    tc("Why was {j} dropped from {t}?", "tier_low_nsr", "OUTPUT", "CAPLYTA_HCP_TIER", "Dropped from NSR: target in NSS and NSR, tier 2"),
    tc("Why is {j} still in {t}?", "tier_low_nss", "NONE", "CAPLYTA_HCP_TIER", "Kept in NSS: tier 2 keeps the NSS record"),
    tc("Why was {j} dropped from {t}?", "tier_high_nss", "OUTPUT", "CAPLYTA_HCP_TIER", "Dropped from NSS: target in NSS and NSR, tier 5"),
    tc("{j} is in both NSS and NSR. Why was nothing dropped from {t}?", "tier_nontarget_nsr", "NONE", "CAPLYTA_HCP_TIER", "Kept: NSR record is a non-target"),
    tc("Why was {j} removed from {t}?", "vsap_removed", "OUTPUT", "ONC_VSAP_REMOVAL", "Dropped: whole territory is an ONC VSAP"),
    tc("Why is {j} in {t}?", "mirror_add_target", "OUTPUT", "IMM_DERM_MIRRORING", "Added: mirrored from its paired base territory"),
]
for team, (terr, n_tgt) in UC_PLANT.items():
    cases.append(tc("Is territory {t} under capacity?", f"under_capacity_{team}", "OUTPUT", "UNDER_CAPACITY",
                    f"Flagged: {n_tgt} distinct targets, below capacity {CAPACITY[team]} (no add/drop)"))
cases += [
    tc("Why is {j} a target in {t}?", "clean_target", "NONE", "NONE", "Kept as sent by iConnect: no rule or rep change affected it"),
    tc("Why isn't {j} in {t}?", "missing_from_universe", "NONE", "NOT_IN_ICONNECT", "Never sent by iConnect for this team"),
    {**tc("Why was Dr. Evelyn Marchetti dropped from the NA plan?", "itci_drop", "OUTPUT", "ITCI_EXCLUSION",
          "Resolved by name, then dropped: on ITCI exclusion list"), "kind": "name"},
    {**tc("Why was Dr. Daniel Okonkwo-Reyes moved?", "same_name_1", "NONE", "CLARIFY",
          "Two HCPs share this name in 106-PR: must ask which one"), "kind": "ambiguous_name"},
]
mq_a, mq_b = P["veeva_drop"], P["tier_low_nsr"]
cases.append({"case_id": "", "question": f"Why was {mq_a['jnj_id']} dropped from {mq_a['territory']}? Also, why was "
              f"{mq_b['jnj_id']} dropped from {mq_b['territory']}?", "jnj_id": f"{mq_a['jnj_id']};{mq_b['jnj_id']}",
              "selling_div_code": "", "territory": f"{mq_a['territory']};{mq_b['territory']}", "expected_stage": "MULTI",
              "expected_rule": "INVALID_VEEVA;CAPLYTA_HCP_TIER", "expected_outcome": "Two questions answered in one message",
              "kind": "multi"})
for i, c in enumerate(cases, 1):
    c["case_id"] = f"TC{i:02d}"
    c.setdefault("kind", "single")
pd.DataFrame(cases).to_csv(os.path.join(KEY, "test_cases.csv"), index=False)

cfg = {"quarter": "Q3'26", "next_quarter": "Q4'26", "therapeutic_areas": {"106": "NS", "200": "IMM", "250": "ONC"},
       "teams_processed": TEAMS, "teams_not_live": list(NOT_LIVE), "products": PRODUCTS, "capacity": CAPACITY,
       "nss_teams": list(NSS), "nsr_teams": list(NSR), "seed": SEED,
       "call_plan_start_dates_as_given": "106: 01/02/2027 and 04/02/2027; 200: 01/02/2027; 250: 07/02/2027 (to confirm)"}
with open(os.path.join(ROOT, "data", "quarter_config.json"), "w") as f:
    json.dump(cfg, f, indent=2)

# ================================================================ self-check
def ev(s):
    p = P[s]
    m = audit[(audit.jnj_id == p["jnj_id"]) & (audit.territory == p["territory"])]
    return list(m.rule)


checks = {"alignment_drop": ["ALIGNMENT_REFRESH"], "forced_delete": ["FORCED_DELETE"], "forced_insert": ["FORCED_INSERT"],
          "status_drop": ["CUSTOMER_STATUS"], "inactive_account_kept": [], "spec_incl_drop": ["SPEC_INCL"],
          "spec_excl_drop": ["SPEC_EXCL"], "kaiser_drop": ["KAISER_AFFILIATION"], "kaiser_other_team_kept": [],
          "rep_drop": ["REP_DROP"], "rep_add": ["REP_ADD"], "rep_add_no_veeva": ["REP_ADD", "INVALID_VEEVA"],
          "target_flip": ["REP_TARGET_CHANGE"], "sales_dir_change": ["SALES_DIRECTION_CHANGE"], "itci_drop": ["ITCI_EXCLUSION"],
          "itci_other_team_kept": [], "veeva_drop": ["INVALID_VEEVA"], "tier_low_nsr": ["CAPLYTA_HCP_TIER"],
          "tier_low_nss": [], "tier_high_nss": ["CAPLYTA_HCP_TIER"], "tier_high_nsr": [], "tier_nontarget_nsr": [],
          "tier_nontarget_nss": [], "vsap_removed": ["ONC_VSAP_REMOVAL"], "mirror_add_target": ["IMM_DERM_MIRRORING"],
          "clean_target": [], "same_name_1": [], "same_name_2": []}
bad = {s: (ev(s), e) for s, e in checks.items() if ev(s) != e}
assert not bad, f"planted scenarios misbehaved: {bad}"
for team, (terr, n_tgt) in UC_PLANT.items():
    u = audit[(audit.rule == "UNDER_CAPACITY") & (audit.territory == terr)]
    assert len(u) == 1 and u.iloc[0].detail.startswith(f"{n_tgt} distinct"), (team, list(u.detail))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--csv", action="store_true")
    a = ap.parse_args()
    if a.csv:
        for name, (df, cols) in tables.items():
            for fmt, sep, folder in (("csv", ",", "csv"), ("txt", "|", "txt")):
                os.makedirs(os.path.join(ROOT, "data", folder), exist_ok=True)
                df[cols].astype(str).to_csv(os.path.join(ROOT, "data", folder, f"{name}.{fmt}"), sep=sep, index=False)
        for name, df in ref.items():
            for fmt, sep, folder in (("csv", ",", "csv"), ("txt", "|", "txt")):
                df.astype(str).to_csv(os.path.join(ROOT, "data", folder, f"{name}.{fmt}"), sep=sep, index=False)
    size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(PQ) for f in fs)
    print(f"All planted scenarios verified in {time.time() - t0:.1f}s. Territories: {len(TERR)}.")
    for name in ("inp_cppa_srchb_univ", "mstr_cppa_srchb_univ", "iconnect_cp_out", "iconnect_final_call_plan_out"):
        print(f"  {name}: {len(tables[name][0]):,} rows")
    print(f"  hcp_engagement: {len(engagement):,} rows; Parquet total {size / 1e6:.1f} MB; test cases: {len(cases)}")
    print(audit.groupby(["stage", "rule"]).size().to_string())
    import importlib.util
    spec = importlib.util.spec_from_file_location("generate_history", os.path.join(ROOT, "scripts", "generate_history.py"))
    gh = importlib.util.module_from_spec(spec); spec.loader.exec_module(gh)
    print("\nBuilding Q2'26 and Q1'26 history ...")
    gh.main()
    spec2 = importlib.util.spec_from_file_location("generate_window", os.path.join(ROOT, "scripts", "generate_window.py"))
    gw = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(gw)
    print("\nBuilding the JCPM window activity log ...")
    gw.main()
