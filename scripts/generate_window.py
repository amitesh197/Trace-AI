"""Build the JCPM window activity: who changed what, on which of the 10 window days.

  python scripts/generate_window.py      (also run automatically at the end of generate_data.py)

The final effect of the JCPM window is already in the data (mstr_cppa_srchb_univ before, iconnect_cp_out
after). This spreads every one of those changes over a 10-day window and assigns it to the rep who owns the
territory, so the day-by-day log adds up exactly to the final result.

Outputs
  data/parquet/jcpm_rep_roster.parquet      rep_id, rep_name, territory, selling_div_code, ta
  data/parquet/jcpm_daily_activity.parquet  window_day, activity_date, activity_time, rep_id, territory, selling_div_code,
                                            ta, jnj_id, acct_typ, action, before, after
  data/quarter_config.json                  adds the window dates and a demo home territory per team
"""
import datetime as dt
import json
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, "data", "parquet")
WINDOW_DAYS = 10
WINDOW_START = dt.date(2026, 11, 16)
DAY_WEIGHTS = np.array([0.15, 0.12, 0.10, 0.08, 0.08, 0.08, 0.08, 0.09, 0.10, 0.12])   # busy at the start and the end
FIRST = ["Aarav", "Maya", "Liam", "Sofia", "Noah", "Olivia", "Ethan", "Ava", "Lucas", "Isabella", "Mason", "Mia", "Logan", "Amelia",
         "James", "Harper", "Elijah", "Evelyn", "Benjamin", "Abigail", "Henry", "Emily", "Jackson", "Ella", "Sebastian", "Grace",
         "Daniel", "Chloe", "Matthew", "Zoe", "Samuel", "Nora", "David", "Lily", "Joseph", "Hannah", "Carter", "Leah", "Owen", "Aria",
         "Priya", "Rohan", "Mei", "Kenji", "Elena", "Mateo", "Fatima", "Omar", "Ana", "Diego"]
LAST = ["Patel", "Nguyen", "Kim", "Garcia", "Johnson", "Brown", "Martin", "Lee", "Walker", "Hall", "Young", "King", "Wright", "Lopez",
        "Hill", "Scott", "Green", "Adams", "Baker", "Nelson", "Carter", "Mitchell", "Perez", "Roberts", "Turner", "Phillips", "Campbell",
        "Parker", "Evans", "Edwards", "Collins", "Stewart", "Morris", "Rogers", "Reed", "Cook", "Morgan", "Bell", "Murphy", "Bailey",
        "Shah", "Rao", "Chen", "Tanaka", "Rossi", "Silva", "Haddad", "Mensah", "Novak", "Berg"]


def read(name):
    p = os.path.join(PQ, name)
    return pd.read_parquet(p if os.path.isdir(p) else p + ".parquet").astype(str)


