"""What-if simulation: what would happen to a proposed selection for next quarter?

A scenario is a list of actions (add, drop, target, untarget) on customers in territories the
user can access. Each scenario is applied at the JCPM window stage (where rep changes happen),
the six output rules are replayed on the customers involved, and the next quarter's input rules
are checked. The result says, per action, whether it survives and which rule would undo it;
which OTHER reps' territories change as a side effect (Caplyta tier between NSS and NSR,
200-SD mirroring); and each affected territory's target count and capacity flag before and after.
Several scenarios can be compared side by side.
"""
import pandas as pd

from .access import AccessDenied
from .db import frame, query
from .pipeline import BAD_STATUS, NSR, NSS, apply_output_rules, is_kaiser, specialty_drop

ACTIONS = ("add", "drop", "target", "untarget")


def _rows(table, jnj_id):
    return frame(table, "jnj_id = ?", [jnj_id])


def _master(jnj_id):
    r = query("SELECT * FROM jib_aws.hcp_master WHERE jnj_id = ?", [jnj_id])
    return r[0] if r else None


def _name(ctx, territory):
    return territory if ctx.can_see(territory) else f"a {territory[:6]} territory outside your access"


def coverage(ctx, jnj_id: str) -> list[dict]:
    """Which territories hold this customer on the final output (other reps covering the same HCP)."""
    fin = _rows("iconnect_final_call_plan_out", jnj_id)
    out = []
    for r in fin.to_dict("records"):
        vis = ctx.can_see(r["territory"])
        out.append({"territory": r["territory"] if vis else None, "team": r["selling_div_code"],
                    "label": _name(ctx, r["territory"]), "target": r["cp_tgt_flag"] == "TRUE", "visible": vis})
    return sorted(out, key=lambda x: (not x["visible"], x["team"]))


def _territory_name(territory):
    r = query("SELECT territory_name FROM jib_aws.iconnect_cp_out WHERE territory = ? LIMIT 1", [territory])
    return r[0]["territory_name"] if r else ""


def _new_row(jnj_id, territory):
    m = _master(jnj_id) or {}
    team = territory[:6]
    prods = query("SELECT sales_direction FROM jib_aws.iconnect_cp_out WHERE selling_div_code = ? LIMIT 1", [team])
    return {"selling_div_code": team, "territory": territory, "jnj_id": jnj_id, "cp_tgt_flag": "TRUE",
            "territory_name": _territory_name(territory), "acct_typ": m.get("acct_typ", "PROF"),
            "customer_status": m.get("customer_status", "ACTV"), "primary_spec": m.get("primary_spec", ""),
            "secondary_spec": m.get("secondary_spec", ""),
            "sales_direction": prods[0]["sales_direction"].split(";")[0] if prods else ""}


def _removed_by(states: dict, territory: str, jnj_id: str) -> str | None:
    order = [("before_itci", "before_veeva", "ITCI_EXCLUSION"), ("before_veeva", "before_caplyta", "INVALID_VEEVA"),
             ("before_caplyta", "before_vsap", "CAPLYTA_HCP_TIER"), ("before_vsap", "before_mirroring", "ONC_VSAP_REMOVAL")]
    for a, b, rule in order:
        ina = ((states[a].territory == territory) & (states[a].jnj_id == jnj_id)).any() if len(states[a]) else False
        inb = ((states[b].territory == territory) & (states[b].jnj_id == jnj_id)).any() if len(states[b]) else False
        if ina and not inb:
            return rule
    return None


