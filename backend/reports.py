"""Excel (OpenPyXL) and PDF (ReportLab) attendance report generators."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _build_summary_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    present = sum(1 for r in records if r.get("status") == "PRESENT")
    late = sum(1 for r in records if r.get("status") == "LATE")
    absent = sum(1 for r in records if r.get("status") == "ABSENT")
    attended = present + late
    pct = round((attended / total) * 100.0, 2) if total > 0 else 0.0
    return {
        "total": total,
        "present": present,
        "late": late,
        "absent": absent,
        "attendance_pct": pct,
    }


def generate_excel_report(
    records: list[dict[str, Any]],
    title: str = "SmartAttend AI Attendance Report",
    filters_summary: str = "All Records",
) -> io.BytesIO:
    """Generate a styled multi-sheet Excel workbook in memory."""
    stats = _build_summary_stats(records)
    rows = []
    for r in records:
        sim = r.get("similarity_score")
        rows.append(
            {
                "USN": r.get("usn", ""),
                "Student Name": r.get("student_name", ""),
                "Department": r.get("department_code", r.get("department_name", "")),
                "Semester": r.get("semester", ""),
                "Section": r.get("section", ""),
                "Subject Code": r.get("subject_code", ""),
                "Subject Name": r.get("subject_name", ""),
                "Faculty": r.get("faculty_name", ""),
                "Date": str(r.get("attendance_date", "")),
                "Time": str(r.get("attendance_time", "")),
                "Status": r.get("status", ""),
                "Method": r.get("marking_method", ""),
                "Similarity Score": round(float(sim), 4) if sim is not None else "",
                "Liveness Verified": "Yes" if r.get("liveness_passed") else "No",
                "Correction Reason": r.get("modification_reason") or "",
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        df = pd.DataFrame(
            columns=[
                "USN", "Student Name", "Department", "Semester", "Section",
                "Subject Code", "Subject Name", "Faculty", "Date", "Time",
                "Status", "Method", "Similarity Score", "Liveness Verified", "Correction Reason",
            ]
        )

    summary_df = pd.DataFrame(
        [
            {"Metric": "Report Title", "Value": title},
            {"Metric": "Generated At", "Value": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
            {"Metric": "Filters", "Value": filters_summary},
            {"Metric": "Total Entries", "Value": stats["total"]},
            {"Metric": "Present", "Value": stats["present"]},
            {"Metric": "Late", "Value": stats["late"]},
            {"Metric": "Absent", "Value": stats["absent"]},
            {"Metric": "Attendance Percentage (%)", "Value": stats["attendance_pct"]},
        ]
    )

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name="Summary", index=False)
        df.to_excel(writer, sheet_name="Attendance_Records", index=False)

        wb = writer.book
        header_fill = PatternFill(start_color="0F294A", end_color="0F294A", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True, size=11)
        present_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        absent_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
        late_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

        for sheet_name in ["Summary", "Attendance_Records"]:
            ws = wb[sheet_name]
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[1].height = 24

            for col_idx, col_cells in enumerate(ws.columns, start=1):
                max_len = max((len(str(c.value or "")) for c in col_cells), default=10)
                ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 40)

        ws_rec = wb["Attendance_Records"]
        status_col_idx = None
        for idx, cell in enumerate(ws_rec[1], start=1):
            if cell.value == "Status":
                status_col_idx = idx
                break
        if status_col_idx:
            for row in ws_rec.iter_rows(min_row=2):
                status_cell = row[status_col_idx - 1]
                val = str(status_cell.value or "").upper()
                if val == "PRESENT":
                    status_cell.fill = present_fill
                elif val == "ABSENT":
                    status_cell.fill = absent_fill
                elif val == "LATE":
                    status_cell.fill = late_fill

    output.seek(0)
    return output


def generate_pdf_report(
    records: list[dict[str, Any]],
    title: str = "SmartAttend AI Attendance Report",
    filters_summary: str = "All Records",
) -> io.BytesIO:
    """Generate a formatted landscape PDF attendance report using ReportLab."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=0.45 * inch,
        rightMargin=0.45 * inch,
        topMargin=0.45 * inch,
        bottomMargin=0.45 * inch,
        title=title,
    )
    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0F294A")
    light_blue = colors.HexColor("#EFF6FF")

    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Heading1"],
        fontSize=16,
        textColor=navy,
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "ReportMeta",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    cell_style = ParagraphStyle(
        "CellText",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
    )

    stats = _build_summary_stats(records)
    elements: list[Any] = [
        Paragraph(title, title_style),
        Paragraph(
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} &nbsp;|&nbsp; "
            f"Scope: {filters_summary}",
            meta_style,
        ),
    ]

    summary_data = [
        ["Total Entries", "Present", "Late", "Absent", "Attendance %"],
        [
            str(stats["total"]),
            str(stats["present"]),
            str(stats["late"]),
            str(stats["absent"]),
            f"{stats['attendance_pct']:.2f}%",
        ],
    ]
    summary_table = Table(summary_data, colWidths=[1.5 * inch] * 5)
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("BACKGROUND", (0, 1), (-1, 1), light_blue),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.extend([summary_table, Spacer(1, 14)])

    headers = [
        "USN", "Student Name", "Dept / Class", "Subject",
        "Faculty", "Date", "Time", "Status", "Method", "Similarity",
    ]
    table_rows = [headers]
    for r in records:
        sim = r.get("similarity_score")
        sim_text = f"{float(sim):.3f}" if sim is not None else "-"
        dept_cls = f"{r.get('department_code', '')} S{r.get('semester', '')}{r.get('section', '')}"
        table_rows.append(
            [
                Paragraph(str(r.get("usn", "")), cell_style),
                Paragraph(str(r.get("student_name", "")), cell_style),
                Paragraph(dept_cls, cell_style),
                Paragraph(f"{r.get('subject_code', '')} - {r.get('subject_name', '')}", cell_style),
                Paragraph(str(r.get("faculty_name", "")), cell_style),
                str(r.get("attendance_date", "")),
                str(r.get("attendance_time", "")),
                str(r.get("status", "")),
                "Face ML" if r.get("marking_method") == "FACE_RECOGNITION" else "Manual",
                sim_text,
            ]
        )

    if len(table_rows) == 1:
        table_rows.append(["No attendance records found for the selected criteria."] + [""] * 9)

    col_widths = [
        1.05 * inch, 1.45 * inch, 0.9 * inch, 1.75 * inch, 1.2 * inch,
        0.85 * inch, 0.72 * inch, 0.75 * inch, 0.7 * inch, 0.68 * inch,
    ]
    rec_table = Table(table_rows, colWidths=col_widths, repeatRows=1)
    rec_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (5, 1), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(rec_table)

    doc.build(elements)
    buffer.seek(0)
    return buffer
