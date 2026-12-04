"""Role-scoped Excel and PDF attendance report download endpoints."""

from __future__ import annotations

from datetime import datetime

from flask import Blueprint, request, send_file

from backend.reports import generate_excel_report, generate_pdf_report
from backend.security import current_user, log_audit, login_required
from backend.services.attendance_service import get_attendance_records

report_bp = Blueprint("report_api", __name__)


def _scoped_filters_for_user(user: dict) -> tuple[dict, str]:
    """Enforce role-based filtering so faculty/students only export authorized records."""
    filters: dict = {
        "usn": request.args.get("usn"),
        "department_id": request.args.get("department_id", type=int),
        "semester": request.args.get("semester", type=int),
        "subject_id": request.args.get("subject_id", type=int),
        "session_id": request.args.get("session_id", type=int),
        "status": request.args.get("status"),
        "date_from": request.args.get("date_from"),
        "date_to": request.args.get("date_to"),
        "search": request.args.get("search"),
    }
    role = user.get("role", "")
    scope_desc = "System-wide"

    if role == "FACULTY":
        filters["faculty_id"] = user.get("faculty_id")
        scope_desc = f"Faculty ({user.get('full_name')})"
    elif role == "STUDENT":
        filters["student_id"] = user.get("student_id")
        filters.pop("usn", None)
        filters.pop("department_id", None)
        filters.pop("semester", None)
        scope_desc = f"Student ({user.get('usn')})"

    parts = [scope_desc]
    if filters.get("date_from"):
        parts.append(f"From {filters['date_from']}")
    if filters.get("date_to"):
        parts.append(f"To {filters['date_to']}")
    if filters.get("status"):
        parts.append(f"Status: {filters['status']}")
    return filters, " | ".join(parts)


@report_bp.get("/api/reports/attendance/excel")
@login_required
def export_excel() -> object:
    user = current_user()
    filters, scope_desc = _scoped_filters_for_user(user)
    records = get_attendance_records(filters, limit=5000)
    buf = generate_excel_report(
        records,
        title="SmartAttend AI - Attendance Report",
        filters_summary=scope_desc,
    )
    log_audit(
        action="REPORT_EXPORT_EXCEL",
        target_table="attendance",
        new_value={"rows": len(records), "scope": scope_desc},
    )
    filename = f"smartattend_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )


@report_bp.get("/api/reports/attendance/pdf")
@login_required
def export_pdf() -> object:
    user = current_user()
    filters, scope_desc = _scoped_filters_for_user(user)
    records = get_attendance_records(filters, limit=2000)
    buf = generate_pdf_report(
        records,
        title="SmartAttend AI - Attendance Report",
        filters_summary=scope_desc,
    )
    log_audit(
        action="REPORT_EXPORT_PDF",
        target_table="attendance",
        new_value={"rows": len(records), "scope": scope_desc},
    )
    filename = f"smartattend_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    return send_file(
        buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )
