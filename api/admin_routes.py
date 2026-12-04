"""Admin dashboard views and full management REST API endpoints."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Optional

import pymysql
from flask import Blueprint, jsonify, render_template, request
from werkzeug.utils import secure_filename

from backend.security import current_user, hash_password, log_audit, role_required
from backend.services.analytics_service import get_admin_kpis
from backend.services.attendance_service import correct_attendance, get_attendance_records
from backend.services.biometric_service import invalidate_gallery_cache
from backend.validators import (
    clean_str,
    require_fields,
    validate_code,
    validate_email,
    validate_password_strength,
    validate_phone,
    validate_semester,
    validate_usn,
)
from config.settings import Config
from database.db import db_cursor, execute_query

admin_bp = Blueprint("admin_views", __name__)


def _allowed_photo(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in Config.ALLOWED_IMAGE_EXTENSIONS


def _save_profile_photo(file_storage: Any, usn: str) -> Optional[str]:
    if not file_storage or not getattr(file_storage, "filename", ""):
        return None
    filename = secure_filename(file_storage.filename)
    if not _allowed_photo(filename):
        raise ValueError("Profile photo must be PNG, JPG, JPEG, or WEBP.")
    ext = filename.rsplit(".", 1)[1].lower()
    Config.UPLOAD_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    out_name = f"{usn.lower()}_{uuid.uuid4().hex[:8]}.{ext}"
    out_path = Config.UPLOAD_PROFILE_DIR / out_name
    file_storage.save(str(out_path))
    return f"/static/uploads/profiles/{out_name}"


def _remove_profile_photo(rel_path: Optional[str]) -> None:
    if not rel_path or not rel_path.startswith("/static/uploads/profiles/"):
        return
    file_name = Path(rel_path).name
    target = Config.UPLOAD_PROFILE_DIR / file_name
    if target.exists() and target.is_file():
        target.unlink(missing_ok=True)


@admin_bp.get("/admin")
@role_required("ADMIN")
def admin_dashboard() -> object:
    return render_template("admin_dashboard.html")


@admin_bp.get("/api/admin/overview")
@role_required("ADMIN")
def admin_overview() -> object:
    kpis = get_admin_kpis()
    recent_sessions = execute_query(
        """
        SELECT
            sess.id, sess.session_code, sub.code AS subject_code, sub.name AS subject_name,
            fu.full_name AS faculty_name, d.code AS department_code,
            c.semester, c.section,
            DATE_FORMAT(sess.session_date, '%%Y-%%m-%%d') AS session_date,
            DATE_FORMAT(sess.start_time, '%%H:%%i') AS start_time,
            sess.status,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count
        FROM attendance_sessions sess
        JOIN subjects sub ON sub.id = sess.subject_id
        JOIN faculty f ON f.id = sess.faculty_id
        JOIN users fu ON fu.id = f.user_id
        JOIN classes c ON c.id = sess.class_id
        JOIN departments d ON d.id = c.department_id
        LEFT JOIN attendance a ON a.session_id = sess.id
        GROUP BY sess.id, sess.session_code, sub.code, sub.name, fu.full_name,
                 d.code, c.semester, c.section, sess.session_date, sess.start_time, sess.status
        ORDER BY sess.start_time DESC
        LIMIT 10
        """,
        fetch_all=True,
    ) or []
    return jsonify({"kpis": kpis, "recent_sessions": recent_sessions})


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------

@admin_bp.get("/api/admin/departments")
@role_required("ADMIN", "FACULTY")
def list_departments() -> object:
    rows = execute_query(
        """
        SELECT
            d.id, d.code, d.name, d.description,
            (SELECT COUNT(*) FROM students s WHERE s.department_id = d.id) AS student_count,
            (SELECT COUNT(*) FROM faculty f WHERE f.department_id = d.id) AS faculty_count,
            (SELECT COUNT(*) FROM subjects sub WHERE sub.department_id = d.id) AS subject_count
        FROM departments d
        ORDER BY d.code
        """,
        fetch_all=True,
    ) or []
    return jsonify({"departments": rows})


@admin_bp.post("/api/admin/departments")
@role_required("ADMIN")
def create_department() -> object:
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("code", "name"))
    if err:
        return jsonify({"error": err}), 400
    code = clean_str(data.get("code"), 20).upper()
    name = clean_str(data.get("name"), 150)
    desc = clean_str(data.get("description"), 255)
    if not validate_code(code):
        return jsonify({"error": "Department code must be 2-30 alphanumeric characters."}), 400

    try:
        dept_id = execute_query(
            "INSERT INTO departments (code, name, description) VALUES (%s, %s, %s)",
            (code, name, desc or None),
            commit=True,
        )
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Department code or name already exists."}), 409

    log_audit("DEPARTMENT_CREATED", "departments", dept_id, new_value={"code": code, "name": name})
    return jsonify({"message": "Department added.", "id": dept_id}), 201


@admin_bp.put("/api/admin/departments/<int:dept_id>")
@role_required("ADMIN")
def update_department(dept_id: int) -> object:
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("code", "name"))
    if err:
        return jsonify({"error": err}), 400
    code = clean_str(data.get("code"), 20).upper()
    name = clean_str(data.get("name"), 150)
    desc = clean_str(data.get("description"), 255)
    try:
        execute_query(
            "UPDATE departments SET code = %s, name = %s, description = %s WHERE id = %s",
            (code, name, desc or None, dept_id),
            commit=True,
        )
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Department code or name conflicts with existing record."}), 409
    log_audit("DEPARTMENT_UPDATED", "departments", dept_id, new_value={"code": code, "name": name})
    return jsonify({"message": "Department updated."})


@admin_bp.delete("/api/admin/departments/<int:dept_id>")
@role_required("ADMIN")
def delete_department(dept_id: int) -> object:
    try:
        execute_query("DELETE FROM departments WHERE id = %s", (dept_id,), commit=True)
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Cannot delete department linked to existing students, faculty, or subjects."}), 409
    log_audit("DEPARTMENT_DELETED", "departments", dept_id)
    return jsonify({"message": "Department deleted."})


# ---------------------------------------------------------------------------
# Classes (Semesters & Sections)
# ---------------------------------------------------------------------------

@admin_bp.get("/api/admin/classes")
@role_required("ADMIN", "FACULTY")
def list_classes() -> object:
    rows = execute_query(
        """
        SELECT
            c.id, c.department_id, d.code AS department_code, d.name AS department_name,
            c.semester, c.section, c.academic_year,
            (SELECT COUNT(*) FROM students s WHERE s.class_id = c.id) AS student_count
        FROM classes c
        JOIN departments d ON d.id = c.department_id
        ORDER BY d.code, c.semester, c.section
        """,
        fetch_all=True,
    ) or []
    return jsonify({"classes": rows})


@admin_bp.post("/api/admin/classes")
@role_required("ADMIN")
def create_class() -> object:
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("department_id", "semester", "section"))
    if err:
        return jsonify({"error": err}), 400
    sem = validate_semester(data.get("semester"))
    if sem is None:
        return jsonify({"error": "Semester must be an integer between 1 and 10."}), 400
    sec = clean_str(data.get("section"), 10).upper()
    yr = clean_str(data.get("academic_year") or "2026-27", 20)

    try:
        cls_id = execute_query(
            "INSERT INTO classes (department_id, semester, section, academic_year) VALUES (%s, %s, %s, %s)",
            (int(data["department_id"]), sem, sec, yr),
            commit=True,
        )
    except pymysql.err.IntegrityError:
        return jsonify({"error": "This department/semester/section class already exists."}), 409
    log_audit("CLASS_CREATED", "classes", cls_id, new_value={"semester": sem, "section": sec, "academic_year": yr})
    return jsonify({"message": "Class added.", "id": cls_id}), 201


def _sync_student_subjects_for_class(
    cursor: Any,
    class_id: int,
    *,
    student_id: Optional[int] = None,
    replace_mismatched: bool = False,
) -> int:
    """Assign all subjects registered for a class (year/dept/sem/sec) to its students."""
    if student_id is not None:
        if replace_mismatched:
            cursor.execute(
                """
                DELETE ss FROM student_subjects ss
                JOIN subjects sub ON sub.id = ss.subject_id
                WHERE ss.student_id = %s
                  AND sub.class_id <> %s
                  AND NOT EXISTS (
                      SELECT 1 FROM attendance a
                      WHERE a.student_id = ss.student_id AND a.subject_id = ss.subject_id
                  )
                """,
                (student_id, class_id),
            )
        cursor.execute(
            """
            INSERT IGNORE INTO student_subjects (student_id, subject_id)
            SELECT %s, id FROM subjects WHERE class_id = %s
            """,
            (student_id, class_id),
        )
        return int(cursor.rowcount or 0)

    if replace_mismatched:
        cursor.execute(
            """
            DELETE ss FROM student_subjects ss
            JOIN students st ON st.id = ss.student_id
            JOIN subjects sub ON sub.id = ss.subject_id
            WHERE st.class_id = %s
              AND sub.class_id <> %s
              AND NOT EXISTS (
                  SELECT 1 FROM attendance a
                  WHERE a.student_id = ss.student_id AND a.subject_id = ss.subject_id
              )
            """,
            (class_id, class_id),
        )
    cursor.execute(
        """
        INSERT IGNORE INTO student_subjects (student_id, subject_id)
        SELECT st.id, sub.id
        FROM students st
        JOIN subjects sub ON sub.class_id = st.class_id
        WHERE st.class_id = %s
        """,
        (class_id,),
    )
    return int(cursor.rowcount or 0)


@admin_bp.post("/api/admin/classes/assign-subjects")
@role_required("ADMIN")
def assign_class_subjects() -> object:
    """Bulk-assign all subjects registered for a (year, dept, semester, section) to its students."""
    data = request.get_json(silent=True) or {}
    replace_mismatched = bool(data.get("replace_mismatched", False))
    class_id = data.get("class_id")

    if class_id:
        cls = execute_query(
            """
            SELECT c.id, c.department_id, c.semester, c.section, c.academic_year, d.code AS department_code
            FROM classes c
            JOIN departments d ON d.id = c.department_id
            WHERE c.id = %s
            """,
            (int(class_id),),
            fetch_one=True,
        )
    else:
        err = require_fields(data, ("department_id", "semester", "section", "academic_year"))
        if err:
            return jsonify({"error": err}), 400
        sem = validate_semester(data.get("semester"))
        if sem is None:
            return jsonify({"error": "Semester must be between 1 and 10."}), 400
        sec = clean_str(data.get("section"), 10).upper()
        yr = clean_str(data.get("academic_year"), 20)
        cls = execute_query(
            """
            SELECT c.id, c.department_id, c.semester, c.section, c.academic_year, d.code AS department_code
            FROM classes c
            JOIN departments d ON d.id = c.department_id
            WHERE c.department_id = %s AND c.semester = %s AND c.section = %s AND c.academic_year = %s
            LIMIT 1
            """,
            (int(data["department_id"]), sem, sec, yr),
            fetch_one=True,
        )

    if not cls:
        return jsonify({"error": "No matching class found for that Academic Year, Department, Semester, and Section."}), 404

    subjects = execute_query(
        "SELECT id, code, name FROM subjects WHERE class_id = %s ORDER BY code",
        (cls["id"],),
        fetch_all=True,
    ) or []
    students = execute_query(
        "SELECT id, usn FROM students WHERE class_id = %s",
        (cls["id"],),
        fetch_all=True,
    ) or []

    if not subjects:
        return jsonify({"error": f"No subjects are registered yet for {cls['department_code']} Sem {cls['semester']} Sec {cls['section']} ({cls['academic_year']})."}), 400

    with db_cursor(commit=True) as cursor:
        added = _sync_student_subjects_for_class(
            cursor, cls["id"], replace_mismatched=replace_mismatched
        )

    label = f"{cls['department_code']} Sem {cls['semester']} Sec {cls['section']} ({cls['academic_year']})"
    log_audit(
        "CLASS_SUBJECTS_ASSIGNED",
        "student_subjects",
        cls["id"],
        new_value={
            "class": label,
            "subjects": [s["code"] for s in subjects],
            "students_count": len(students),
            "enrollments_added": added,
            "replace_mismatched": replace_mismatched,
        },
    )
    return jsonify(
        {
            "message": f"Assigned {len(subjects)} subject(s) to {len(students)} student(s) in {label} ({added} new enrollment(s) added).",
            "class_id": cls["id"],
            "class_label": label,
            "subjects_count": len(subjects),
            "students_count": len(students),
            "enrollments_added": added,
            "subjects": subjects,
        }
    )


@admin_bp.delete("/api/admin/classes/<int:class_id>")
@role_required("ADMIN")
def delete_class(class_id: int) -> object:
    try:
        execute_query("DELETE FROM classes WHERE id = %s", (class_id,), commit=True)
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Cannot delete class with enrolled students or subjects."}), 409
    log_audit("CLASS_DELETED", "classes", class_id)
    return jsonify({"message": "Class deleted."})


# ---------------------------------------------------------------------------
# Faculty Management
# ---------------------------------------------------------------------------

@admin_bp.get("/api/admin/faculty")
@role_required("ADMIN")
def list_faculty() -> object:
    rows = execute_query(
        """
        SELECT
            f.id, f.user_id, f.employee_code, f.department_id, f.designation, f.phone,
            u.username, u.email, u.full_name, u.is_active,
            d.code AS department_code, d.name AS department_name,
            (SELECT COUNT(*) FROM subjects s WHERE s.faculty_id = f.id) AS assigned_subjects
        FROM faculty f
        JOIN users u ON u.id = f.user_id
        JOIN departments d ON d.id = f.department_id
        ORDER BY f.employee_code
        """,
        fetch_all=True,
    ) or []
    return jsonify({"faculty": rows})


@admin_bp.post("/api/admin/faculty")
@role_required("ADMIN")
def create_faculty() -> object:
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("full_name", "username", "email", "employee_code", "department_id", "password"))
    if err:
        return jsonify({"error": err}), 400
    if not validate_email(clean_str(data["email"], 150)):
        return jsonify({"error": "Invalid email address."}), 400
    pwd_err = validate_password_strength(str(data["password"]))
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    full_name = clean_str(data["full_name"], 150)
    username = clean_str(data["username"], 80)
    email = clean_str(data["email"], 150).lower()
    emp_code = clean_str(data["employee_code"], 40).upper()
    desig = clean_str(data.get("designation") or "Assistant Professor", 100)
    phone = clean_str(data.get("phone"), 20)

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO users (username, email, password_hash, role, full_name, is_active)
                VALUES (%s, %s, %s, 'FACULTY', %s, 1)
                """,
                (username, email, hash_password(str(data["password"])), full_name),
            )
            uid = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO faculty (user_id, employee_code, department_id, designation, phone)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (uid, emp_code, int(data["department_id"]), desig, phone or None),
            )
            fac_id = cursor.lastrowid
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Username, email, or employee code already exists."}), 409

    log_audit("FACULTY_CREATED", "faculty", fac_id, new_value={"employee_code": emp_code, "full_name": full_name})
    return jsonify({"message": "Faculty member created.", "id": fac_id}), 201