def _input_warnings(jnj_id, territory):
    """Rules at next quarter's input processing that would remove the customer before reps see it."""
    w = []
    m = _master(jnj_id) or {}
    row = {"acct_typ": m.get("acct_typ", "PROF"), "selling_div_code": territory[:6], "primary_spec": m.get("primary_spec", ""),
           "secondary_spec": m.get("secondary_spec", "")}
    if row["acct_typ"] == "PROF" and m.get("customer_status") in BAD_STATUS:
        w.append({"rule": "CUSTOMER_STATUS", "text": f"status {m.get('customer_status')}: removed at input processing"})
    drop, why = specialty_drop(row)
    if drop:
        w.append({"rule": "SPECIALTY", "text": f"specialty list: {why}"})
    if territory[:6] == "200-SI" and row["acct_typ"] == "PROF" and is_kaiser(jnj_id):
        w.append({"rule": "KAISER_AFFILIATION", "text": "affiliated with a Kaiser account: removed for 200-SI"})
    if not query("SELECT 1 FROM jib_aws.mstr_cust_terr_zip WHERE jnj_id = ? AND territory = ? LIMIT 1", [jnj_id, territory]):
        w.append({"rule": "ALIGNMENT_REFRESH", "text": "not aligned to this territory: iConnect won't send it next quarter, "
                                                      "so it can only be added again in the JCPM window"})
    return w


def _targets(territory) -> int:
    r = query("""SELECT COUNT(DISTINCT jnj_id) AS n FROM jib_aws.iconnect_final_call_plan_out
                 WHERE territory = ? AND cp_tgt_flag = 'TRUE'""", [territory])
    return int(r[0]["n"])


def _capacity(team):
    r = query("SELECT capacity FROM jib_aws.under_capacity_terr WHERE team = ?", [team])
    return int(r[0]["capacity"]) if r else None


