"""Attendance session management, ML marking, duplicate prevention, and manual correction."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

import pymysql

from backend.security import log_audit
from database.db import db_cursor, execute_query


def build_attendance_filters(filters: dict[str, Any]) -> tuple[str, list[Any]]:
    """Build parameterized WHERE clause for attendance queries."""
    clauses: list[str] = ["1=1"]
    params: list[Any] = []

    if filters.get("student_id"):
        clauses.append("a.student_id = %s")
        params.append(int(filters["student_id"]))
    if filters.get("usn"):
        clauses.append("a.usn LIKE %s")
        params.append(f"%{str(filters['usn']).strip()}%")
    if filters.get("department_id"):
        clauses.append("st.department_id = %s")
        params.append(int(filters["department_id"]))
    if filters.get("semester"):
        clauses.append("st.semester = %s")
        params.append(int(filters["semester"]))
    if filters.get("section"):
        clauses.append("st.section = %s")
        params.append(str(filters["section"]).strip())
    if filters.get("subject_id"):
        clauses.append("a.subject_id = %s")
        params.append(int(filters["subject_id"]))
    if filters.get("faculty_id"):
        clauses.append("a.faculty_id = %s")
        params.append(int(filters["faculty_id"]))
    if filters.get("session_id"):
        clauses.append("a.session_id = %s")
        params.append(int(filters["session_id"]))
    if filters.get("status"):
        clauses.append("a.status = %s")
        params.append(str(filters["status"]).strip().upper())
    if filters.get("date_from"):
        clauses.append("a.attendance_date >= %s")
        params.append(str(filters["date_from"]).strip())
    if filters.get("date_to"):
        clauses.append("a.attendance_date <= %s")
        params.append(str(filters["date_to"]).strip())
    if filters.get("search"):
        q = f"%{str(filters['search']).strip()}%"
        clauses.append("(a.usn LIKE %s OR st.full_name LIKE %s OR sub.code LIKE %s OR sub.name LIKE %s)")
        params.extend([q, q, q, q])

    return " AND ".join(clauses), params


def get_attendance_records(filters: Optional[dict[str, Any]] = None, limit: int = 500) -> list[dict[str, Any]]:
    """Query detailed attendance records with joined student, subject, faculty, and department data."""
    where_sql, params = build_attendance_filters(filters or {})
    sql = f"""
        SELECT
            a.id,
            a.session_id,
            sess.session_code,
            a.student_id,
            a.usn,
            st.full_name AS student_name,
            st.semester,
            st.section,
            st.profile_photo_path,
            d.code AS department_code,
            d.name AS department_name,
            a.subject_id,
            sub.code AS subject_code,
            sub.name AS subject_name,
            a.faculty_id,
            fu.full_name AS faculty_name,
            DATE_FORMAT(a.attendance_date, '%%Y-%%m-%%d') AS attendance_date,
            TIME_FORMAT(a.attendance_time, '%%H:%%i:%%s') AS attendance_time,
            a.status,
            a.marking_method,
            a.similarity_score,
            a.liveness_passed,
            a.modification_reason,
            mu.full_name AS modified_by_name,
            DATE_FORMAT(a.updated_at, '%%Y-%%m-%%d %%H:%%i:%%s') AS updated_at
        FROM attendance a
        JOIN attendance_sessions sess ON sess.id = a.session_id
        JOIN students st ON st.id = a.student_id
        JOIN departments d ON d.id = st.department_id
        JOIN subjects sub ON sub.id = a.subject_id
        JOIN faculty f ON f.id = a.faculty_id
        JOIN users fu ON fu.id = f.user_id
        LEFT JOIN users mu ON mu.id = a.modified_by_user_id
        WHERE {where_sql}
        ORDER BY a.attendance_date DESC, a.attendance_time DESC, a.id DESC
        LIMIT %s
    """
    params.append(int(limit))
    return execute_query(sql, params, fetch_all=True) or []


def start_attendance_session(
    faculty_id: int,
    subject_id: int,
    notes: Optional[str],
    actor_user_id: int,
    actor_role: str,
) -> dict[str, Any]:
    """Start a live attendance session for a subject."""
    subject = execute_query(
        """
        SELECT id, code, name, class_id, faculty_id
        FROM subjects WHERE id = %s
        """,
        (subject_id,),
        fetch_one=True,
    )
    if not subject:
        raise ValueError("Subject not found.")
    if actor_role == "FACULTY" and subject["faculty_id"] != faculty_id:
        raise PermissionError("You are not assigned to this subject.")

    existing = execute_query(
        """
        SELECT id, session_code FROM attendance_sessions
        WHERE subject_id = %s AND status = 'ACTIVE'
        LIMIT 1
        """,
        (subject_id,),
        fetch_one=True,
    )
    if existing:
        raise ValueError(
            f"An active session ({existing['session_code']}) is already running for this subject."
        )

    now = datetime.now()
    session_code = f"SES-{now.strftime('%Y%m%d-%H%M%S')}-{subject['code']}-{uuid.uuid4().hex[:4].upper()}"
    eff_faculty_id = faculty_id or subject["faculty_id"]
    if not eff_faculty_id:
        raise ValueError("No faculty assigned to this subject.")

    session_id = execute_query(
        """
        INSERT INTO attendance_sessions
            (session_code, subject_id, faculty_id, class_id, session_date, start_time, status, notes)
        VALUES (%s, %s, %s, %s, %s, %s, 'ACTIVE', %s)
        """,
        (
            session_code,
            subject_id,
            eff_faculty_id,
            subject["class_id"],
            now.date(),
            now,
            (notes or "").strip()[:255] or None,
        ),
        commit=True,
    )

    log_audit(
        action="SESSION_STARTED",
        target_table="attendance_sessions",
        target_id=session_id,
        new_value={"session_code": session_code, "subject_id": subject_id},
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
    return get_session_detail(session_id)


def stop_attendance_session(
    session_id: int,
    actor_user_id: int,
    actor_role: str,
    faculty_id: Optional[int] = None,
) -> dict[str, Any]:
    """Close an active session and finalize absent records for unmarked enrolled students."""
    sess = execute_query(
        "SELECT * FROM attendance_sessions WHERE id = %s",
        (session_id,),
        fetch_one=True,
    )
    if not sess:
        raise ValueError("Attendance session not found.")
    if actor_role == "FACULTY" and sess["faculty_id"] != faculty_id:
        raise PermissionError("You do not own this attendance session.")
    if sess["status"] == "CLOSED":
        raise ValueError("Attendance session is already closed.")

    now = datetime.now()
    with db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            UPDATE attendance_sessions
            SET status = 'CLOSED', end_time = %s
            WHERE id = %s
            """,
            (now, session_id),
        )
        # Find all students enrolled in this subject or belonging to the session class
        cursor.execute(
            """
            SELECT DISTINCT st.id, st.usn
            FROM students st
            LEFT JOIN student_subjects ss
                ON ss.student_id = st.id AND ss.subject_id = %s
            WHERE ss.subject_id = %s OR st.class_id = %s
            """,
            (sess["subject_id"], sess["subject_id"], sess["class_id"]),
        )
        enrolled_students = cursor.fetchall() or []

        for st in enrolled_students:
            cursor.execute(
                """
                INSERT IGNORE INTO attendance
                    (session_id, student_id, usn, subject_id, faculty_id,
                     attendance_date, attendance_time, status, marking_method,
                     liveness_passed, modification_reason)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'ABSENT', 'MANUAL', 0,
                        'Auto-marked absent when session closed')
                """,
                (
                    session_id,
                    st["id"],
                    st["usn"],
                    sess["subject_id"],
                    sess["faculty_id"],
                    sess["session_date"],
                    now.time().replace(microsecond=0),
                ),
            )

    log_audit(
        action="SESSION_CLOSED",
        target_table="attendance_sessions",
        target_id=session_id,
        old_value={"status": "ACTIVE"},
        new_value={"status": "CLOSED", "end_time": now.isoformat()},
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
    return get_session_detail(session_id)


def get_session_detail(session_id: int) -> dict[str, Any]:
    """Retrieve metadata and summary counts for a session."""
    row = execute_query(
        """
        SELECT
            sess.id,
            sess.session_code,
            sess.subject_id,
            sub.code AS subject_code,
            sub.name AS subject_name,
            sess.faculty_id,
            fu.full_name AS faculty_name,
            sess.class_id,
            c.semester,
            c.section,
            d.code AS department_code,
            d.name AS department_name,
            DATE_FORMAT(sess.session_date, '%%Y-%%m-%%d') AS session_date,
            DATE_FORMAT(sess.start_time, '%%Y-%%m-%%d %%H:%%i:%%s') AS start_time,
            DATE_FORMAT(sess.end_time, '%%Y-%%m-%%d %%H:%%i:%%s') AS end_time,
            sess.status,
            sess.notes
        FROM attendance_sessions sess
        JOIN subjects sub ON sub.id = sess.subject_id
        JOIN faculty f ON f.id = sess.faculty_id
        JOIN users fu ON fu.id = f.user_id
        JOIN classes c ON c.id = sess.class_id
        JOIN departments d ON d.id = c.department_id
        WHERE sess.id = %s
        """,
        (session_id,),
        fetch_one=True,
    )
    if not row:
        raise ValueError("Attendance session not found.")
    return row


def get_session_roster(session_id: int) -> list[dict[str, Any]]:
    """List all students eligible for the session with their current attendance status."""
    sess = execute_query(
        "SELECT subject_id, class_id FROM attendance_sessions WHERE id = %s",
        (session_id,),
        fetch_one=True,
    )
    if not sess:
        raise ValueError("Attendance session not found.")

    rows = execute_query(
        """
        SELECT DISTINCT
            st.id AS student_id,
            st.usn,
            st.full_name AS student_name,
            st.semester,
            st.section,
            st.profile_photo_path,
            st.face_enrolled,
            d.code AS department_code,
            COALESCE(a.status, 'NOT_MARKED') AS status,
            a.marking_method,
            a.similarity_score,
            a.liveness_passed,
            TIME_FORMAT(a.attendance_time, '%%H:%%i:%%s') AS attendance_time,
            a.modification_reason
        FROM students st
        JOIN departments d ON d.id = st.department_id
        LEFT JOIN student_subjects ss
            ON ss.student_id = st.id AND ss.subject_id = %s
        LEFT JOIN attendance a
            ON a.student_id = st.id AND a.session_id = %s
        WHERE ss.subject_id = %s OR st.class_id = %s
        ORDER BY st.usn ASC
        """,
        (sess["subject_id"], session_id, sess["subject_id"], sess["class_id"]),
        fetch_all=True,
    )
    return rows or []


def mark_face_attendance(
    session_id: int,
    student_id: int,
    similarity_score: float,
    liveness_passed: bool,
) -> dict[str, Any]:
    """Mark attendance for a recognized live student with strict duplicate prevention."""
    if not liveness_passed:
        raise ValueError("Liveness verification did not pass; refusing attendance mark.")

    sess = execute_query(
        "SELECT * FROM attendance_sessions WHERE id = %s",
        (session_id,),
        fetch_one=True,
    )
    if not sess:
        raise ValueError("Attendance session not found.")
    if sess["status"] != "ACTIVE":
        raise ValueError("Attendance session is closed.")

    student = execute_query(
        """
        SELECT st.id, st.usn, st.full_name, st.class_id, st.profile_photo_path, d.code AS department_code
        FROM students st
        JOIN departments d ON d.id = st.department_id
        WHERE st.id = %s
        """,
        (student_id,),
        fetch_one=True,
    )
    if not student:
        raise ValueError("Recognized student record no longer exists.")

    # Verify student belongs to this subject or class
    enrolled = execute_query(
        "SELECT id FROM student_subjects WHERE student_id = %s AND subject_id = %s",
        (student_id, sess["subject_id"]),
        fetch_one=True,
    )
    if not enrolled and student["class_id"] != sess["class_id"]:
        return {
            "status": "NOT_ENROLLED",
            "already_marked": False,
            "student": student,
            "message": "Recognized student is not enrolled in this subject/class.",
        }

    existing = execute_query(
        """
        SELECT id, status, TIME_FORMAT(attendance_time, '%%H:%%i:%%s') AS attendance_time
        FROM attendance
        WHERE session_id = %s AND student_id = %s
        """,
        (session_id, student_id),
        fetch_one=True,
    )
    if existing:
        return {
            "status": "ALREADY_MARKED",
            "already_marked": True,
            "attendance_status": existing["status"],
            "marked_time": existing["attendance_time"],
            "student": student,
        }

    now = datetime.now()
    try:
        execute_query(
            """
            INSERT INTO attendance
                (session_id, student_id, usn, subject_id, faculty_id,
                 attendance_date, attendance_time, status, marking_method,
                 similarity_score, liveness_passed)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'PRESENT', 'FACE_RECOGNITION', %s, 1)
            """,
            (
                session_id,
                student["id"],
                student["usn"],
                sess["subject_id"],
                sess["faculty_id"],
                sess["session_date"],
                now.time().replace(microsecond=0),
                float(similarity_score),
            ),
            commit=True,
        )
    except pymysql.err.IntegrityError:
        return {
            "status": "ALREADY_MARKED",
            "already_marked": True,
            "attendance_status": "PRESENT",
            "marked_time": now.strftime("%H:%M:%S"),
            "student": student,
        }

    return {
        "status": "MARKED_PRESENT",
        "already_marked": False,
        "attendance_status": "PRESENT",
        "marked_time": now.strftime("%H:%M:%S"),
        "student": student,
    }


def correct_attendance(
    session_id: int,
    student_id: int,
    new_status: str,
    reason: str,
    actor_user_id: int,
    actor_role: str,
    faculty_id: Optional[int] = None,
) -> dict[str, Any]:
    """Manually insert or update an attendance record and write an audit log entry."""
    status_upper = (new_status or "").strip().upper()
    if status_upper not in {"PRESENT", "ABSENT", "LATE"}:
        raise ValueError("Invalid status. Allowed values: PRESENT, ABSENT, LATE.")
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ValueError("A clear correction reason (at least 3 characters) is required.")

    sess = execute_query(
        "SELECT * FROM attendance_sessions WHERE id = %s",
        (session_id,),
        fetch_one=True,
    )
    if not sess:
        raise ValueError("Attendance session not found.")
    if actor_role == "FACULTY" and sess["faculty_id"] != faculty_id:
        raise PermissionError("You are not authorized to modify this session.")

    student = execute_query(
        "SELECT id, usn, full_name FROM students WHERE id = %s",
        (student_id,),
        fetch_one=True,
    )
    if not student:
        raise ValueError("Student not found.")

    existing = execute_query(
        "SELECT id, status, marking_method FROM attendance WHERE session_id = %s AND student_id = %s",
        (session_id, student_id),
        fetch_one=True,
    )
    now = datetime.now()
    old_val = (
        {"status": existing["status"], "marking_method": existing["marking_method"]}
        if existing
        else {"status": "NOT_MARKED"}
    )

    if existing:
        execute_query(
            """
            UPDATE attendance
            SET status = %s,
                marking_method = 'MANUAL',
                modified_by_user_id = %s,
                modification_reason = %s
            WHERE id = %s
            """,
            (status_upper, actor_user_id, clean_reason[:255], existing["id"]),
            commit=True,
        )
        target_id = existing["id"]
    else:
        target_id = execute_query(
            """
            INSERT INTO attendance
                (session_id, student_id, usn, subject_id, faculty_id,
                 attendance_date, attendance_time, status, marking_method,
                 liveness_passed, modified_by_user_id, modification_reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'MANUAL', 0, %s, %s)
            """,
            (
                session_id,
                student["id"],
                student["usn"],
                sess["subject_id"],
                sess["faculty_id"],
                sess["session_date"],
                now.time().replace(microsecond=0),
                status_upper,
                actor_user_id,
                clean_reason[:255],
            ),
            commit=True,
        )

    log_audit(
        action="ATTENDANCE_CORRECTED",
        target_table="attendance",
        target_id=target_id,
        old_value=old_val,
        new_value={"status": status_upper, "session_id": session_id, "usn": student["usn"]},
        reason=clean_reason,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
    return {"attendance_id": target_id, "usn": student["usn"], "status": status_upper}
