"""Build data/handbook/hr_handbook.pdf from data/handbook/handbook.md.

* If handbook.md does not exist, a DRAFT is generated from policy_facts.json (every fact sentence verbatim).
* The owner (C) then edits handbook.md: add explanations, tables, examples. Keep every `fact` sentence word for word.
* Markdown subset: '# title', '## N. Section', '### N.N Subsection', paragraphs, '- bullets', '| tables |'.
Usage: python scripts/build_handbook.py
"""
import json
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent.parent
HB = ROOT / "data/handbook"
COMPANY = "Delta Tech Solutions"

TOP = {1: "Welcome and Scope", 2: "Working Hours and Attendance", 3: "Remote Work", 4: "Leave",
       5: "Compensation and Bonuses", 6: "Overtime", 7: "Insurance and Benefits", 8: "Probation and Performance",
       9: "Training and Development", 10: "Expenses and Travel", 11: "Code of Conduct", 12: "Information Security",
       13: "Grievances and Disciplinary Action", 14: "Resignation and Termination"}
INTRO = {
    1: ("This handbook describes the working conditions, benefits and expectations at Delta Tech Solutions. "
        "It applies to all employees from their first day. Where this handbook and a signed employment contract differ, "
        "the contract applies. Questions about any section can be sent to the HR team."),
    2: "This section explains when employees are expected to be at work and how attendance is handled.",
    3: "Remote work depends on the role, on performance and on the needs of the team.",
    4: ("Employees are entitled to several types of paid leave. The table below gives a summary; the detailed rules "
        "are in Sections 4.1 to 4.5."),
    5: "This section covers how salaries are paid and which bonuses the company offers. A summary table follows.",
    6: "Overtime is exceptional work beyond the standard hours and must be planned with the line manager.",
    7: "The company provides insurance protection and benefits as described below.",
    8: "New employees start with a probation period, and every employee is reviewed regularly.",
    9: "The company supports continuous learning for all employees.",
    10: "Employees are reimbursed for approved business expenses and travel.",
    11: "All employees are expected to act honestly and professionally.",
    12: "Protecting company and customer information is the responsibility of every employee.",
    13: "Employees can raise concerns safely. This section also describes the disciplinary process.",
    14: "This section explains how employment ends and what happens afterwards.",
}
TABLES = {
    4: ["| Leave type | Entitlement | Section |", "|---|---|---|",
        "| Annual leave | 21 working days per year (30 after 10 years of service or at age 50) | 4.1 |",
        "| Casual leave | 6 days per year | 4.2 |", "| Sick leave | up to 15 days per year | 4.3 |",
        "| Maternity leave | 4 months, fully paid | 4.4 |", "| Paternity leave | 3 working days, fully paid | 4.4 |",
        "| Marriage leave | 3 paid days | 4.5 |", "| Bereavement leave | 3 days | 4.5 |",
        "| Hajj leave | 30 calendar days, once | 4.5 |"],
    5: ["| Payment | Amount | When |", "|---|---|---|",
        "| Salary | monthly | 25th of each month |", "| Annual performance bonus | 0 to 3 months of basic salary | January |",
        "| Eid bonus | half a month of basic salary | before each Eid |", "| Referral bonus | EGP 5,000 | after the referred hire completes probation |"],
}
EXTRA_AFTER = {"4.3 Sick Leave": "See Section 4.1 for how the annual leave balance is calculated."}


def draft_markdown() -> str:
    facts = json.loads((HB / "policy_facts.json").read_text(encoding="utf-8"))
    out = [f"# {COMPANY}: Employee Handbook", ""]
    by_top: dict[int, dict[str, list[str]]] = {}
    for f in facts:
        top = int(re.match(r"(\d+)", f["section"]).group(1))
        by_top.setdefault(top, {}).setdefault(f["section"], []).append(f["fact"])
    for n in range(1, 15):
        out += [f"## {n}. {TOP[n]}", "", INTRO[n], ""]
        if n in TABLES:
            out += TABLES[n] + [""]
        for sec, items in by_top.get(n, {}).items():
            if re.match(r"\d+\.\d+", sec):
                out += [f"### {sec}", ""]
            for fact in items:
                out += [fact, ""]
            if sec in EXTRA_AFTER:
                out += [EXTRA_AFTER[sec], ""]
    return "\n".join(out)


def build_pdf(md: str, path: Path) -> None:
    font = "Helvetica"
    for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"):
        if Path(cand).exists():
            pdfmetrics.registerFont(TTFont("BodyFont", cand))
            font = "BodyFont"
            break
    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontName=font, fontSize=10.5, leading=15, spaceAfter=8)
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontName=font, fontSize=24, leading=30, spaceAfter=18)
    h2 = ParagraphStyle("h2", parent=ss["Heading1"], fontName=font, fontSize=16, spaceAfter=10, textColor=colors.HexColor("#1f4e79"))
    h3 = ParagraphStyle("h3", parent=ss["Heading2"], fontName=font, fontSize=12.5, spaceAfter=6, textColor=colors.HexColor("#1f4e79"))
    cell = ParagraphStyle("c", parent=body, fontSize=9.5, leading=12, spaceAfter=0)
    story, first_h2, table_rows = [], True, []

    def flush_table():
        nonlocal table_rows
        if table_rows:
            data = [[Paragraph(escape(c.strip()), cell) for c in r.strip("|").split("|")] for r in table_rows
                    if not set(r.replace("|", "").strip()) <= set("-: ")]
            t = Table(data, repeatRows=1, hAlign="LEFT")
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dce6f1")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            story.extend([t, Spacer(1, 10)])
            table_rows = []

    para: list[str] = []

    def flush_para():
        nonlocal para
        if para:
            story.append(Paragraph(escape(" ".join(para)), body))
            para = []

    for line in md.splitlines():
        s = line.rstrip()
        if s.startswith("|"):
            flush_para()
            table_rows.append(s)
            continue
        flush_table()
        if s.startswith("# "):
            flush_para()
            story.append(Paragraph(escape(s[2:]), h1))
            story.append(Paragraph(f"Employee Handbook | Internal policy document | Version 1.0 | {COMPANY}", body))
        elif s.startswith("## "):
            flush_para()
            if not first_h2:
                story.append(PageBreak())
            first_h2 = False
            story.append(Paragraph(escape(s[3:]), h2))
        elif s.startswith("### "):
            flush_para()
            story.append(Paragraph(escape(s[4:]), h3))
        elif s.startswith("- "):
            flush_para()
            story.append(Paragraph("&bull; " + escape(s[2:]), body))
        elif not s.strip():
            flush_para()
        else:
            para.append(s.strip())
    flush_para()
    flush_table()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(font, 8.5)
        canvas.drawString(2 * cm, 1.2 * cm, f"{COMPANY} - Employee Handbook")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm,
                      bottomMargin=2 * cm, title=f"{COMPANY} Employee Handbook").build(story, onFirstPage=footer, onLaterPages=footer)


def main():
    md_path = HB / "handbook.md"
    if not md_path.exists():
        md_path.write_text(draft_markdown(), encoding="utf-8")
        print("Draft handbook.md generated from policy_facts.json. Edit it, then re-run this script.")
    build_pdf(md_path.read_text(encoding="utf-8"), HB / "hr_handbook.pdf")
    print("Built", HB / "hr_handbook.pdf")


if __name__ == "__main__":
    main()
