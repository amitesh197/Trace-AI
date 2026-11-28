"""Downloadable reports: Excel (openpyxl) and PDF (reportlab), generated on the server."""
import datetime as dt
import io

import pandas as pd

NAVY, TEAL = "#0B192C", "#0E7490"


def excel(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, d in sheets.items():
            d.to_excel(xw, sheet_name=name[:31], index=False)
            ws = xw.sheets[name[:31]]
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in list(col)[:300])
                ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 60)
            ws.freeze_panes = "A2"
    return buf.getvalue()


def pdf(title: str, subtitle: str, sections: list[tuple[str, object]]) -> bytes:
    """sections: (heading, text | DataFrame)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=title)
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], textColor=colors.HexColor(NAVY), alignment=0, fontSize=20, spaceAfter=4)
    sub = ParagraphStyle("sub", parent=ss["Normal"], textColor=colors.HexColor("#5B6B80"), fontSize=9.5, spaceAfter=10)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=colors.HexColor(TEAL), fontSize=12.5, spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("b", parent=ss["Normal"], fontSize=9.5, leading=13)
    cell = ParagraphStyle("c", parent=ss["Normal"], fontSize=7.8, leading=9.5)
    story = [Paragraph(title, h1), Paragraph(f"{subtitle} &nbsp;·&nbsp; generated {dt.datetime.now():%d %b %Y %H:%M}", sub)]
    for heading, content in sections:
        story.append(Paragraph(heading, h2))
        if isinstance(content, pd.DataFrame):
            d = content.head(200).fillna("").astype(str)
            data = [[Paragraph(f"<b>{c}</b>", cell) for c in d.columns]] + [[Paragraph(v[:160], cell) for v in row] for row in d.values.tolist()]
            t = Table(data, repeatRows=1)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF4")),
                                   ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")])]))
            story.append(t)
        else:
            for para in str(content).split("\n\n"):
                story.append(Paragraph(para.replace("\n", "<br/>"), body))
                story.append(Spacer(1, 3))
    doc.build(story)
    return buf.getvalue()


def whatif_frames(result: dict) -> dict[str, pd.DataFrame]:
    comp = pd.DataFrame(result["comparison"])
    acts, effs, terrs = [], [], []
    for s in result["scenarios"]:
        for a in s["actions"]:
            acts.append({"scenario": s["name"], "action": a["action"], "jnj_id": a["jnj_id"], "name": a.get("name"),
                         "territory": a["territory"], "outcome": a["outcome"], "rule": a.get("rule", ""), "reason": a["reason"],
                         "next_quarter_warnings": "; ".join(w["text"] for w in a.get("warnings", []))})
        for e in s["effects"]:
            effs.append({"scenario": s["name"], **{k: e[k] for k in ("jnj_id", "name", "label", "change", "because")}})
        for t in s["territories"]:
            terrs.append({"scenario": s["name"], **{k: t[k] for k in ("label", "targets_before", "targets_after", "capacity",
                                                                        "under_capacity_before", "under_capacity_after")}})
    return {"Comparison": comp, "Actions": pd.DataFrame(acts), "Other territories": pd.DataFrame(effs),
            "Territory targets": pd.DataFrame(terrs)}
