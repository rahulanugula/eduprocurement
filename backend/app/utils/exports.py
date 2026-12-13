import io
from datetime import datetime, timezone
from typing import Any, List
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_excel_report(title: str, headers: List[str], rows: List[List[Any]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title[:31]

    # Title banner
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, len(headers)))
    title_cell = ws.cell(row=1, column=1, value=f"EduProcure (Prakriti School) — {title}")
    title_cell.font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    title_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.cell(row=2, column=1, value=f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | Total Records: {len(rows)}")
    ws.cell(row=2, column=1).font = Font(italic=True, size=9, color="475569")

    # Headers
    header_fill = PatternFill(start_color="1D49F5", end_color="1D49F5", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=10)
    for col_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="left", vertical="center")

    # Data rows
    for r_idx, row in enumerate(rows, start=5):
        for c_idx, val in enumerate(row, start=1):
            ws.cell(row=r_idx, column=c_idx, value=str(val) if isinstance(val, (list, dict)) else val)

    # Auto-width
    for col_idx in range(1, len(headers) + 1):
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        max_len = max([len(str(ws.cell(row=r, column=col_idx).value or "")) for r in range(4, len(rows) + 5)], default=12)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def generate_pdf_report(title: str, headers: List[str], rows: List[List[Any]]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=28, bottomMargin=24)
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph(f"<b>EduProcure — Prakriti School Procurement ERP</b>", styles["Title"]))
    elements.append(Paragraph(f"<b>Report:</b> {title} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Generated:</b> {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Rows:</b> {len(rows)}", styles["Normal"]))
    elements.append(Spacer(1, 12))

    # Truncate long cells so ReportLab table stays clean
    table_data = [headers]
    for r in rows[:300]:
        table_data.append([Paragraph(str(val)[:120], styles["BodyText"]) for val in r])

    col_count = max(1, len(headers))
    avail_width = 790.0
    col_widths = [avail_width / col_count] * col_count

    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("FONTSIZE", (0, 1), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(tbl)
    doc.build(elements)
    buf.seek(0)
    return buf.getvalue()
