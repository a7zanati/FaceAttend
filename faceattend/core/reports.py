"""Reports, statistics and export (FR-22..26) - CSV / Excel / PDF with Arabic shaping."""
from __future__ import annotations

import csv
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from .db import Database, fmt_local, iso, utcnow

STATUS_LABELS = {
    "present": ("حاضر", "Present"), "late": ("متأخر", "Late"), "absent": ("غائب", "Absent"),
    "excused": ("بعذر", "Excused"), "leave": ("إجازة", "Leave"),
}


def period_range(kind: str, today: date | None = None) -> tuple[datetime, datetime]:
    """daily | weekly | monthly | quarterly (local calendar) -> (start_local, end_local)."""
    t = today or datetime.now().date()
    if kind == "weekly":
        s = t - timedelta(days=(t.weekday() + 2) % 7)  # week starts Saturday
        e = s + timedelta(days=7)
    elif kind == "monthly":
        s = t.replace(day=1)
        e = (s + timedelta(days=32)).replace(day=1)
    elif kind == "quarterly":
        q = (t.month - 1) // 3
        s = date(t.year, q * 3 + 1, 1)
        e = date(t.year + (q == 3), (q * 3 + 3) % 12 + 1, 1)
    else:
        s, e = t, t + timedelta(days=1)
    return datetime.combine(s, datetime.min.time()).astimezone(), datetime.combine(e, datetime.min.time()).astimezone()


class ReportService:
    def __init__(self, db: Database, settings):
        self.db, self.s = db, settings

    def records(self, start_local, end_local, group_id=None, person_id=None, session_id=None, status=None, search=""):
        sql = """SELECT a.*, p.full_name, p.code, g.name AS group_name, s.name AS session_name, s.start_at
                 FROM attendance a JOIN persons p ON p.id=a.person_id JOIN sessions s ON s.id=a.session_id
                 LEFT JOIN groups g ON g.id=p.group_id WHERE s.start_at >= ? AND s.start_at < ?"""
        args: list = [iso(start_local), iso(end_local)]
        for col, val in (("p.group_id", group_id), ("a.person_id", person_id), ("a.session_id", session_id), ("a.status", status)):
            if val:
                sql += f" AND {col}=?"
                args.append(val)
        if search:
            sql += " AND (p.full_name LIKE ? OR p.code LIKE ?)"
            args += [f"%{search}%"] * 2
        return self.db.q(sql + " ORDER BY s.start_at DESC, p.full_name", args)

    def summary(self, start_local, end_local, group_id=None, person_id=None):
        rows = self.records(start_local, end_local, group_id, person_id)
        agg: dict[int, dict] = {}
        for r in rows:
            a = agg.setdefault(r["person_id"], {"person_id": r["person_id"], "full_name": r["full_name"], "code": r["code"],
                                                "group_name": r["group_name"] or "", "total": 0, "present": 0, "late": 0,
                                                "absent": 0, "excused": 0, "leave": 0})
            a["total"] += 1
            a[r["status"]] += 1
        limit = self.s.f("absence_alert_percent")
        out = []
        for a in agg.values():
            t = max(1, a["total"])
            a["attendance_pct"] = round(100 * (a["present"] + a["late"]) / t, 1)
            a["absence_pct"] = round(100 * a["absent"] / t, 1)
            a["late_pct"] = round(100 * a["late"] / t, 1)
            a["alert"] = a["absence_pct"] > limit
            out.append(a)
        return sorted(out, key=lambda x: x["full_name"])

    def dashboard(self):
        s, e = period_range("daily")
        today = self.db.q("""SELECT a.status, COUNT(*) n FROM attendance a JOIN sessions s ON s.id=a.session_id
                             WHERE s.start_at >= ? AND s.start_at < ? GROUP BY a.status""", (iso(s), iso(e)))
        counts = {r["status"]: r["n"] for r in today}
        events = self.db.scalar("SELECT COUNT(*) FROM security_events WHERE timestamp >= ?", (iso(s),), 0)
        week = []
        for k in range(6, -1, -1):
            d0 = s - timedelta(days=k)
            d1 = d0 + timedelta(days=1)
            n = self.db.scalar("""SELECT COUNT(*) FROM attendance a JOIN sessions s ON s.id=a.session_id
                                  WHERE s.start_at >= ? AND s.start_at < ? AND a.status IN ('present','late')""",
                               (iso(d0), iso(d1)), 0)
            week.append((d0.strftime("%m-%d"), n))
        persons = self.db.scalar("SELECT COUNT(*) FROM persons WHERE status='active'", default=0)
        return {"present": counts.get("present", 0) + counts.get("late", 0), "late": counts.get("late", 0),
                "absent": counts.get("absent", 0), "events": events, "week": week, "persons": persons}


# ------------------------------------------------------------------ export
def _ar(text: str) -> str:
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(str(text)))
    except Exception:
        return str(text)


def export_csv(path: Path, headers: list[str], rows: list[list]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def export_xlsx(path: Path, title: str, org: str, headers: list[str], rows: list[list], rtl=True) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    ws.sheet_view.rightToLeft = rtl
    ws.append([org or ""])
    ws.append([title])
    ws.append([datetime.now().strftime("%Y-%m-%d %H:%M")])
    ws.append([])
    ws.append(headers)
    for c in ws[5]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5597")
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append(list(r))
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"].font = Font(bold=True, size=12)
    for i, h in enumerate(headers, start=1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:500]]) + 2
        ws.column_dimensions[ws.cell(row=5, column=i).column_letter].width = min(45, width)
    wb.save(path)


def _font() -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    candidates = [os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts", n) for n in ("tahoma.ttf", "arial.ttf", "segoeui.ttf")]
    candidates += ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for c in candidates:
        if os.path.exists(c):
            try:
                pdfmetrics.registerFont(TTFont("AppFont", c))
                return "AppFont"
            except Exception:
                continue
    return "Helvetica"


def export_pdf(path: Path, title: str, org: str, headers: list[str], rows: list[list], rtl=True, logo: str = "") -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    font = _font()
    fx = _ar if rtl else str
    doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    st = ParagraphStyle("t", fontName=font, fontSize=15, alignment=2 if rtl else 0, leading=20)
    st2 = ParagraphStyle("s", fontName=font, fontSize=10, alignment=2 if rtl else 0)
    story = []
    if logo and os.path.exists(logo):
        story.append(Image(logo, width=60, height=60))
    if org:
        story.append(Paragraph(fx(org), st))
    story.append(Paragraph(fx(title), st))
    story.append(Paragraph(datetime.now().strftime("%Y-%m-%d %H:%M"), st2))
    story.append(Spacer(1, 10))
    hdr = [fx(h) for h in headers]
    body = [[fx(c) for c in r] for r in rows]
    if rtl:
        hdr = hdr[::-1]
        body = [r[::-1] for r in body]
    t = Table([hdr] + body, repeatRows=1)
    t.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 8),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F5597")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F2F2")]),
                           ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
    story.append(t)
    doc.build(story)
