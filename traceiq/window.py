"""JCPM window insights: what happened each day of the 10-day refinement window.

Each morning a rep sees the previous day's activity and the window to date for themselves, their team
(selling division) and their therapeutic area (TA):
  - counts of adds, drops, target changes and sales direction changes, and the changes themselves
  - problems caught early: changes the output rules will undo (no Veeva ID, Caplyta tier, ITCI, VSAP)
  - effects on other reps: changes by other teams on HCPs this rep also has on the plan
  - comparisons with the team average and with the day before, a countdown, and an AI summary
Teammates are anonymised for reps (Rep A, Rep B); ZS users see real names. Outside the rep's own team
only counts are shown, never customer names.
"""
import datetime as dt
import json
import os
import string
from functools import lru_cache

import pandas as pd

from .db import ROOT, df, query

ACTIONS = ["ADD", "DROP", "TARGET_ON", "TARGET_OFF", "SALES_DIRECTION"]
LABEL = {"ADD": "Adds", "DROP": "Drops", "TARGET_ON": "Made targets", "TARGET_OFF": "Made non-targets", "SALES_DIRECTION": "Sales direction changes"}
NSS, NSR = {"106-NA", "106-NB"}, {"106-NR"}


@lru_cache(maxsize=1)
def config() -> dict:
    cfg = json.load(open(os.path.join(ROOT, "data", "quarter_config.json")))
    return cfg.get("jcpm_window", {"days": 10, "start": "2026-11-16", "end": "2026-11-25", "demo_home_territory": {}})


def current_day() -> int:
    """The window day it is 'this morning': from TRACEIQ_WINDOW_DAY, else from today's date (1 to days + 1)."""
    env = os.environ.get("TRACEIQ_WINDOW_DAY")
    days = int(config()["days"])
    if env:
        return max(1, min(days + 1, int(env)))
    start = dt.date.fromisoformat(config()["start"])
    return max(1, min(days + 1, (dt.date.today() - start).days + 1))


def date_of(day: int) -> str:
    return (dt.date.fromisoformat(config()["start"]) + dt.timedelta(days=day - 1)).isoformat()


@lru_cache(maxsize=1)
def activity() -> pd.DataFrame:
    a = df("SELECT * FROM jib_aws.jcpm_daily_activity")
    a["window_day"] = a.window_day.astype(int)
    return a


@lru_cache(maxsize=1)
def roster() -> pd.DataFrame:
    return df("SELECT * FROM jib_aws.jcpm_rep_roster")


@lru_cache(maxsize=1)
def _output_drops() -> dict:
    """(jnj_id, territory) -> rule, for records the output rules removed after the window."""
    from .summary import change_events
    e = change_events()
    e = e[(e.stage == "OUTPUT") & (e.action == "DROP")]
    return dict(zip(zip(e.jnj_id, e.territory), e.rule))


def home_territory(ctx) -> str | None:
    """The rep's own territory: users.yaml home_territory, else the demo territory for their team."""
    from .access import list_users
    u = list_users().get(ctx.user_id, {})
    if u.get("home_territory"):
        return u["home_territory"]
    homes = config().get("demo_home_territory", {})
    for t in sorted(ctx.teams):
        if t in homes:
            return homes[t]
    return None


def _counts(d: pd.DataFrame) -> dict:
    c = d.action.value_counts().to_dict()
    return {a: int(c.get(a, 0)) for a in ACTIONS} | {"total": int(len(d))}


def _net_targets(d: pd.DataFrame) -> int:
    return int(((d.action == "ADD") & (d.after == "target")).sum() + (d.action == "TARGET_ON").sum()
               - ((d.action == "DROP") & (d.before == "target")).sum() - (d.action == "TARGET_OFF").sum())


def _series(d: pd.DataFrame, upto: int) -> list[dict]:
    out = []
    for day in range(1, upto + 1):
        x = d[d.window_day == day]
        c = _counts(x)
        out.append({"day": day, "date": date_of(day), "adds": c["ADD"], "drops": c["DROP"],
                    "target_changes": c["TARGET_ON"] + c["TARGET_OFF"], "sales_direction": c["SALES_DIRECTION"], "total": c["total"]})
    return out


def _names(ids: list[str]) -> dict:
    if not ids:
        return {}
    r = query(f"SELECT jnj_id, full_name FROM jib_aws.hcp_master WHERE jnj_id IN ({','.join('?' * len(ids))})", ids)
    return {x["jnj_id"]: x["full_name"] for x in r}


