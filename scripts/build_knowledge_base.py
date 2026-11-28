"""Build (or refresh) the rules knowledge base in ChromaDB.

  python scripts/build_knowledge_base.py

Reads every knowledge/rules_*.yaml (one file per quarter) and adds team-specific facts from the
reference tables (specialty lists, capacity minimums, mirror pairs, VSAP territories, products).
Safe to run again: entries are updated in place.
"""
import glob
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from traceiq import vectors  # noqa: E402
from traceiq.db import query  # noqa: E402
from traceiq.loaders import load_rule_documents  # noqa: E402


def table_docs(quarter: str) -> list[dict]:
    q = quarter.replace("'", "").lower()
    docs = []
    spec = query("SELECT team_id, incl_excl, string_agg(spec, ', ' ORDER BY spec) AS specs FROM jib_aws.spec_incl_excl GROUP BY 1, 2")
    for r in spec:
        kind = "inclusion" if r["incl_excl"] == "INCL" else "exclusion"
        docs.append({"id": f"{q}-spec-{r['team_id']}", "quarter": quarter, "stage": "INPUT",
                     "rule": "SPEC_INCL" if r["incl_excl"] == "INCL" else "SPEC_EXCL", "teams": [r["team_id"]],
                     "title": f"{r['team_id']} specialty {kind} list",
                     "text": f"{r['team_id']} has a specialty {kind} list: {r['specs']}. " +
                             ("HCPs are removed unless their primary or secondary specialty is on it."
                              if kind == "inclusion" else "HCPs whose primary or secondary specialty is on it are removed."),
                     "detail": f"At input processing every {r['team_id']} HCP's primary and secondary specialty is compared with this {kind} list "
                               f"({r['specs']}). Accounts are not checked. The list is kept in spec_incl_excl.",
                     "example": (f"An HCP in {r['team_id']} with specialties outside {r['specs']} is removed; one with either specialty on the list stays."
                                 if kind == "inclusion" else f"An HCP in {r['team_id']} with a primary or secondary specialty in {r['specs']} is removed.")})
    for r in query("SELECT team, capacity FROM jib_aws.under_capacity_terr"):
        docs.append({"id": f"{q}-capacity-{r['team']}", "quarter": quarter, "stage": "OUTPUT", "rule": "UNDER_CAPACITY",
                     "teams": [r["team"]], "title": f"{r['team']} minimum targets per territory",
                     "text": f"Each {r['team']} territory needs at least {r['capacity']} distinct targets on the final "
                             f"iConnect Output. Territories below this are highlighted in the output mail; nothing is dropped.",
                     "detail": f"After the output rules, the distinct targets of every {r['team']} territory are counted and compared with the minimum of {r['capacity']}.",
                     "example": f"A {r['team']} territory with {int(r['capacity']) - 1} targets is flagged; one with {r['capacity']} or more is not."})
    pairs = query("SELECT base_terr, mirror_terr FROM jib_aws.imm_derm_mapping")
    if pairs:
        listing = "; ".join(f"{p['base_terr']} (base) with {p['mirror_terr']} (mirror)" for p in pairs)
        docs.append({"id": f"{q}-mirror-pairs", "quarter": quarter, "stage": "OUTPUT", "rule": "IMM_DERM_MIRRORING",
                     "teams": ["200-SD"], "title": "200-SD base and mirror territory pairs",
                     "text": f"The {quarter} 200-SD mirror pairs are: {listing}."})
    vs = [r["territory"] for r in query("SELECT territory FROM jib_aws.onc_vsap_q326")]
    if vs:
        docs.append({"id": f"{q}-vsap-list", "quarter": quarter, "stage": "OUTPUT", "rule": "ONC_VSAP_REMOVAL",
                     "teams": sorted({t[:6] for t in vs}), "title": f"{quarter} ONC VSAP territories",
                     "text": f"The {quarter} ONC VSAP territories, removed from the final output, are: {', '.join(vs)}."})
    tt = query("""SELECT team_id, string_agg(customer_type, ' and ' ORDER BY customer_type) AS types, max(going_live) AS live
                  FROM jib_aws.team_type GROUP BY 1 ORDER BY 1""")
    for r in tt:
        live = "is processed" if r["live"] == "YES" else "is not processed (not going live)"
        docs.append({"id": f"{q}-team-{r['team_id']}", "quarter": quarter, "stage": "OVERVIEW", "rule": "TEAM",
                     "teams": [r["team_id"]], "title": f"{r['team_id']} team setup",
                     "text": f"In {quarter}, {r['team_id']} {live} and covers {r['types']} customers.",
                     "detail": f"team_type defines which customer types each team covers. {r['team_id']} covers {r['types']} customers"
                               f"{' and goes through the full pipeline this quarter' if r['live'] == 'YES' else ' but is not processed this quarter'}.",
                     "example": f"A {r['team_id']} question about {'an HCP' if 'PROF' in r['types'] else 'an account'} is traced through every step of the {quarter} pipeline."})
    return docs


def main():
    docs = []
    files = sorted(glob.glob(os.path.join(ROOT, "knowledge", "rules_*.yaml")))
    if not files:
        sys.exit("No knowledge/rules_*.yaml files found.")
    for path in files:
        with open(path, encoding="utf-8") as f:
            kb = yaml.safe_load(f)
        quarter = kb["quarter"]
        docs += [{**r, "quarter": quarter, "teams": r.get("teams", ["ALL"])} for r in kb["rules"]]
        if quarter == "Q3'26":   # the loaded pipeline tables are Q3'26
            docs += table_docs(quarter)
        print(f"{os.path.basename(path)}: quarter {quarter}")
    # rule documents (SOPs, Word/PDF exports saved as .pdf/.md/.txt) loaded and split with LangChain
    chunks = load_rule_documents(os.path.join(ROOT, "knowledge", "docs"))
    for i, ch in enumerate(chunks):
        m = ch.metadata
        teams = [t.strip() for t in str(m.get("teams", "ALL")).split(",")]
        docs.append({"id": f"doc-{m.get('source', 'doc')}-{i}", "quarter": m.get("quarter", "Q3'26"), "stage": "DOCUMENT",
                     "rule": "SOP", "teams": teams, "title": f"{m.get('title', m.get('source'))} (part {i + 1})",
                     "text": ch.page_content.strip()})
    print(f"Rule documents: {len(chunks)} chunks from knowledge/docs")
    n = vectors.index_rules(docs)
    print(f"Indexed {n} rule entries into ChromaDB ({vectors.provider_note()}).")
    hits = vectors.search_rules("why was an NR HCP dropped when it is also a target in NSS", "Q3'26", "106-NR", k=2)
    print("Test search:", [h["title"] for h in hits])


if __name__ == "__main__":
    main()