@admin_bp.put("/api/admin/faculty/<int:faculty_id>")
@role_required("ADMIN")
def update_faculty(faculty_id: int) -> object:
    data = request.get_json(silent=True) or {}
    fac = execute_query(
        "SELECT f.user_id, f.employee_code, u.username FROM faculty f JOIN users u ON u.id = f.user_id WHERE f.id = %s",
        (faculty_id,),
        fetch_one=True,
    )
    if not fac:
        return jsonify({"error": "Faculty member not found."}), 404

    full_name = clean_str(data.get("full_name"), 150)
    username = clean_str(data.get("username") or fac["username"], 80)
    emp_code = clean_str(data.get("employee_code") or fac["employee_code"], 40).upper()
    email = clean_str(data.get("email"), 150).lower()
    desig = clean_str(data.get("designation"), 100)
    phone = clean_str(data.get("phone"), 20)
    dept_id = data.get("department_id")

    if not full_name or not username or not emp_code or not validate_email(email) or not dept_id:
        return jsonify({"error": "Valid full_name, username, employee_code, email, and department_id are required."}), 400

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                "UPDATE users SET username = %s, full_name = %s, email = %s WHERE id = %s",
                (username, full_name, email, fac["user_id"]),
            )
            cursor.execute(
                "UPDATE faculty SET employee_code = %s, department_id = %s, designation = %s, phone = %s WHERE id = %s",
                (emp_code, int(dept_id), desig or "Assistant Professor", phone or None, faculty_id),
            )
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Username, employee code, or email conflicts with another user."}), 409
    log_audit("FACULTY_UPDATED", "faculty", faculty_id, new_value={"full_name": full_name, "employee_code": emp_code})
    return jsonify({"message": "Faculty member updated."})


