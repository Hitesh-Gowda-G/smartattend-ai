"""Tests for Excel (OpenPyXL) and PDF (ReportLab) attendance report generation."""

from __future__ import annotations

import openpyxl

from backend.reports import generate_excel_report, generate_pdf_report


SAMPLE_RECORDS = [
    {
        "usn": "1SI23CS001",
        "student_name": "Aarav Mehta",
        "department_code": "CSE",
        "semester": 5,
        "section": "A",
        "subject_code": "CS501",
        "subject_name": "Machine Learning & Vision",
        "faculty_name": "Dr. Rajesh Sharma",
        "attendance_date": "2026-12-01",
        "attendance_time": "09:15:00",
        "status": "PRESENT",
        "marking_method": "FACE_RECOGNITION",
        "similarity_score": 0.7421,
        "liveness_passed": 1,
        "modification_reason": None,
    },
    {
        "usn": "1SI23CS002",
        "student_name": "Priya Nair",
        "department_code": "CSE",
        "semester": 5,
        "section": "A",
        "subject_code": "CS501",
        "subject_name": "Machine Learning & Vision",
        "faculty_name": "Dr. Rajesh Sharma",
        "attendance_date": "2026-12-01",
        "attendance_time": "10:05:00",
        "status": "ABSENT",
        "marking_method": "MANUAL",
        "similarity_score": None,
        "liveness_passed": 0,
        "modification_reason": "Auto-marked absent when session closed",
    },
]


def test_generate_excel_report():
    buf = generate_excel_report(SAMPLE_RECORDS, title="Test Attendance Report", filters_summary="Unit Test")
    wb = openpyxl.load_workbook(buf)
    assert "Summary" in wb.sheetnames
    assert "Attendance_Records" in wb.sheetnames
    ws = wb["Attendance_Records"]
    assert ws.max_row == 3  # Header + 2 rows
    assert ws.cell(row=2, column=1).value == "1SI23CS001"
    assert ws.cell(row=3, column=11).value == "ABSENT"


def test_generate_pdf_report():
    buf = generate_pdf_report(SAMPLE_RECORDS, title="Test PDF Report", filters_summary="Unit Test")
    raw = buf.read()
    assert raw.startswith(b"%PDF-")
    assert len(raw) > 1000