def simulate(ctx, scenario: dict) -> dict:
    actions = [a for a in scenario.get("actions", []) if a.get("jnj_id") and a.get("territory")]
    for a in actions:
        if a.get("action") not in ACTIONS:
            raise ValueError(f"unknown action {a.get('action')}")
        if not ctx.can_see(a["territory"]):
            raise AccessDenied(f"{ctx.name} cannot change {a['territory'][:6]}")
    by_jnj = {}
    for a in actions:
        by_jnj.setdefault(a["jnj_id"], []).append(a)
    results, effects, touched = [], [], set()
    before_target, after_target = {}, {}
    for jnj, acts in by_jnj.items():
        cp = _rows("iconnect_cp_out", jnj)
        fin = _rows("iconnect_final_call_plan_out", jnj)
        sim = cp.copy()
        for a in acts:
            t = a["territory"]
            here = (sim.territory == t) & (sim.jnj_id == jnj)
            if a["action"] == "add":
                if here.any():
                    sim.loc[here, "cp_tgt_flag"] = "TRUE"
                else:
                    sim = pd.concat([sim, pd.DataFrame([_new_row(jnj, t)])], ignore_index=True)
            elif a["action"] == "drop":
                sim = sim[~here]
            elif a["action"] in ("target", "untarget"):
                if here.any():
                    sim.loc[here, "cp_tgt_flag"] = "TRUE" if a["action"] == "target" else "FALSE"
        itci = bool(query("SELECT 1 FROM jib_aws.itci_jnj_exclusion WHERE jnj_id = ? LIMIT 1", [jnj]))
        veeva = bool(query("SELECT 1 FROM jib_aws.mstr_jcpm_employee_veeva WHERE jnj_id = ? LIMIT 1", [jnj]))
        states = apply_output_rules(sim, itci, veeva)
        res = states["after_output_rules"]
        m = _master(jnj) or {}
        for a in acts:
            t = a["territory"]
            present = ((res.territory == t) & (res.jnj_id == jnj)).any() if len(res) else False
            row = res[(res.territory == t) & (res.jnj_id == jnj)] if len(res) else res
            entry = {"action": a["action"], "jnj_id": jnj, "name": m.get("full_name", ""), "territory": t}
            if a["action"] == "drop":
                entry["outcome"] = "undone" if present else "applied"
                entry["reason"] = ("200-SD mirroring copies it back from the paired territory" if present
                                   else "the customer leaves this territory's plan")
            else:
                if present:
                    tgt = row.iloc[0]["cp_tgt_flag"] == "TRUE"
                    entry["outcome"] = "applied"
                    entry["reason"] = "survives every output rule" + ("" if tgt or a["action"] == "untarget" else " (as non-target)")
                else:
                    rule = _removed_by(states, t, jnj) or "OUTPUT_RULES"
                    entry["outcome"] = "removed"
                    entry["rule"] = rule
                    entry["reason"] = {"ITCI_EXCLUSION": "on the ITCI exclusion list for 106-NA/NB/NR",
                                       "INVALID_VEEVA": "no valid Veeva ID",
                                       "CAPLYTA_HCP_TIER": "Caplyta tier rule keeps the other team's (NSS/NSR) record",
                                       "ONC_VSAP_REMOVAL": "the territory is an ONC VSAP"}.get(rule, "removed by an output rule")
                entry["warnings"] = _input_warnings(jnj, t)
            results.append(entry)
            touched.add(t)
        # side effects on other territories that hold this customer
        cur = {(r["territory"]): r["cp_tgt_flag"] for r in fin.to_dict("records")}
        new = {(r["territory"]): r["cp_tgt_flag"] for r in res.to_dict("records")}
        own = {a["territory"] for a in acts}
        for terr in sorted(set(cur) | set(new)):
            if terr in own or cur.get(terr) == new.get(terr):
                continue
            change = ("removed from" if terr in cur and terr not in new else
                      "added to" if terr not in cur else f"target flag {cur[terr]} -> {new[terr]} in")
            why = "Caplyta tier rule (NSS vs NSR)" if terr[:6] in NSS | NSR else (
                "200-SD mirroring" if terr[:6] == "200-SD" else "output rules")
            effects.append({"jnj_id": jnj, "name": m.get("full_name", ""), "territory": terr if ctx.can_see(terr) else None,
                            "label": _name(ctx, terr), "team": terr[:6], "change": change, "because": why})
            touched.add(terr)
        for terr in set(cur) | set(new) | own:
            before_target.setdefault(terr, 0); after_target.setdefault(terr, 0)
            before_target[terr] += int(cur.get(terr) == "TRUE")
            after_target[terr] += int(new.get(terr) == "TRUE")
    metrics = []
    for terr in sorted(touched):
        base = _targets(terr)
        b, a = base, base - before_target.get(terr, 0) + after_target.get(terr, 0)
        cap = _capacity(terr[:6])
        metrics.append({"territory": terr if ctx.can_see(terr) else None, "label": _name(ctx, terr), "team": terr[:6],
                        "targets_before": b, "targets_after": a, "capacity": cap,
                        "under_capacity_before": cap is not None and b < cap,
                        "under_capacity_after": cap is not None and a < cap})
    return {"name": scenario.get("name") or "Scenario", "actions": results, "effects": effects, "territories": metrics,
            "summary": {"applied": sum(r["outcome"] == "applied" for r in results),
                        "removed": sum(r["outcome"] == "removed" for r in results),
                        "undone": sum(r["outcome"] == "undone" for r in results),
                        "warnings": sum(len(r.get("warnings", [])) for r in results),
                        "other_territories_affected": len({e["label"] for e in effects})}}


def compare(ctx, scenarios: list[dict]) -> dict:
    sims = [simulate(ctx, s) for s in scenarios]
    rows = []
    for s in sims:
        rows.append({"scenario": s["name"], **s["summary"],
                     "net_targets": sum(t["targets_after"] - t["targets_before"] for t in s["territories"] if t["territory"]),
                     "under_capacity_after": sum(t["under_capacity_after"] for t in s["territories"] if t["territory"])})
    best = max(rows, key=lambda r: (r["applied"] - r["removed"] - r["other_territories_affected"], r["net_targets"]))["scenario"] if rows else None
    return {"scenarios": sims, "comparison": rows, "best": best}