def _rep_labels(ctx, rep_ids: list[str], me: str | None) -> dict:
    """Real names for ZS; for reps: 'You' and Rep A, Rep B... in a stable order."""
    ros = roster().set_index("rep_id")
    if ctx.role != "rep":
        return {r: ros.rep_name.get(r, r) for r in rep_ids}
    others = sorted(r for r in rep_ids if r != me)
    letters = [a + b for a in [""] + list(string.ascii_uppercase) for b in string.ascii_uppercase]
    lab = {r: f"Rep {letters[i]}" for i, r in enumerate(others)}
    if me:
        lab[me] = "You"
    return lab


def team_view(ctx, team: str, day: int, me: str | None = None) -> dict:
    a = activity()
    upto = day - 1
    ta = a[(a.selling_div_code == team) & (a.window_day <= upto)]
    y = ta[ta.window_day == upto] if upto >= 1 else ta.iloc[0:0]
    reps = roster()[roster().selling_div_code == team]
    labels = _rep_labels(ctx, list(reps.rep_id), me)
    rows = []
    for r in reps.itertuples():
        mine = ta[ta.rep_id == r.rep_id]
        rows.append({"rep_id": r.rep_id if ctx.role != "rep" else None, "rep": labels.get(r.rep_id, r.rep_id), "you": r.rep_id == me,
                     "territory": r.territory if (ctx.role != "rep" or r.rep_id == me) else None,
                     "yesterday": int((mine.window_day == upto).sum()), "window_to_date": int(len(mine)),
                     "active_days": int(mine.window_day.nunique()), "net_targets": _net_targets(mine)})
    rows.sort(key=lambda x: (-x["window_to_date"], x["rep"]))
    heat_reps = [x for x in rows if x["window_to_date"]][:20]
    heat = []
    for x in heat_reps:
        rid = x["rep_id"] if ctx.role != "rep" else next((k for k, v in labels.items() if v == x["rep"]), None)
        cells = ta[ta.rep_id == rid].groupby("window_day").size().to_dict()
        heat.append({"rep": x["rep"], "you": x["you"], "days": [int(cells.get(d, 0)) for d in range(1, upto + 1)]})
    active = sum(1 for x in rows if x["window_to_date"])
    from .summary import change_events
    under = change_events()
    under = under[(under.rule == "UNDER_CAPACITY") & (under.selling_div_code == team)]
    return {"team": team, "reps": len(rows), "active_reps": active, "untouched": len(rows) - active,
            "yesterday": _counts(y), "window_to_date": _counts(ta), "net_targets": _net_targets(ta),
            "avg_per_rep": round(len(ta) / max(len(rows), 1), 1), "leaderboard": rows[:25], "heatmap": heat,
            "series": _series(a[a.selling_div_code == team], upto), "under_capacity": int(len(under))}


def ta_view(ctx, ta_code: str, day: int) -> dict:
    a = activity()
    upto = day - 1
    x = a[(a.ta == ta_code) & (a.window_day <= upto)]
    teams = []
    for t, g in x.groupby("selling_div_code"):
        teams.append({"team": t, "yesterday": int((g.window_day == upto).sum()), "window_to_date": int(len(g)),
                      "adds": int((g.action == "ADD").sum()), "drops": int((g.action == "DROP").sum()),
                      "target_changes": int(g.action.isin(["TARGET_ON", "TARGET_OFF"]).sum()), "net_targets": _net_targets(g)})
    teams.sort(key=lambda r: -r["window_to_date"])
    y = x[x.window_day == upto] if upto >= 1 else x.iloc[0:0]
    return {"ta": ta_code, "teams": teams, "yesterday": _counts(y), "window_to_date": _counts(x), "net_targets": _net_targets(x),
            "series": _series(a[a.ta == ta_code], upto)}


def _problems(d: pd.DataFrame) -> list[dict]:
    """Adds and target changes the output rules will undo after the window."""
    drops = _output_drops()
    out = []
    for r in d[d.action.isin(["ADD", "TARGET_ON"])].itertuples():
        rule = drops.get((r.jnj_id, r.territory))
        if rule:
            out.append({"jnj_id": r.jnj_id, "territory": r.territory, "day": int(r.window_day), "action": r.action, "rule": rule,
                        "why": {"INVALID_VEEVA": "no valid Veeva ID", "CAPLYTA_HCP_TIER": "the Caplyta tier rule keeps the other team's record",
                                "ITCI_EXCLUSION": "the HCP is on the ITCI exclusion list", "ONC_VSAP_REMOVAL": "the territory is a VSAP"}.get(rule, rule)})
    return out


