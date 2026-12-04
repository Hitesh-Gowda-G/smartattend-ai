"""Faculty dashboard views and REST API endpoints."""

from __future__ import annotations

from flask import Blueprint, jsonify, render_template, request

from backend.security import current_user, role_required
from backend.services.attendance_service import (
    correct_attendance,
    get_attendance_records,
    get_session_detail,
    get_session_roster,
    start_attendance_session,
    stop_attendance_session,
)
from database.db import execute_query

faculty_bp = Blueprint("faculty_views", __name__)


@faculty_bp.get("/faculty")
@role_required("FACULTY")
def faculty_dashboard() -> object:
    return render_template("faculty_dashboard.html")


@faculty_bp.get("/api/faculty/overview")
@role_required("FACULTY")
def faculty_overview() -> object:
    user = current_user()
    faculty_id = user.get("faculty_id")
    if not faculty_id:
        return jsonify({"error": "Faculty profile not found."}), 404

    subjects = execute_query(
        """
        SELECT
            sub.id, sub.code, sub.name, sub.semester, sub.credits,
            c.id AS class_id, c.section, c.academic_year,
            d.code AS department_code, d.name AS department_name,
            (SELECT COUNT(DISTINCT st.id)
             FROM students st
             LEFT JOIN student_subjects ss ON ss.student_id = st.id AND ss.subject_id = sub.id
             WHERE ss.subject_id = sub.id OR st.class_id = sub.class_id) AS student_count
        FROM subjects sub
        JOIN classes c ON c.id = sub.class_id
        JOIN departments d ON d.id = sub.department_id
        WHERE sub.faculty_id = %s
        ORDER BY sub.code
        """,
        (faculty_id,),
        fetch_all=True,
    ) or []

    classes = execute_query(
        """
        SELECT DISTINCT
            c.id, c.semester, c.section, c.academic_year,
            d.code AS department_code, d.name AS department_name
        FROM subjects sub
        JOIN classes c ON c.id = sub.class_id
        JOIN departments d ON d.id = c.department_id
        WHERE sub.faculty_id = %s
        ORDER BY d.code, c.semester, c.section
        """,
        (faculty_id,),
        fetch_all=True,
    ) or []

    active_session = execute_query(
        """
        SELECT
            sess.id, sess.session_code, sess.subject_id,
            sub.code AS subject_code, sub.name AS subject_name,
            DATE_FORMAT(sess.session_date, '%%Y-%%m-%%d') AS session_date,
            DATE_FORMAT(sess.start_time, '%%Y-%%m-%%d %%H:%%i:%%s') AS start_time,
            sess.status
        FROM attendance_sessions sess
        JOIN subjects sub ON sub.id = sess.subject_id
        WHERE sess.faculty_id = %s AND sess.status = 'ACTIVE'
        ORDER BY sess.start_time DESC
        LIMIT 1
        """,
        (faculty_id,),
        fetch_one=True,
    )

    sessions = execute_query(
        """
        SELECT
            sess.id, sess.session_code, sess.subject_id,
            sub.code AS subject_code, sub.name AS subject_name,
            c.semester, c.section, d.code AS department_code,
            DATE_FORMAT(sess.session_date, '%%Y-%%m-%%d') AS session_date,
            DATE_FORMAT(sess.start_time, '%%Y-%%m-%%d %%H:%%i:%%s') AS start_time,
            DATE_FORMAT(sess.end_time, '%%Y-%%m-%%d %%H:%%i:%%s') AS end_time,
            sess.status,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count
        FROM attendance_sessions sess
        JOIN subjects sub ON sub.id = sess.subject_id
        JOIN classes c ON c.id = sess.class_id
        JOIN departments d ON d.id = c.department_id
        LEFT JOIN attendance a ON a.session_id = sess.id
        WHERE sess.faculty_id = %s
        GROUP BY sess.id, sess.session_code, sess.subject_id, sub.code, sub.name,
                 c.semester, c.section, d.code, sess.session_date, sess.start_time, sess.end_time, sess.status
        ORDER BY sess.start_time DESC
        LIMIT 50
        """,
        (faculty_id,),
        fetch_all=True,
    ) or []

    return jsonify(
        {
            "subjects": subjects,
            "classes": classes,
            "active_session": active_session,
            "sessions": sessions,
        }
    )


@faculty_bp.post("/api/faculty/sessions/start")
@role_required("FACULTY", "ADMIN")
def api_start_session() -> object:
    user = current_user()
    data = request.get_json(silent=True) or {}
    subject_id = data.get("subject_id")
    if not subject_id:
        return jsonify({"error": "subject_id is required."}), 400
    try:
        fac_id = user.get("faculty_id") or data.get("faculty_id")
        session_obj = start_attendance_session(
            faculty_id=int(fac_id) if fac_id else 0,
            subject_id=int(subject_id),
            notes=data.get("notes"),
            actor_user_id=user["id"],
            actor_role=user["role"],
        )
        return jsonify({"message": "Attendance session started.", "session": session_obj}), 201
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@faculty_bp.post("/api/faculty/sessions/<int:session_id>/stop")
@role_required("FACULTY", "ADMIN")
def api_stop_session(session_id: int) -> object:
    user = current_user()
    try:
        session_obj = stop_attendance_session(
            session_id=session_id,
            actor_user_id=user["id"],
            actor_role=user["role"],
            faculty_id=user.get("faculty_id"),
        )
        return jsonify({"message": "Attendance session closed.", "session": session_obj})
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@faculty_bp.get("/api/faculty/sessions/<int:session_id>/roster")
@role_required("FACULTY", "ADMIN")
def api_session_roster(session_id: int) -> object:
    user = current_user()
    try:
        sess = get_session_detail(session_id)
        if user["role"] == "FACULTY" and sess["faculty_id"] != user.get("faculty_id"):
            return jsonify({"error": "Access denied to this session."}), 403
        roster = get_session_roster(session_id)
        return jsonify({"session": sess, "roster": roster})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@faculty_bp.post("/api/faculty/sessions/<int:session_id>/correct")