@admin_bp.delete("/api/admin/faculty/<int:faculty_id>")
@role_required("ADMIN")
def delete_faculty(faculty_id: int) -> object:
    fac = execute_query("SELECT user_id FROM faculty WHERE id = %s", (faculty_id,), fetch_one=True)
    if not fac:
        return jsonify({"error": "Faculty member not found."}), 404
    try:
        execute_query("DELETE FROM users WHERE id = %s", (fac["user_id"],), commit=True)
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Cannot delete faculty linked to existing attendance sessions."}), 409
    log_audit("FACULTY_DELETED", "faculty", faculty_id)
    return jsonify({"message": "Faculty member deleted."})


# ---------------------------------------------------------------------------
# Subjects & Faculty Assignment
# ---------------------------------------------------------------------------

@admin_bp.get("/api/admin/subjects")
@role_required("ADMIN", "FACULTY")
def list_subjects() -> object:
    rows = execute_query(
        """
        SELECT
            sub.id, sub.code, sub.name, sub.department_id, sub.class_id,
            sub.semester, sub.faculty_id, sub.credits,
            d.code AS department_code, c.section,
            fu.full_name AS faculty_name, f.employee_code AS faculty_code
        FROM subjects sub
        JOIN departments d ON d.id = sub.department_id
        JOIN classes c ON c.id = sub.class_id
        LEFT JOIN faculty f ON f.id = sub.faculty_id
        LEFT JOIN users fu ON fu.id = f.user_id
        ORDER BY sub.code
        """,
        fetch_all=True,
    ) or []
    return jsonify({"subjects": rows})