def _effects(territory: str, d_all: pd.DataFrame) -> list[dict]:
    """Changes made by other teams' reps on HCPs that are also on this territory's plan."""
    plan = {r["jnj_id"] for r in query("SELECT jnj_id FROM jib_aws.mstr_cppa_srchb_univ WHERE territory = ?", [territory])}
    team = territory[:6]
    x = d_all[(d_all.jnj_id.isin(plan)) & (d_all.selling_div_code != team) & d_all.action.isin(["ADD", "TARGET_ON", "DROP", "TARGET_OFF"])]
    out = []
    tiers = {r["jnj_id"]: int(r["tier"]) for r in query(
        f"SELECT jnj_id, tier FROM jib_aws.caplyta_hcp_tier WHERE jnj_id IN ({','.join('?' * len(set(x.jnj_id)))})", sorted(set(x.jnj_id)))} if len(x) else {}
    for r in x.itertuples():
        other = r.selling_div_code
        impact = "shared HCP"
        if team in NSR and other in NSS and r.action in ("ADD", "TARGET_ON") and tiers.get(r.jnj_id, 9) <= 3:
            impact = "your NSR record will be removed by the Caplyta tier rule"
        elif team in NSS and other in NSR and r.action in ("ADD", "TARGET_ON") and 4 <= tiers.get(r.jnj_id, 0) <= 6:
            impact = "your NSS record will be removed by the Caplyta tier rule"
        out.append({"jnj_id": r.jnj_id, "day": int(r.window_day), "team": other, "action": r.action, "impact": impact})
    out.sort(key=lambda e: (e["impact"] == "shared HCP", -e["day"]))
    return out[:30]


def brief(ctx, day: int | None = None, use_llm: bool = False) -> dict:
    """The morning brief for a rep (their own activity, team and TA)."""
    day = day or current_day()
    cfg = config()
    upto = day - 1
    terr = home_territory(ctx)
    me = None
    if terr:
        r = roster()[roster().territory == terr]
        me = r.rep_id.iloc[0] if len(r) else None
    a = activity()
    mine = a[(a.rep_id == me) & (a.window_day <= upto)] if me else a.iloc[0:0]
    team = terr[:6] if terr else sorted(ctx.teams)[0]
    tv = team_view(ctx, team, day, me)
    tav = ta_view(ctx, team[:3], day)
    y = mine[mine.window_day == upto]
    yb = mine[mine.window_day == upto - 1]
    names = _names(sorted(set(mine.jnj_id)))
    changes = [{"jnj_id": r.jnj_id, "name": names.get(r.jnj_id, ""), "day": int(r.window_day), "time": r.activity_time, "action": r.action,
                "before": r.before, "after": r.after} for r in mine.sort_values(["window_day", "activity_time"], ascending=False).itertuples()]
    problems = _problems(mine)
    for p in problems:
        p["name"] = names.get(p["jnj_id"], "")
    effects = _effects(terr, a[a.window_day <= upto]) if terr else []
    en = _names(sorted({e["jnj_id"] for e in effects}))
    for e in effects:
        e["name"] = en.get(e["jnj_id"], "")
    my_total = int(len(mine))
    out = {"day": day, "days": int(cfg["days"]), "date": date_of(min(day, int(cfg["days"]))), "yesterday": date_of(upto) if upto >= 1 else None,
           "days_left": max(0, int(cfg["days"]) - day + 1), "window": {"start": cfg["start"], "end": cfg["end"]},
           "territory": terr, "team": team, "ta": team[:3],
           "me": {"yesterday": _counts(y), "day_before": _counts(yb), "window_to_date": _counts(mine), "net_targets": _net_targets(mine),
                  "series": _series(a[a.rep_id == me], upto) if me else [], "changes": changes[:40]},
           "team_view": tv, "ta_view": tav, "problems": problems, "effects": effects,
           "compare": {"me": my_total, "team_avg": tv["avg_per_rep"],
                       "rank": 1 + sum(1 for x in tv["leaderboard"] if x["window_to_date"] > my_total)}}
    out["summary"] = _summary(out, use_llm)
    return out