@role_required("FACULTY", "ADMIN")
def api_faculty_correct(session_id: int) -> object:
    user = current_user()
    data = request.get_json(silent=True) or {}
    student_id = data.get("student_id")
    new_status = data.get("status")
    reason = data.get("reason", "")
    if not student_id or not new_status:
        return jsonify({"error": "student_id and status are required."}), 400

    try:
        res = correct_attendance(
            session_id=session_id,
            student_id=int(student_id),
            new_status=str(new_status),
            reason=str(reason),
            actor_user_id=user["id"],
            actor_role=user["role"],
            faculty_id=user.get("faculty_id"),
        )
        return jsonify({"message": "Attendance updated and logged.", "result": res})
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@faculty_bp.get("/api/faculty/attendance")
@role_required("FACULTY")
def api_faculty_attendance() -> object:
    user = current_user()
    records = get_attendance_records(
        {
            "faculty_id": user.get("faculty_id"),
            "subject_id": request.args.get("subject_id", type=int),
            "session_id": request.args.get("session_id", type=int),
            "status": request.args.get("status"),
            "date_from": request.args.get("date_from"),
            "date_to": request.args.get("date_to"),
            "search": request.args.get("search"),
        },
        limit=500,
    )
    return jsonify({"records": records})


@faculty_bp.get("/api/faculty/corrections")
@role_required("FACULTY")
def api_faculty_corrections() -> object:
    user = current_user()
    logs = execute_query(
        """
        SELECT
            al.id, al.action, al.target_id, al.old_value, al.new_value,
            al.reason, u.full_name AS actor_name,
            DATE_FORMAT(al.created_at, '%%Y-%%m-%%d %%H:%%i:%%s') AS created_at
        FROM audit_logs al
        LEFT JOIN users u ON u.id = al.actor_user_id
        WHERE al.action = 'ATTENDANCE_CORRECTED' AND al.actor_user_id = %s
        ORDER BY al.created_at DESC
        LIMIT 100
        """,
        (user["id"],),
        fetch_all=True,
    ) or []
    return jsonify({"corrections": logs})


@faculty_bp.get("/api/faculty/students")
@role_required("FACULTY")
def api_faculty_students() -> object:
    """List students enrolled in the authenticated faculty member's assigned subjects."""
    user = current_user()
    faculty_id = user.get("faculty_id")
    if not faculty_id:
        return jsonify({"error": "Faculty profile not found."}), 404

    subject_id = request.args.get("subject_id", type=int)
    search = (request.args.get("search") or "").strip()

    if subject_id:
        sub = execute_query(
            "SELECT id, faculty_id FROM subjects WHERE id = %s",
            (subject_id,),
            fetch_one=True,
        )
        if not sub:
            return jsonify({"error": "Subject not found."}), 404
        if sub["faculty_id"] != faculty_id:
            return jsonify({"error": "You are not assigned to this subject."}), 403

    clauses = ["sub.faculty_id = %s"]
    params: list = [faculty_id]
    if subject_id:
        clauses.append("sub.id = %s")
        params.append(subject_id)
    if search:
        q = f"%{search}%"
        clauses.append("(st.usn LIKE %s OR st.full_name LIKE %s OR st.email LIKE %s)")
        params.extend([q, q, q])

    rows = execute_query(
        f"""
        SELECT DISTINCT
            st.id AS student_id,
            st.usn,
            st.full_name,
            st.email,
            st.phone,
            st.semester,
            st.section,
            st.profile_photo_path,
            st.face_enrolled,
            st.biometric_consent,
            d.code AS department_code,
            d.name AS department_name,
            sub.id AS subject_id,
            sub.code AS subject_code,
            sub.name AS subject_name,
            COALESCE((
                SELECT SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END)
                FROM attendance a
                WHERE a.student_id = st.id AND a.subject_id = sub.id
            ), 0) AS attended_sessions,
            COALESCE((
                SELECT COUNT(*)
                FROM attendance a
                WHERE a.student_id = st.id AND a.subject_id = sub.id
            ), 0) AS total_sessions
        FROM subjects sub
        JOIN students st ON (
            st.class_id = sub.class_id
            OR EXISTS (
                SELECT 1 FROM student_subjects ss
                WHERE ss.student_id = st.id AND ss.subject_id = sub.id
            )
        )
        JOIN departments d ON d.id = st.department_id
        WHERE {' AND '.join(clauses)}
        ORDER BY sub.code ASC, st.usn ASC
        """,
        params,
        fetch_all=True,
    ) or []

    for r in rows:
        total = int(r.get("total_sessions") or 0)
        attended = int(r.get("attended_sessions") or 0)
        r["attended_sessions"] = attended
        r["total_sessions"] = total
        r["attendance_pct"] = round((attended / total) * 100.0, 2) if total > 0 else None

    return jsonify({"students": rows})
