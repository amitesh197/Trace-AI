"""Find HCPs and accounts by name (synthetic names), within the user's access.

Fuzzy matching (rapidfuzz) handles spelling slips and missing titles; a city narrows the match.
When several customers share a name, the caller asks the user which one they mean.
"""
import re
from functools import lru_cache

import pandas as pd
from rapidfuzz import fuzz, process

from .db import frame, query

TITLE = re.compile(r"^\s*(dr\.?|doctor|prof\.?)\s+", re.I)


@lru_cache(maxsize=1)
def _master() -> pd.DataFrame:
    m = frame("hcp_master")
    m["norm"] = m.full_name.str.replace(TITLE, "", regex=True).str.lower().str.strip()
    return m


def clean(name: str) -> str:
    return TITLE.sub("", name or "").strip().lower()


def name_of(jnj_id: str) -> str:
    r = query("SELECT full_name FROM jib_aws.hcp_master WHERE jnj_id = ?", [jnj_id])
    return r[0]["full_name"] if r else ""


def find(ctx, name: str, city: str = "", team: str = "", limit: int = 6) -> list[dict]:
    """Candidates [{jnj_id, full_name, city, territories, score}] the user is allowed to see."""
    m = _master()
    target = clean(name)
    if not target:
        return []
    hits = process.extract(target, m.norm.tolist(), scorer=fuzz.WRatio, limit=60, score_cutoff=86)
    out = []
    for _, score, idx in hits:
        row = m.iloc[idx]
        terrs = [r["territory"] for r in query(
            "SELECT DISTINCT territory FROM jib_aws.jnj_territory_index WHERE jnj_id = ?", [row.jnj_id])]
        terrs = [t for t in terrs if ctx.can_see(t) and (not team or t.startswith(team))]
        if not terrs:
            continue
        bonus = 5 if city and row.city.lower() == city.lower() else 0
        out.append({"jnj_id": row.jnj_id, "full_name": row.full_name, "city": row.city, "territories": sorted(terrs),
                    "score": round(min(score + bonus, 100), 1)})
    out.sort(key=lambda x: -x["score"])
    if out and out[0]["score"] >= 99:   # an exact name match outranks near matches
        out = [o for o in out if o["score"] >= 99]
    if city:
        same_city = [o for o in out if o["city"].lower() == city.lower()]
        out = same_city or out
    return out[:limit]


NAME_IN_TEXT = re.compile(r"\b(?i:dr\.?|doctor)\s+([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){0,2})")
CITY_IN_TEXT = re.compile(r"\bin\s+([A-Z][a-zA-Z.]+(?:\s+[A-Z][a-zA-Z.]+)?)(?:\s|\?|,|\.|$)")


def name_from_text(q: str) -> tuple[str, str]:
    """A best-effort name and city from a question ('Dr. Jane Smith in Boston')."""
    n = NAME_IN_TEXT.search(q)
    c = CITY_IN_TEXT.search(q[n.end():]) if n else None
    return (n.group(1).strip() if n else ""), (c.group(1).strip() if c else "")
