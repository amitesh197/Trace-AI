"""Tool registry, built with LangChain's @tool decorator.

Each tool is a LangChain StructuredTool; its JSON schema (for the model) comes from
convert_to_openai_tool. The signed-in user's AccessContext is passed through a context
variable, so access is enforced inside every tool and never left to the model.
"""
import contextvars
import json

from langchain_core.tools import tool
from langchain_core.utils.function_calling import convert_to_openai_tool

from ..access import AccessDenied
from .. import names as N
from . import rule_tools as R
from . import trace_tools as TT

_CTX = contextvars.ContextVar("traceiq_ctx", default=None)


def _ctx():
    c = _CTX.get()
    if c is None:
        raise AccessDenied("no signed-in user")
    return c


# ---------------------------------------------------------------- trace tools
@tool
def find_customer(jnj_id: str) -> dict:
    """List every team and territory where the customer (8-digit jnj_id) appears in any pipeline table."""
    return TT.find_customer(_ctx(), jnj_id)


@tool
def find_hcp_by_name(name: str, city: str = "", team: str = "") -> dict:
    """Find HCPs or accounts by name (e.g. 'Dr. Jane Smith'), optionally narrowed by city or team code (e.g. 106-NR)."""
    return {"candidates": N.find(_ctx(), name, city, team)}


@tool
def trace_customer(jnj_id: str, territory: str) -> dict:
    """Stage-by-stage record of the customer in one territory (14 characters, e.g. 106-NR-1234567), from iConnect landing to the final output."""
    return TT.trace_customer(_ctx(), jnj_id, territory)


@tool
def locate_change(jnj_id: str, territory: str) -> dict:
    """Where the customer was dropped, added or updated between consecutive pipeline tables, with the candidate rule checks for each change."""
    return TT.locate_change(_ctx(), jnj_id, territory)


@tool
def territory_summary(territory: str) -> dict:
    """Record and distinct target counts for a territory in the JCPM UI, cp_out and the final output."""
    return TT.territory_summary(_ctx(), territory)


# ---------------------------------------------------------------- rule checks
def _rule_tool(fn, description):
    def run(jnj_id: str, territory: str) -> dict:
        return fn(_ctx(), jnj_id, territory)
    run.__name__ = fn.__name__
    run.__doc__ = description
    return tool(run)


@tool
def check_under_capacity(territory: str) -> dict:
    """Output: is the territory below its team's minimum number of distinct targets? (flag only, no add or drop)"""
    return R.check_under_capacity(_ctx(), territory)


_RULES = [
    (R.check_alignment_refresh, "Input: was the customer-territory pair dropped by the alignment refresh?"),
    (R.check_forced_delete, "Input: was it removed by a forced delete (lnd_ce_forced_del)?"),
    (R.check_forced_insert, "Input: was it added by a forced insert (lnd_ce_forced_ins)?"),
    (R.check_customer_status, "Input: was the HCP dropped for INACTV, RETRD or DEAD status?"),
    (R.check_specialty, "Input: was the HCP dropped by the team's specialty INCL or EXCL list?"),
    (R.check_kaiser_affiliation, "Input: 200-SI Kaiser affiliation exclusion."),
    (R.check_jcpm_changes, "JCPM window: rep drop, add, target flag or sales direction change."),
    (R.check_itci_exclusion, "Output: ITCI exclusion for 106-NA, 106-NB and 106-NR HCPs."),
    (R.check_invalid_veeva, "Output: dropped for having no valid Veeva ID?"),
    (R.check_caplyta_tier, "Output: Caplyta HCP tier rule for targets in both NSS (106-NA/NB) and NSR (106-NR)."),
    (R.check_onc_vsap, "Output: was the territory removed as an ONC VSAP?"),
    (R.check_derm_mirroring, "Output: 200-SD base/mirror territory mirroring."),
    (R.check_not_in_iconnect, "Was the customer ever sent by iConnect for this territory?"),
]

TRACE_TOOLS = {t.name: t for t in (find_customer, find_hcp_by_name, trace_customer, locate_change, territory_summary)}
RULE_TOOLS = {t.name: t for t in [_rule_tool(fn, d) for fn, d in _RULES] + [check_under_capacity]}
ALL_TOOLS = {**TRACE_TOOLS, **RULE_TOOLS}


def schemas(tools: dict) -> list:
    return [convert_to_openai_tool(t) for t in tools.values()]


def run_tool(ctx, name: str, args: dict) -> dict:
    """Run a tool by name for this user. Arguments are validated by the tool's schema; access is checked inside."""
    t = ALL_TOOLS.get(name)
    if t is None:
        return {"error": f"unknown tool {name}"}
    token = _CTX.set(ctx)
    try:
        clean = {k: str(v).strip() for k, v in (args or {}).items()}
        return t.invoke(clean)
    except AccessDenied as e:
        return {"error": "ACCESS_DENIED", "detail": str(e)}
    except Exception as e:
        return {"error": type(e).__name__, "detail": str(e)[:300]}
    finally:
        _CTX.reset(token)


def short(result: dict, limit: int = 3000) -> str:
    s = json.dumps(result, default=str)
    return s if len(s) <= limit else s[:limit] + "...(truncated)"