@admin_bp.post("/api/admin/subjects")
@role_required("ADMIN")
def create_subject() -> object:
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("code", "name", "class_id"))
    if err:
        return jsonify({"error": err}), 400

    code = clean_str(data["code"], 30).upper()
    name = clean_str(data["name"], 150)
    class_id = int(data["class_id"])
    faculty_id = int(data["faculty_id"]) if data.get("faculty_id") else None
    credits = int(data.get("credits") or 4)

    cls = execute_query("SELECT department_id, semester FROM classes WHERE id = %s", (class_id,), fetch_one=True)
    if not cls:
        return jsonify({"error": "Selected class not found."}), 404

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO subjects (code, name, department_id, class_id, semester, faculty_id, credits)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (code, name, cls["department_id"], class_id, cls["semester"], faculty_id, credits),
            )
            sub_id = cursor.lastrowid
            # Auto-enroll students in that class
            cursor.execute(
                """
                INSERT IGNORE INTO student_subjects (student_id, subject_id)
                SELECT id, %s FROM students WHERE class_id = %s
                """,
                (sub_id, class_id),
            )
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Subject code already exists."}), 409

    log_audit("SUBJECT_CREATED", "subjects", sub_id, new_value={"code": code, "faculty_id": faculty_id})
    return jsonify({"message": "Subject created and assigned.", "id": sub_id}), 201