def main():
    rng = np.random.default_rng(2026_11_16)
    mstr, cp = read("mstr_cppa_srchb_univ"), read("iconnect_cp_out")
    k = lambda d: d.jnj_id + "|" + d.territory
    terrs = sorted(set(mstr.territory) | set(cp.territory))
    roster = pd.DataFrame({"territory": terrs})
    roster["selling_div_code"] = roster.territory.str[:6]
    roster["ta"] = roster.territory.str[:3]
    roster["rep_id"] = "R" + roster.territory.str.replace("-", "", regex=False).str[3:]
    names = set()
    rep_names = []
    for _ in terrs:
        while True:
            nm = f"{FIRST[int(rng.integers(len(FIRST)))]} {LAST[int(rng.integers(len(LAST)))]}"
            if nm not in names or len(names) > len(FIRST) * len(LAST) * 0.9:
                names.add(nm); rep_names.append(nm); break
    roster["rep_name"] = rep_names
    roster = roster[["rep_id", "rep_name", "territory", "selling_div_code", "ta"]]

    # every net change made in the window (same logic as the dashboards)
    drops = mstr[~k(mstr).isin(set(k(cp)))]
    drops = drops.assign(action="DROP", before=np.where(drops.cp_tgt_flag == "TRUE", "target", "non-target"), after="removed")
    adds = cp[~k(cp).isin(set(k(mstr)))].assign(action="ADD", before="not on plan", after=lambda d: np.where(d.cp_tgt_flag == "TRUE", "target", "non-target"))
    both = mstr.merge(cp, on=["selling_div_code", "territory", "jnj_id"], suffixes=("_b", "_a"))
    flips = both[both.cp_tgt_flag_b != both.cp_tgt_flag_a]
    flips = flips.assign(action=np.where(flips.cp_tgt_flag_a == "TRUE", "TARGET_ON", "TARGET_OFF"),
                         before=np.where(flips.cp_tgt_flag_b == "TRUE", "target", "non-target"),
                         after=np.where(flips.cp_tgt_flag_a == "TRUE", "target", "non-target"), acct_typ=flips.acct_typ_b)
    sd = both[both.sales_direction_b != both.sales_direction_a]
    sd = sd.assign(action="SALES_DIRECTION", before=sd.sales_direction_b, after=sd.sales_direction_a, acct_typ=sd.acct_typ_b)
    cols = ["selling_div_code", "territory", "jnj_id", "acct_typ", "action", "before", "after"]
    ev = pd.concat([drops[cols], adds[cols], flips[cols], sd[cols]], ignore_index=True)

    # each rep works on a few days of the window; their changes land on those days
    active = {}
    for t in terrs:
        n = int(rng.integers(2, 7))
        active[t] = np.sort(rng.choice(np.arange(1, WINDOW_DAYS + 1), n, replace=False, p=DAY_WEIGHTS / DAY_WEIGHTS.sum()))
    ev["window_day"] = [int(rng.choice(active[t])) for t in ev.territory]
    # demo home territory per team: the busiest one, with its rep active across the whole window
    busy = ev.groupby(["selling_div_code", "territory"]).size().reset_index(name="n").sort_values(["selling_div_code", "n"], ascending=[True, False])
    home = busy.drop_duplicates("selling_div_code").set_index("selling_div_code").territory.to_dict()
    for t in home.values():
        idx = ev.index[ev.territory == t]
        ev.loc[idx, "window_day"] = [1 + (i % WINDOW_DAYS) for i in rng.permutation(len(idx))]
    ev["activity_date"] = [(WINDOW_START + dt.timedelta(days=d - 1)).isoformat() for d in ev.window_day]
    mins = rng.integers(8 * 60, 19 * 60, len(ev))
    ev["activity_time"] = [f"{m // 60:02d}:{m % 60:02d}" for m in mins]
    ev = ev.merge(roster[["territory", "rep_id", "ta"]], on="territory", how="left")
    ev = ev.sort_values(["window_day", "activity_time", "territory", "jnj_id"]).reset_index(drop=True)
    ev = ev[["window_day", "activity_date", "activity_time", "rep_id", "territory", "selling_div_code", "ta", "jnj_id", "acct_typ",
             "action", "before", "after"]]
    roster.to_parquet(os.path.join(PQ, "jcpm_rep_roster.parquet"), index=False)
    ev.astype({"window_day": int}).to_parquet(os.path.join(PQ, "jcpm_daily_activity.parquet"), index=False)

    cfg_p = os.path.join(ROOT, "data", "quarter_config.json")
    cfg = json.load(open(cfg_p))
    cfg["jcpm_window"] = {"days": WINDOW_DAYS, "start": WINDOW_START.isoformat(),
                          "end": (WINDOW_START + dt.timedelta(days=WINDOW_DAYS - 1)).isoformat(), "demo_home_territory": home}
    json.dump(cfg, open(cfg_p, "w"), indent=2)
    print(f"Rep roster: {len(roster):,} reps. Window activity: {len(ev):,} changes over {WINDOW_DAYS} days "
          f"({', '.join(f'{a} {n:,}' for a, n in ev.action.value_counts().items())}).")


if __name__ == "__main__":
    main()
