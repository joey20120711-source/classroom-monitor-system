# -*- coding: utf-8 -*-
"""Automated end-of-class report generator: Excel (.xlsx), PDF (.pdf), and Word (.docx).

Includes:
  - Attendance roster (Present / Absent + Check-in time)
  - Classroom focus-rate curve over time (embedded chart in Excel & vector chart in PDF)
  - Behavior statistics summary & complete anomaly timeline with cropped snapshots
"""

from __future__ import annotations

from collections import Counter
import datetime
import os

from core.i18n import tr
from core.paths import reports_dir_path


def _mode_label(cfg: dict) -> str:
    return {
        "exam": tr(cfg, "mode_exam"),
        "class": tr(cfg, "mode_class"),
        "rollcall": tr(cfg, "mode_rollcall"),
    }.get(cfg.get("mode", "exam"), "")


def _avg_focus(focus_series: list[dict]) -> float:
    if not focus_series:
        return 100.0
    return round(sum(p.get("focus_rate", 100.0) for p in focus_series) / len(focus_series), 1)


def generate_excel_report(rows: list[dict], attendance_rows: list[dict],
                          focus_series: list[dict], cfg: dict,
                          out_dir: str | None = None) -> str | None:
    """Export multi-sheet Excel report (.xlsx) with Focus Curve LineChart."""
    rep_dir = out_dir or reports_dir_path(cfg)
    os.makedirs(rep_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(rep_dir, f"classroom_report_{stamp}.xlsx")

    try:
        from openpyxl import Workbook
        from openpyxl.chart import LineChart, Reference
        from openpyxl.styles import Alignment, Font, PatternFill
    except Exception:
        return None

    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="1D1D1F")
    header_font = Font(name="Microsoft YaHei UI", size=10, bold=True, color="FFFFFF")
    title_font = Font(name="Microsoft YaHei UI", size=14, bold=True, color="1D1D1F")
    body_font = Font(name="Microsoft YaHei UI", size=10, color="1D1D1F")
    green_fill = PatternFill("solid", fgColor="E8F8EE")
    red_fill = PatternFill("solid", fgColor="FDECEC")

    # ---- Sheet 1: Summary & Focus Curve ----
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum["A1"] = tr(cfg, "rep_title")
    ws_sum["A1"].font = title_font
    ws_sum["A2"] = tr(cfg, "rep_mode", _mode_label(cfg), len(rows))
    ws_sum["A3"] = f"{tr(cfg, 'lbl_focus_rate')}: {_avg_focus(focus_series)}%"
    ws_sum["A3"].font = Font(name="Microsoft YaHei UI", size=11, bold=True, color="007AFF")

    ws_sum.append([])
    ws_sum.append([tr(cfg, "rep_col_time"), f"{tr(cfg, 'lbl_focus_rate')} (%)", tr(cfg, "lbl_people")])
    for cell in ws_sum[5]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    points = focus_series or [{"time": datetime.datetime.now().strftime("%H:%M:%S"), "focus_rate": 100.0, "faces": 0}]
    for pt in points:
        ws_sum.append([pt["time"], pt["focus_rate"], pt.get("faces", 0)])

    chart = LineChart()
    chart.title = tr(cfg, "lbl_focus_rate")
    chart.y_axis.title = "%"
    chart.y_axis.scaling.min = 0
    chart.y_axis.scaling.max = 100
    chart.x_axis.title = tr(cfg, "rep_col_time")
    chart.style = 10
    chart.width = 18
    chart.height = 9
    data_ref = Reference(ws_sum, min_col=2, min_row=5, max_row=5 + len(points))
    cats_ref = Reference(ws_sum, min_col=1, min_row=6, max_row=5 + len(points))
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    ws_sum.add_chart(chart, "E5")

    for col, width in (("A", 16), ("B", 18), ("C", 14)):
        ws_sum.column_dimensions[col].width = width

    # ---- Sheet 2: Anomaly Timeline ----
    ws_ev = wb.create_sheet("Events")
    headers = [tr(cfg, "rep_col_time"), tr(cfg, "rep_col_cam"),
               tr(cfg, "rep_col_behavior"), tr(cfg, "rep_col_duration")]
    ws_ev.append(headers)
    for cell in ws_ev[1]:
        cell.fill = header_fill
        cell.font = header_font
    for r in rows:
        ws_ev.append([r.get("time", ""), r.get("cam", ""), r.get("label", ""), r.get("dur", "")])
    for col, width in (("A", 14), ("B", 14), ("C", 32), ("D", 14)):
        ws_ev.column_dimensions[col].width = width

    # ---- Sheet 3: Attendance Roster ----
    ws_att = wb.create_sheet("Attendance")
    ws_att.append([tr(cfg, "csv_name"), tr(cfg, "csv_status"), tr(cfg, "csv_time")])
    for cell in ws_att[1]:
        cell.fill = header_fill
        cell.font = header_font
    present_lbl = tr(cfg, "csv_present")
    for idx, r in enumerate(attendance_rows, start=2):
        ws_att.append([r["name"], r["status"], r["time"]])
        fill = green_fill if r["status"] == present_lbl else red_fill
        for c in range(1, 4):
            ws_att.cell(idx, c).fill = fill
            ws_att.cell(idx, c).font = body_font
    for col, width in (("A", 20), ("B", 14), ("C", 16)):
        ws_att.column_dimensions[col].width = width

    wb.save(path)
    return path