def _summary(b: dict, use_llm: bool) -> str:
    if b["day"] == 1:
        return f"The JCPM window opens today and runs for {b['days']} days, until {b['window']['end']}. Your activity will appear here each morning."
    if b["day"] > b["days"]:
        w = b["me"]["window_to_date"]
        return (f"The JCPM window has closed. You made {w['total']} changes in total ({w['ADD']} adds, {w['DROP']} drops). "
                + (f"{len(b['problems'])} of them will be undone at output processing." if b["problems"] else "All of them pass the output rules."))
    y, w = b["me"]["yesterday"], b["me"]["window_to_date"]
    t = b["team_view"]
    text = (f"Yesterday you made {y['ADD']} adds, {y['DROP']} drops and {y['TARGET_ON'] + y['TARGET_OFF']} target changes; "
            f"{w['total']} changes so far in the window. Your team ({b['team']}) made {t['yesterday']['total']} changes yesterday, "
            f"and {t['active_reps']} of {t['reps']} reps have been active. "
            + (f"{len(b['problems'])} of your changes will be undone at output processing; check them today. " if b["problems"] else "")
            + f"{b['days_left']} day{'s' if b['days_left'] != 1 else ''} left in the window.")
    if not use_llm:
        return text
    try:
        from .agents.llm import QuotaExceeded, complete, parse_json
        facts = {"yesterday": y, "window_to_date": w, "team_yesterday": t["yesterday"]["total"], "active_reps": t["active_reps"], "reps": t["reps"],
                 "problems": [{k: p[k] for k in ("name", "why")} for p in b["problems"][:5]], "days_left": b["days_left"]}
        r = complete([{"role": "system", "content": "Write a friendly three-sentence morning brief for a pharma sales rep about the JCPM window, "
                                                    "using only these numbers exactly as given. Reply with JSON {\"summary\": \"...\"}."},
                      {"role": "user", "content": json.dumps(facts, default=str)}], json_mode=True)
        s = parse_json(r.choices[0].message.content).get("summary")
        import re
        if s and set(re.findall(r"\d+", s)) <= set(re.findall(r"\d+", json.dumps(facts, default=str) + text)):
            return s
    except Exception:
        pass
    return text


def overview(ctx, day: int | None = None) -> dict:
    """ZS: every TA, plus the chosen day's totals."""
    day = day or current_day()
    a = activity()
    upto = day - 1
    x = a[a.window_day <= upto]
    if not ctx.all_teams:
        x = x[x.selling_div_code.isin(ctx.teams)]
    tas = [{"ta": t, "window_to_date": int(len(g)), "yesterday": int((g.window_day == upto).sum()), "net_targets": _net_targets(g)}
           for t, g in x.groupby("ta")]
    problems = _problems(x)
    return {"day": day, "days": int(config()["days"]), "date": date_of(min(day, int(config()["days"]))), "window": config(),
            "yesterday": _counts(x[x.window_day == upto]), "window_to_date": _counts(x), "tas": tas,
            "series": _series(a if ctx.all_teams else a[a.selling_div_code.isin(ctx.teams)], upto), "problems_count": len(problems),
            "active_reps": int(x.rep_id.nunique()), "reps": int(len(roster()) if ctx.all_teams else roster().selling_div_code.isin(ctx.teams).sum())}


def report_frames(ctx, period: str, day: int, team: str | None = None) -> dict[str, pd.DataFrame]:
    """Sheets for the daily ('daily') or window-to-date ('wtd') report."""
    upto = day - 1
    a = activity()
    sel = (a.window_day == upto) if period == "daily" else (a.window_day <= upto)
    if ctx.role == "rep":
        b = brief(ctx, day)
        me = roster()[roster().territory == b["territory"]].rep_id
        mine = a[sel & a.rep_id.isin(me)]
        names = _names(sorted(set(mine.jnj_id)))
        log = pd.DataFrame([{"day": r.window_day, "date": r.activity_date, "time": r.activity_time, "jnj_id": r.jnj_id,
                             "name": names.get(r.jnj_id, ""), "action": LABEL.get(r.action, r.action), "before": r.before, "after": r.after}
                            for r in mine.itertuples()])
        team = b["team"]
        first = ("My activity", log)
    else:
        team = team or "106-NR"
        g = a[sel & (a.selling_div_code == team)]
        names = _names(sorted(set(g.jnj_id)))
        rn = roster().set_index("rep_id").rep_name
        first = ("Team activity log", pd.DataFrame([{"day": r.window_day, "date": r.activity_date, "time": r.activity_time, "rep": rn.get(r.rep_id, r.rep_id),
                                                    "territory": r.territory, "jnj_id": r.jnj_id, "name": names.get(r.jnj_id, ""),
                                                    "action": LABEL.get(r.action, r.action), "before": r.before, "after": r.after} for r in g.itertuples()]))
    tv = team_view(ctx, team, day, None if ctx.role != "rep" else roster()[roster().territory == home_territory(ctx)].rep_id.iloc[0])
    tav = ta_view(ctx, team[:3], day)
    key = "yesterday" if period == "daily" else "window_to_date"
    by_rep = pd.DataFrame([{"rep": x["rep"], "territory": x["territory"] or "", "changes": x[key], "active days": x["active_days"],
                            "net targets": x["net_targets"]} for x in tv["leaderboard"]])
    by_team = pd.DataFrame([{"team": x["team"], "changes": x[key], "adds": x["adds"], "drops": x["drops"], "target changes": x["target_changes"],
                             "net targets": x["net_targets"]} for x in tav["teams"]])
    days = pd.DataFrame(tv["series"])
    return {first[0]: first[1], "Team by rep": by_rep, "TA by team": by_team, "Day by day (team)": days}
