"""End-to-end MySQL integration tests (requires configured MySQL connection in .env)."""

from __future__ import annotations

import pytest
from app import create_app
from database.db import execute_query, get_connection
from database.init_db import init_schema, seed_reference_data
from backend.services.attendance_service import (
    correct_attendance,
    mark_face_attendance,
    start_attendance_session,
    stop_attendance_session,
)


def _mysql_available() -> bool:
    try:
        conn = get_connection(use_database=False)
        conn.close()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _mysql_available(),
    reason="MySQL server credentials not configured in .env for live DB integration test",
)


def test_full_mysql_workflow():
    init_schema()
    seed_reference_data()

    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False})
    client = app.test_client()

    # 1. Admin login
    res = client.post("/api/auth/login", json={"identifier": "admin", "password": "Admin@123"})
    assert res.status_code == 200
    assert res.get_json()["user"]["role"] == "ADMIN"

    # 2. Create an isolated temporary student under CSE Sem 5 Sec A for testing
    dept = execute_query("SELECT id FROM departments WHERE code = 'CSE' LIMIT 1", fetch_one=True)
    assert dept is not None
    test_usn = "TEST_WF_001"
    existing_test = execute_query("SELECT id, user_id FROM students WHERE usn = %s", (test_usn,), fetch_one=True)
    if existing_test:
        execute_query("DELETE FROM users WHERE id = %s", (existing_test["user_id"],), commit=True)

    create_res = client.post(
        "/api/admin/students",
        json={
            "full_name": "Workflow Test Student",
            "usn": test_usn,
            "email": "workflow.test@smartattend.ai",
            "phone": "+91-9000000001",
            "department_id": dept["id"],
            "semester": 5,
            "section": "A",
            "password": "Student@123",
        },
    )
    assert create_res.status_code == 201
    temp_student_id = create_res.get_json()["id"]

    # Verify students listed without password hashes or embeddings
    stu_res = client.get("/api/admin/students")
    assert stu_res.status_code == 200
    students = stu_res.get_json()["students"]
    assert len(students) >= 1
    assert "password_hash" not in students[0]

    # Verify faculty listing and update works cleanly
    fac_list = client.get("/api/admin/faculty").get_json()["faculty"]
    assert len(fac_list) >= 1
    f0 = fac_list[0]
    upd_fac = client.put(
        f"/api/admin/faculty/{f0['id']}",
        json={
            "full_name": f0["full_name"],
            "username": f0["username"],
            "employee_code": f0["employee_code"],
            "email": f0["email"],
            "department_id": f0["department_id"],
            "designation": f0["designation"],
            "phone": f0["phone"] or "+91-9845011122",
        },
    )
    assert upd_fac.status_code == 200

    # Verify bulk class subject assignment by year, dept, sem, section
    assign_res = client.post(
        "/api/admin/classes/assign-subjects",
        json={
            "academic_year": "2026-27",
            "department_id": dept["id"],
            "semester": 5,
            "section": "A",
            "replace_mismatched": True,
        },
    )
    assert assign_res.status_code == 200
    assert assign_res.get_json()["subjects_count"] >= 1

    # 3. Faculty login & start session
    client.post("/api/auth/logout")
    fac_res = client.post("/api/auth/login", json={"identifier": "faculty1", "password": "Faculty@123"})
    assert fac_res.status_code == 200
    fac_user = fac_res.get_json()["user"]

    # Test warmup endpoint
    warm_res = client.post("/api/face/warmup")
    assert warm_res.status_code == 200
    assert warm_res.get_json()["ready"] is True

    sub = execute_query("SELECT id FROM subjects WHERE faculty_id = %s LIMIT 1", (fac_user["faculty_id"],), fetch_one=True)
    assert sub is not None

    # Verify faculty can view enrolled students filtered by assigned subject
    fac_stu_res = client.get(f"/api/faculty/students?subject_id={sub['id']}")
    assert fac_stu_res.status_code == 200
    fac_students = fac_stu_res.get_json()["students"]
    assert any(s["usn"] == test_usn for s in fac_students)
    assert all("password_hash" not in s for s in fac_students)

    sess_obj = start_attendance_session(
        faculty_id=fac_user["faculty_id"],
        subject_id=sub["id"],
        notes="Integration Test Session",
        actor_user_id=fac_user["id"],
        actor_role="FACULTY",
    )

    try:
        # 4. Attendance marking + duplicate prevention
        m1 = mark_face_attendance(sess_obj["id"], temp_student_id, similarity_score=0.81, liveness_passed=True)
        assert m1["status"] == "MARKED_PRESENT"
        m2 = mark_face_attendance(sess_obj["id"], temp_student_id, similarity_score=0.82, liveness_passed=True)
        assert m2["status"] == "ALREADY_MARKED"
        assert m2["already_marked"] is True

        # 5. Manual correction + audit log
        corr = correct_attendance(
            session_id=sess_obj["id"],
            student_id=temp_student_id,
            new_status="LATE",
            reason="Entered 10 minutes after start",
            actor_user_id=fac_user["id"],
            actor_role="FACULTY",
            faculty_id=fac_user["faculty_id"],
        )
        assert corr["status"] == "LATE"

        # 6. Close session (marks unmarked enrolled students ABSENT)
        closed = stop_attendance_session(
            session_id=sess_obj["id"],
            actor_user_id=fac_user["id"],
            actor_role="FACULTY",
            faculty_id=fac_user["faculty_id"],
        )
        assert closed["status"] == "CLOSED"

        # 7. Student login & report download
        client.post("/api/auth/logout")
        s_login = client.post("/api/auth/login", json={"identifier": test_usn, "password": "Student@123"})
        assert s_login.status_code == 200
        dash = client.get("/api/student/dashboard")
        assert dash.status_code == 200
        assert dash.get_json()["overall"]["total_sessions"] >= 1
        assert client.get("/api/reports/attendance/excel").status_code == 200
        assert client.get("/api/reports/attendance/pdf").status_code == 200
    finally:
        # Clean up temporary test session & temporary student
        execute_query("DELETE FROM attendance_sessions WHERE id = %s", (sess_obj["id"],), commit=True)
        temp_row = execute_query("SELECT user_id FROM students WHERE id = %s", (temp_student_id,), fetch_one=True)
        if temp_row:
            execute_query("DELETE FROM users WHERE id = %s", (temp_row["user_id"],), commit=True)
