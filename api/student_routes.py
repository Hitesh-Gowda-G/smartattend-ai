"""Student dashboard views and REST API endpoints."""

from __future__ import annotations

from flask import Blueprint, jsonify, render_template, request

from backend.security import current_user, log_audit, role_required
from backend.services.attendance_service import get_attendance_records
from backend.services.biometric_service import invalidate_gallery_cache
from config.settings import Config
from database.db import db_cursor, execute_query, get_system_setting

student_bp = Blueprint("student_views", __name__)


@student_bp.get("/student")
@role_required("STUDENT")
def student_dashboard() -> object:
    return render_template("student_dashboard.html")


@student_bp.get("/api/student/profile")
@role_required("STUDENT")
def student_profile() -> object:
    user = current_user()
    profile = execute_query(
        """
        SELECT
            st.id, st.usn, st.full_name, st.email, st.phone,
            st.semester, st.section, st.profile_photo_path,
            st.biometric_consent,
            DATE_FORMAT(st.biometric_consent_at, '%%Y-%%m-%%d %%H:%%i:%%s') AS biometric_consent_at,
            st.face_enrolled,
            d.code AS department_code, d.name AS department_name,
            c.academic_year,
            (SELECT COUNT(*) FROM face_embeddings fe
             WHERE fe.student_id = st.id AND fe.is_active = 1) AS embedding_count
        FROM students st
        JOIN departments d ON d.id = st.department_id
        JOIN classes c ON c.id = st.class_id
        WHERE st.user_id = %s
        """,
        (user["id"],),
        fetch_one=True,
    )
    if not profile:
        return jsonify({"error": "Student profile not found."}), 404
    return jsonify({"profile": profile})


@student_bp.get("/api/student/dashboard")
@role_required("STUDENT")
def student_dashboard_data() -> object:
    user = current_user()
    student_id = user.get("student_id")
    if not student_id:
        return jsonify({"error": "Student record missing."}), 404

    low_threshold = float(
        get_system_setting("attendance_low_threshold_pct", str(Config.ATTENDANCE_LOW_THRESHOLD_PCT))
    )

    profile = execute_query(
        """
        SELECT
            st.id, st.usn, st.full_name, st.email, st.phone,
            st.semester, st.section, st.profile_photo_path,
            st.biometric_consent, st.face_enrolled,
            d.code AS department_code, d.name AS department_name
        FROM students st
        JOIN departments d ON d.id = st.department_id
        WHERE st.id = %s
        """,
        (student_id,),
        fetch_one=True,
    )

    subject_wise = execute_query(
        """
        SELECT
            sub.id AS subject_id,
            sub.code AS subject_code,
            sub.name AS subject_name,
            fu.full_name AS faculty_name,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS attended,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent,
            COUNT(a.id) AS total_sessions,
            COALESCE(ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / NULLIF(COUNT(a.id), 0), 2), 0) AS percentage
        FROM student_subjects ss
        JOIN subjects sub ON sub.id = ss.subject_id
        LEFT JOIN faculty f ON f.id = sub.faculty_id
        LEFT JOIN users fu ON fu.id = f.user_id
        LEFT JOIN attendance a ON a.subject_id = sub.id AND a.student_id = ss.student_id
        WHERE ss.student_id = %s
        GROUP BY sub.id, sub.code, sub.name, fu.full_name
        ORDER BY sub.code
        """,
        (student_id,),
        fetch_all=True,
    ) or []

    daily = execute_query(
        """
        SELECT
            DATE_FORMAT(attendance_date, '%%Y-%%m-%%d') AS date_label,
            SUM(CASE WHEN status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            COUNT(*) AS total_count
        FROM attendance
        WHERE student_id = %s
        GROUP BY attendance_date
        ORDER BY attendance_date DESC
        LIMIT 30
        """,
        (student_id,),
        fetch_all=True,
    ) or []

    monthly = execute_query(
        """
        SELECT
            DATE_FORMAT(attendance_date, '%%Y-%%m') AS month_label,
            SUM(CASE WHEN status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            COUNT(*) AS total_count,
            ROUND(100.0 * SUM(CASE WHEN status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / COUNT(*), 2) AS percentage
        FROM attendance
        WHERE student_id = %s
        GROUP BY month_label
        ORDER BY month_label DESC
        LIMIT 12
        """,
        (student_id,),
        fetch_all=True,
    ) or []

    totals = execute_query(
        """
        SELECT
            SUM(CASE WHEN status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS attended,
            SUM(CASE WHEN status = 'ABSENT' THEN 1 ELSE 0 END) AS absent,
            COUNT(*) AS total
        FROM attendance
        WHERE student_id = %s
        """,
        (student_id,),
        fetch_one=True,
    ) or {}

    total_sessions = int(totals.get("total") or 0)
    attended = int(totals.get("attended") or 0)
    overall_pct = round((attended / total_sessions) * 100.0, 2) if total_sessions > 0 else 100.0
    low_warning = total_sessions > 0 and overall_pct < low_threshold

    history = get_attendance_records(
        {
            "student_id": student_id,
            "subject_id": request.args.get("subject_id", type=int),
            "date_from": request.args.get("date_from"),
            "date_to": request.args.get("date_to"),
            "status": request.args.get("status"),
        },
        limit=250,
    )

    return jsonify(
        {
            "profile": profile,
            "overall": {
                "attended": attended,
                "absent": int(totals.get("absent") or 0),
                "total_sessions": total_sessions,
                "percentage": overall_pct if total_sessions > 0 else 0.0,
                "low_threshold_pct": low_threshold,
                "low_attendance_warning": low_warning,
            },
            "subject_wise": subject_wise,
            "daily": daily,
            "monthly": monthly,
            "history": history,
        }
    )


@student_bp.post("/api/student/biometrics/revoke")
@role_required("STUDENT")
def revoke_own_biometrics() -> object:
    user = current_user()
    student_id = user.get("student_id")
    if not student_id:
        return jsonify({"error": "Student record missing."}), 404

    with db_cursor(commit=True) as cursor:
        cursor.execute("DELETE FROM face_embeddings WHERE student_id = %s", (student_id,))
        deleted = cursor.rowcount
        cursor.execute(
            """
            UPDATE students
            SET biometric_consent = 0, biometric_consent_at = NULL, face_enrolled = 0
            WHERE id = %s
            """,
            (student_id,),
        )

    invalidate_gallery_cache()
    log_audit(
        action="BIOMETRIC_REVOKED_BY_STUDENT",
        target_table="face_embeddings",
        target_id=student_id,
        old_value={"deleted_templates": deleted},
        new_value={"biometric_consent": 0, "face_enrolled": 0},
        reason="Student exercised biometric consent withdrawal & deletion",
    )
    return jsonify(
        {
            "message": "Your facial biometric templates have been permanently deleted and consent revoked.",
            "deleted_templates": deleted,
        }
    )