@admin_bp.put("/api/admin/subjects/<int:subject_id>")
@role_required("ADMIN")
def update_subject(subject_id: int) -> object:
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("code", "name", "class_id"))
    if err:
        return jsonify({"error": err}), 400
    code = clean_str(data["code"], 30).upper()
    name = clean_str(data["name"], 150)
    class_id = int(data["class_id"])
    faculty_id = int(data["faculty_id"]) if data.get("faculty_id") else None
    credits = int(data.get("credits") or 4)

    cls = execute_query("SELECT department_id, semester FROM classes WHERE id = %s", (class_id,), fetch_one=True)
    if not cls:
        return jsonify({"error": "Selected class not found."}), 404

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                UPDATE subjects
                SET code = %s, name = %s, department_id = %s, class_id = %s,
                    semester = %s, faculty_id = %s, credits = %s
                WHERE id = %s
                """,
                (code, name, cls["department_id"], class_id, cls["semester"], faculty_id, credits, subject_id),
            )
            cursor.execute(
                """
                INSERT IGNORE INTO student_subjects (student_id, subject_id)
                SELECT id, %s FROM students WHERE class_id = %s
                """,
                (subject_id, class_id),
            )
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Subject code conflicts with another subject."}), 409
    log_audit("SUBJECT_UPDATED", "subjects", subject_id, new_value={"code": code, "faculty_id": faculty_id})
    return jsonify({"message": "Subject updated."})


@admin_bp.delete("/api/admin/subjects/<int:subject_id>")
@role_required("ADMIN")
def delete_subject(subject_id: int) -> object:
    try:
        execute_query("DELETE FROM subjects WHERE id = %s", (subject_id,), commit=True)
    except pymysql.err.IntegrityError:
        return jsonify({"error": "Cannot delete subject linked to attendance sessions."}), 409
    log_audit("SUBJECT_DELETED", "subjects", subject_id)
    return jsonify({"message": "Subject deleted."})


# ---------------------------------------------------------------------------
# Student Management
# ---------------------------------------------------------------------------

@admin_bp.get("/api/admin/students")
@role_required("ADMIN")
def list_students() -> object:
    clauses = ["1=1"]
    params: list[Any] = []

    usn_q = request.args.get("usn")
    dept_id = request.args.get("department_id", type=int)
    semester = request.args.get("semester", type=int)
    enrolled = request.args.get("face_enrolled")
    search = request.args.get("search")

    if usn_q:
        clauses.append("st.usn LIKE %s")
        params.append(f"%{usn_q.strip()}%")
    if dept_id:
        clauses.append("st.department_id = %s")
        params.append(dept_id)
    if semester:
        clauses.append("st.semester = %s")
        params.append(semester)
    if enrolled in ("0", "1"):
        clauses.append("st.face_enrolled = %s")
        params.append(int(enrolled))
    if search:
        q = f"%{search.strip()}%"
        clauses.append("(st.usn LIKE %s OR st.full_name LIKE %s OR st.email LIKE %s)")
        params.extend([q, q, q])

    rows = execute_query(
        f"""
        SELECT
            st.id, st.user_id, st.usn, st.full_name, st.email, st.phone,
            st.department_id, st.class_id, st.semester, st.section,
            st.profile_photo_path, st.biometric_consent, st.face_enrolled,
            d.code AS department_code, d.name AS department_name,
            c.academic_year,
            u.is_active,
            (SELECT COUNT(*) FROM face_embeddings fe
             WHERE fe.student_id = st.id AND fe.is_active = 1) AS embedding_count
        FROM students st
        JOIN departments d ON d.id = st.department_id
        JOIN classes c ON c.id = st.class_id
        JOIN users u ON u.id = st.user_id
        WHERE {' AND '.join(clauses)}
        ORDER BY st.usn ASC
        """,
        params,
        fetch_all=True,
    ) or []
    return jsonify({"students": rows})


@admin_bp.get("/api/admin/students/<int:student_id>")
@role_required("ADMIN")
def get_student_profile(student_id: int) -> object:
    student = execute_query(
        """
        SELECT
            st.id, st.user_id, st.usn, st.full_name, st.email, st.phone,
            st.department_id, st.class_id, st.semester, st.section,
            st.profile_photo_path, st.biometric_consent,
            DATE_FORMAT(st.biometric_consent_at, '%%Y-%%m-%%d %%H:%%i:%%s') AS biometric_consent_at,
            st.face_enrolled,
            d.code AS department_code, d.name AS department_name,
            u.username, u.is_active,
            (SELECT COUNT(*) FROM face_embeddings fe
             WHERE fe.student_id = st.id AND fe.is_active = 1) AS embedding_count
        FROM students st
        JOIN departments d ON d.id = st.department_id
        JOIN users u ON u.id = st.user_id
        WHERE st.id = %s
        """,
        (student_id,),
        fetch_one=True,
    )
    if not student:
        return jsonify({"error": "Student not found."}), 404

    subjects = execute_query(
        """
        SELECT sub.id, sub.code, sub.name,
               SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS attended,
               COUNT(a.id) AS total_sessions
        FROM student_subjects ss
        JOIN subjects sub ON sub.id = ss.subject_id
        LEFT JOIN attendance a ON a.subject_id = sub.id AND a.student_id = ss.student_id
        WHERE ss.student_id = %s
        GROUP BY sub.id, sub.code, sub.name
        """,
        (student_id,),
        fetch_all=True,
    ) or []

    return jsonify({"student": student, "subjects": subjects})


@admin_bp.post("/api/admin/students")
@role_required("ADMIN")
def create_student() -> object:
    is_multipart = request.content_type and "multipart/form-data" in request.content_type
    data = request.form if is_multipart else (request.get_json(silent=True) or {})

    err = require_fields(data, ("full_name", "usn", "email", "phone", "department_id", "semester", "section"))
    if err:
        return jsonify({"error": err}), 400

    full_name = clean_str(data.get("full_name"), 150)
    usn = clean_str(data.get("usn"), 30).upper()
    email = clean_str(data.get("email"), 150).lower()
    phone = clean_str(data.get("phone"), 20)
    dept_id = int(data.get("department_id"))
    sem = validate_semester(data.get("semester"))
    section = clean_str(data.get("section"), 10).upper()
    academic_year = clean_str(data.get("academic_year") or "2026-27", 20)
    password = str(data.get("password") or "Student@123")

    if not validate_usn(usn):
        return jsonify({"error": "Invalid USN format (4-30 alphanumeric/dash/underscore chars)."}), 400
    if not validate_email(email):
        return jsonify({"error": "Invalid email address."}), 400
    if not validate_phone(phone):
        return jsonify({"error": "Invalid phone number."}), 400
    if sem is None:
        return jsonify({"error": "Semester must be between 1 and 10."}), 400
    pwd_err = validate_password_strength(password)
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    # Resolve or auto-create matching class for (department_id, semester, section, academic_year)
    cls = execute_query(
        "SELECT id FROM classes WHERE department_id = %s AND semester = %s AND section = %s AND academic_year = %s LIMIT 1",
        (dept_id, sem, section, academic_year),
        fetch_one=True,
    )

    photo_path = None
    try:
        if is_multipart and "profile_photo" in request.files:
            photo_path = _save_profile_photo(request.files["profile_photo"], usn)

        with db_cursor(commit=True) as cursor:
            if not cls:
                cursor.execute(
                    "INSERT INTO classes (department_id, semester, section, academic_year) VALUES (%s, %s, %s, %s)",
                    (dept_id, sem, section, academic_year),
                )
                class_id = cursor.lastrowid
            else:
                class_id = cls["id"]

            cursor.execute(
                """
                INSERT INTO users (username, email, password_hash, role, full_name, is_active)
                VALUES (%s, %s, %s, 'STUDENT', %s, 1)
                """,
                (usn, email, hash_password(password), full_name),
            )
            uid = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO students
                    (user_id, usn, full_name, email, phone, department_id, class_id, semester, section, profile_photo_path)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (uid, usn, full_name, email, phone, dept_id, class_id, sem, section, photo_path),
            )
            student_id = cursor.lastrowid

            # Enroll student in subjects mapped to this class
            cursor.execute(
                """
                INSERT IGNORE INTO student_subjects (student_id, subject_id)
                SELECT %s, id FROM subjects WHERE class_id = %s
                """,
                (student_id, class_id),
            )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except pymysql.err.IntegrityError:
        _remove_profile_photo(photo_path)
        return jsonify({"error": "A student with this USN or email already exists."}), 409

    log_audit("STUDENT_CREATED", "students", student_id, new_value={"usn": usn, "full_name": full_name})
    return jsonify({"message": "Student registered successfully.", "id": student_id}), 201


@admin_bp.put("/api/admin/students/<int:student_id>")
@role_required("ADMIN")
def update_student(student_id: int) -> object:
    existing = execute_query("SELECT * FROM students WHERE id = %s", (student_id,), fetch_one=True)
    if not existing:
        return jsonify({"error": "Student not found."}), 404

    is_multipart = request.content_type and "multipart/form-data" in request.content_type
    data = request.form if is_multipart else (request.get_json(silent=True) or {})

    full_name = clean_str(data.get("full_name") or existing["full_name"], 150)
    usn = clean_str(data.get("usn") or existing["usn"], 30).upper()
    email = clean_str(data.get("email") or existing["email"], 150).lower()
    phone = clean_str(data.get("phone") or existing["phone"], 20)
    dept_id = int(data.get("department_id") or existing["department_id"])
    sem = validate_semester(data.get("semester") or existing["semester"])
    section = clean_str(data.get("section") or existing["section"], 10).upper()
    cur_cls = execute_query("SELECT academic_year FROM classes WHERE id = %s", (existing["class_id"],), fetch_one=True)
    academic_year = clean_str(data.get("academic_year") or (cur_cls["academic_year"] if cur_cls else "2026-27"), 20)

    if not validate_usn(usn) or not validate_email(email) or not validate_phone(phone) or sem is None:
        return jsonify({"error": "Invalid USN, email, phone, or semester."}), 400

    new_photo_path = existing["profile_photo_path"]
    try:
        if is_multipart and "profile_photo" in request.files and request.files["profile_photo"].filename:
            new_photo_path = _save_profile_photo(request.files["profile_photo"], usn)

        cls = execute_query(
            "SELECT id FROM classes WHERE department_id = %s AND semester = %s AND section = %s AND academic_year = %s LIMIT 1",
            (dept_id, sem, section, academic_year),
            fetch_one=True,
        )
        with db_cursor(commit=True) as cursor:
            if not cls:
                cursor.execute(
                    "INSERT INTO classes (department_id, semester, section, academic_year) VALUES (%s, %s, %s, %s)",
                    (dept_id, sem, section, academic_year),
                )
                class_id = cursor.lastrowid
            else:
                class_id = cls["id"]

            cursor.execute(
                "UPDATE users SET username = %s, email = %s, full_name = %s WHERE id = %s",
                (usn, email, full_name, existing["user_id"]),
            )
            cursor.execute(
                """
                UPDATE students
                SET usn = %s, full_name = %s, email = %s, phone = %s,
                    department_id = %s, class_id = %s, semester = %s, section = %s,
                    profile_photo_path = %s
                WHERE id = %s
                """,
                (usn, full_name, email, phone, dept_id, class_id, sem, section, new_photo_path, student_id),
            )
            if existing["usn"] != usn:
                cursor.execute("UPDATE face_embeddings SET usn = %s WHERE student_id = %s", (usn, student_id))
            _sync_student_subjects_for_class(
                cursor,
                class_id,
                student_id=student_id,
                replace_mismatched=(class_id != existing["class_id"]),
            )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except pymysql.err.IntegrityError:
        return jsonify({"error": "USN or email conflicts with another student."}), 409

    if new_photo_path != existing["profile_photo_path"]:
        _remove_profile_photo(existing["profile_photo_path"])

    invalidate_gallery_cache()
    log_audit(
        "STUDENT_UPDATED",
        "students",
        student_id,
        old_value={"usn": existing["usn"], "full_name": existing["full_name"]},
        new_value={"usn": usn, "full_name": full_name},
    )
    return jsonify({"message": "Student record updated."})


@admin_bp.delete("/api/admin/students/<int:student_id>")
@role_required("ADMIN")
def delete_student(student_id: int) -> object:
    existing = execute_query(
        "SELECT id, user_id, usn, full_name, profile_photo_path FROM students WHERE id = %s",
        (student_id,),
        fetch_one=True,
    )
    if not existing:
        return jsonify({"error": "Student not found."}), 404

    execute_query("DELETE FROM users WHERE id = %s", (existing["user_id"],), commit=True)
    _remove_profile_photo(existing["profile_photo_path"])
    invalidate_gallery_cache()
    log_audit(
        "STUDENT_DELETED",
        "students",
        student_id,
        old_value={"usn": existing["usn"], "full_name": existing["full_name"]},
    )
    return jsonify({"message": "Student record and biometric data deleted."})


# ---------------------------------------------------------------------------
# User Account Management, Attendance, Audit Logs & Settings
# ---------------------------------------------------------------------------

@admin_bp.get("/api/admin/users")
@role_required("ADMIN")
def list_users() -> object:
    rows = execute_query(
        """
        SELECT id, username, email, role, full_name, is_active,
               DATE_FORMAT(last_login_at, '%%Y-%%m-%%d %%H:%%i:%%s') AS last_login_at,
               DATE_FORMAT(created_at, '%%Y-%%m-%%d %%H:%%i:%%s') AS created_at
        FROM users
        ORDER BY FIELD(role, 'ADMIN', 'FACULTY', 'STUDENT'), username
        """,
        fetch_all=True,
    ) or []
    return jsonify({"users": rows})


@admin_bp.put("/api/admin/users/<int:user_id>/status")
@role_required("ADMIN")
def toggle_user_status(user_id: int) -> object:
    me = current_user()
    if me["id"] == user_id:
        return jsonify({"error": "You cannot deactivate your own Admin account."}), 400
    data = request.get_json(silent=True) or {}
    active = 1 if data.get("is_active") else 0
    execute_query("UPDATE users SET is_active = %s WHERE id = %s", (active, user_id), commit=True)
    log_audit("USER_STATUS_CHANGED", "users", user_id, new_value={"is_active": active})
    return jsonify({"message": "User status updated."})


@admin_bp.post("/api/admin/users/<int:user_id>/reset-password")
@role_required("ADMIN")
def reset_user_password(user_id: int) -> object:
    data = request.get_json(silent=True) or {}
    new_pwd = str(data.get("new_password") or "")
    pwd_err = validate_password_strength(new_pwd)
    if pwd_err:
        return jsonify({"error": pwd_err}), 400
    execute_query(
        "UPDATE users SET password_hash = %s WHERE id = %s",
        (hash_password(new_pwd), user_id),
        commit=True,
    )
    log_audit("ADMIN_PASSWORD_RESET", "users", user_id)
    return jsonify({"message": "Password reset successfully."})


@admin_bp.get("/api/admin/attendance")
@role_required("ADMIN")
def admin_attendance_list() -> object:
    records = get_attendance_records(
        {
            "usn": request.args.get("usn"),
            "department_id": request.args.get("department_id", type=int),
            "semester": request.args.get("semester", type=int),
            "subject_id": request.args.get("subject_id", type=int),
            "status": request.args.get("status"),
            "date_from": request.args.get("date_from"),
            "date_to": request.args.get("date_to"),
            "search": request.args.get("search"),
        },
        limit=500,
    )
    return jsonify({"records": records})


@admin_bp.post("/api/admin/attendance/correct")
@role_required("ADMIN")
def admin_correct_attendance() -> object:
    user = current_user()
    data = request.get_json(silent=True) or {}
    if not data.get("session_id") or not data.get("student_id") or not data.get("status"):
        return jsonify({"error": "session_id, student_id, and status are required."}), 400
    try:
        res = correct_attendance(
            session_id=int(data["session_id"]),
            student_id=int(data["student_id"]),
            new_status=str(data["status"]),
            reason=str(data.get("reason", "")),
            actor_user_id=user["id"],
            actor_role=user["role"],
        )
        return jsonify({"message": "Attendance corrected.", "result": res})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@admin_bp.get("/api/admin/audit-logs")
@role_required("ADMIN")
def list_audit_logs() -> object:
    rows = execute_query(
        """
        SELECT
            al.id, al.actor_user_id, al.actor_role, u.full_name AS actor_name,
            al.action, al.target_table, al.target_id, al.old_value, al.new_value,
            al.reason, al.ip_address,
            DATE_FORMAT(al.created_at, '%%Y-%%m-%%d %%H:%%i:%%s') AS created_at
        FROM audit_logs al
        LEFT JOIN users u ON u.id = al.actor_user_id
        ORDER BY al.id DESC
        LIMIT 200
        """,
        fetch_all=True,
    ) or []
    return jsonify({"audit_logs": rows})


@admin_bp.get("/api/admin/settings")
@role_required("ADMIN")
def get_settings() -> object:
    rows = execute_query(
        "SELECT setting_key, setting_value, description FROM system_settings ORDER BY setting_key",
        fetch_all=True,
    ) or []
    return jsonify({"settings": rows})


@admin_bp.put("/api/admin/settings")
@role_required("ADMIN")
def update_settings() -> object:
    user = current_user()
    data = request.get_json(silent=True) or {}
    allowed_keys = {
        "face_similarity_threshold": (0.20, 0.90),
        "duplicate_enrollment_threshold": (0.35, 0.95),
        "liveness_min_score": (0.30, 0.95),
        "attendance_low_threshold_pct": (50.0, 95.0),
    }
    updated: dict[str, str] = {}
    for key, (lo, hi) in allowed_keys.items():
        if key in data:
            try:
                val = float(data[key])
            except (TypeError, ValueError):
                return jsonify({"error": f"Invalid numeric value for {key}."}), 400
            if not (lo <= val <= hi):
                return jsonify({"error": f"{key} must be between {lo} and {hi}."}), 400
            execute_query(
                """
                INSERT INTO system_settings (setting_key, setting_value, updated_by_user_id)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value), updated_by_user_id = VALUES(updated_by_user_id)
                """,
                (key, str(val), user["id"]),
                commit=True,
            )
            updated[key] = str(val)

    log_audit("SETTINGS_UPDATED", "system_settings", "thresholds", new_value=updated)
    return jsonify({"message": "Settings updated.", "updated": updated})
