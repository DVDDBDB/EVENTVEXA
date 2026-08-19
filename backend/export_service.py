"""Attendee list exports: CSV, Excel (.xlsx) and PDF."""
import io
import csv

import openpyxl
from openpyxl.styles import Font, PatternFill
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

COLUMNS = [("name", "Name"), ("contact", "Contact"), ("category", "Category"),
           ("payment", "Payment"), ("checked_in", "Checked in"), ("rsvp", "RSVP"),
           ("event", "Event"), ("occurrence", "Show"), ("created_at", "Added")]


def _cell(a, key):
    v = a.get(key, "")
    if key == "checked_in":
        return "Yes" if v else "No"
    if key == "created_at" and v:
        return str(v)[:10]
    return "" if v is None else str(v)


def _rows(attendees):
    return [[_cell(a, k) for k, _ in COLUMNS] for a in attendees]


def to_csv(attendees) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([lbl for _, lbl in COLUMNS])
    w.writerows(_rows(attendees))
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(attendees) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Attendees"
    ws.append([lbl for _, lbl in COLUMNS])
    head_fill = PatternFill("solid", fgColor="1D3557")
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
    for r in _rows(attendees):
        ws.append(r)
    for i, (_, lbl) in enumerate(COLUMNS, start=1):
        width = max(len(lbl), *(len(row[i - 1]) for row in _rows(attendees))) if attendees else len(lbl)
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = min(40, width + 4)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(attendees, title="Attendees") -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=14 * mm, bottomMargin=12 * mm,
                            leftMargin=10 * mm, rightMargin=10 * mm, title=title)
    styles = getSampleStyleSheet()
    elems = [Paragraph(f"<b>{title}</b>", styles["Title"]),
             Paragraph(f"{len(attendees)} attendee(s)", styles["Normal"]), Spacer(1, 8)]
    data = [[lbl for _, lbl in COLUMNS]] + _rows(attendees)
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1D3557")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D8DEE9")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F6FA")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elems.append(t)
    doc.build(elems)
    return buf.getvalue()


# ---- Generic table export (headers + rows) ----
def export_table(headers, rows, fmt="csv", title="Export") -> bytes:
    fmt = (fmt or "csv").lower()
    if fmt in ("xlsx", "excel"):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = title[:28]
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1D3557")
        for r in rows:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    if fmt == "pdf":
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=14 * mm, bottomMargin=12 * mm,
                                leftMargin=10 * mm, rightMargin=10 * mm, title=title)
        styles = getSampleStyleSheet()
        data = [headers] + rows
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1D3557")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D8DEE9")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F6FA")]),
        ]))
        doc.build([Paragraph(f"<b>{title}</b>", styles["Title"]), Spacer(1, 8), t])
        return buf.getvalue()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")