def generate_pdf_report(rows: list[dict], attendance_rows: list[dict],
                        focus_series: list[dict], cfg: dict,
                        out_dir: str | None = None) -> str | None:
    """Export minimalist Apple-style PDF report with vector Focus Curve & tables."""
    rep_dir = out_dir or reports_dir_path(cfg)
    os.makedirs(rep_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(rep_dir, f"classroom_report_{stamp}.pdf")

    try:
        from reportlab.graphics.charts.lineplots import LinePlot
        from reportlab.graphics.shapes import Drawing, String
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except Exception:
        return None

    font_name = "Helvetica"
    for cid in ("STSong-Light", "MSung-Light"):
        try:
            pdfmetrics.registerFont(UnicodeCIDFont(cid))
            font_name = cid
            break
        except Exception:
            continue

    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontName=font_name, fontSize=18,
                        textColor=colors.HexColor("#1D1D1F"), spaceAfter=6)
    h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontName=font_name, fontSize=13,
                        textColor=colors.HexColor("#007AFF"), spaceBefore=14, spaceAfter=6)
    body = ParagraphStyle("Body", parent=styles["Normal"], fontName=font_name, fontSize=10,
                          textColor=colors.HexColor("#3A3A3C"), leading=15)

    story = [
        Paragraph(tr(cfg, "rep_title"), h1),
        Paragraph(
            f"{tr(cfg, 'rep_mode', _mode_label(cfg), len(rows))}  |  "
            f"{tr(cfg, 'lbl_focus_rate')}: {_avg_focus(focus_series)}%",
            body,
        ),
        Spacer(1, 10),
    ]

    # Focus curve vector chart
    if focus_series:
        story.append(Paragraph(tr(cfg, "rep_stat"), h2))
        d = Drawing(480, 145)
        lp = LinePlot()
        lp.x = 38
        lp.y = 22
        lp.height = 105
        lp.width = 420
        pts = [(i, float(p["focus_rate"])) for i, p in enumerate(focus_series)]
        if len(pts) == 1:
            pts.append((1, pts[0][1]))
        lp.data = [pts]
        lp.lines[0].strokeColor = colors.HexColor("#007AFF")
        lp.lines[0].strokeWidth = 2.0
        lp.yValueAxis.valueMin = 0
        lp.yValueAxis.valueMax = 100
        lp.yValueAxis.valueStep = 25
        d.add(lp)
        d.add(String(38, 132, f"{tr(cfg, 'lbl_focus_rate')} (%)", fontName=font_name, fontSize=9,
                     fillColor=colors.HexColor("#6E6E73")))
        story.append(d)

    # Anomaly timeline table
    story.append(Paragraph(tr(cfg, "rep_detail"), h2))
    ev_data = [[tr(cfg, "rep_col_time"), tr(cfg, "rep_col_cam"),
                tr(cfg, "rep_col_behavior"), tr(cfg, "rep_col_duration")]]
    for r in rows[:120]:
        ev_data.append([r.get("time", ""), r.get("cam", ""), r.get("label", ""), r.get("dur", "")])
    if len(ev_data) == 1:
        ev_data.append(["—", "—", tr(cfg, "normal"), "—"])
    t_ev = Table(ev_data, colWidths=[75, 75, 250, 80])
    t_ev.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1D1D1F")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F5F7")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D2D2D7")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_ev)

    # Attendance table
    if attendance_rows:
        story.append(Paragraph(tr(cfg, "rep_attendance"), h2))
        att_data = [[tr(cfg, "csv_name"), tr(cfg, "csv_status"), tr(cfg, "csv_time")]]
        for r in attendance_rows:
            att_data.append([r["name"], r["status"], r["time"]])
        t_att = Table(att_data, colWidths=[180, 120, 180])
        t_att.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#007AFF")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F5F7")]),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D2D2D7")),
            ("PADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t_att)

    doc.build(story)
    return path


def generate_word_report(rows: list[dict], attendance_rows: list[dict],
                         focus_series: list[dict], cfg: dict,
                         out_dir: str | None = None) -> str | None:
    """Export Word (.docx) report with cropped anomaly snapshots."""
    rep_dir = out_dir or reports_dir_path(cfg)
    os.makedirs(rep_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(rep_dir, f"classroom_report_{stamp}.docx")

    try:
        import docx
        from docx.shared import Cm
    except Exception:
        return None

    doc = docx.Document()
    doc.add_heading(tr(cfg, "rep_title"), 0)
    p = doc.add_paragraph()
    p.add_run(
        f"{tr(cfg, 'rep_mode', _mode_label(cfg), len(rows))} ｜ "
        f"{tr(cfg, 'lbl_focus_rate')}：{_avg_focus(focus_series)}%"
    ).bold = True

    doc.add_heading(tr(cfg, "rep_stat"), level=1)
    cnt = Counter(r.get("label", "") for r in rows)
    for label, n in sorted(cnt.items(), key=lambda kv: -kv[1]):
        doc.add_paragraph(f"{label}：{n}", style="List Bullet")

    doc.add_heading(tr(cfg, "rep_detail"), level=1)
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for i, title in enumerate([
        tr(cfg, "rep_col_time"), tr(cfg, "rep_col_cam"),
        tr(cfg, "rep_col_behavior"), tr(cfg, "rep_col_duration"), tr(cfg, "rep_col_snap"),
    ]):
        table.rows[0].cells[i].paragraphs[0].add_run(title).bold = True

    for r in rows:
        cells = table.add_row().cells
        cells[0].text = r.get("time", "")
        cells[1].text = r.get("cam", "")
        cells[2].text = r.get("label", "")
        cells[3].text = r.get("dur", "")
        crop = r.get("crop")
        if crop and os.path.exists(crop):
            try:
                cells[4].paragraphs[0].add_run().add_picture(crop, width=Cm(3.8))
            except Exception:
                cells[4].text = tr(cfg, "rep_crop_fallback")
        else:
            cells[4].text = tr(cfg, "rep_no_crop")

    if attendance_rows:
        doc.add_heading(tr(cfg, "rep_attendance"), level=1)
        t_att = doc.add_table(rows=1, cols=3)
        t_att.style = "Table Grid"
        for i, title in enumerate([tr(cfg, "csv_name"), tr(cfg, "csv_status"), tr(cfg, "csv_time")]):
            t_att.rows[0].cells[i].paragraphs[0].add_run(title).bold = True
        for r in attendance_rows:
            c = t_att.add_row().cells
            c[0].text, c[1].text, c[2].text = r["name"], r["status"], r["time"]

    doc.save(path)
    return path


def generate_all_reports(rows: list[dict], attendance_rows: list[dict],
                         focus_series: list[dict], cfg: dict,
                         out_dir: str | None = None) -> list[str]:
    """Generate all enabled report formats (Excel, PDF, Word) and return created paths."""
    rep_cfg = cfg.get("reports") or {}
    created: list[str] = []
    if rep_cfg.get("auto_xlsx", True):
        p = generate_excel_report(rows, attendance_rows, focus_series, cfg, out_dir)
        if p:
            created.append(p)
    if rep_cfg.get("auto_pdf", True):
        p = generate_pdf_report(rows, attendance_rows, focus_series, cfg, out_dir)
        if p:
            created.append(p)
    if rep_cfg.get("auto_docx", True):
        p = generate_word_report(rows, attendance_rows, focus_series, cfg, out_dir)
        if p:
            created.append(p)
    return created
