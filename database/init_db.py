"""Database schema creation and initial reference data seeder."""

from __future__ import annotations

import argparse
from pathlib import Path

from config.settings import Config
from database.db import db_cursor, execute_sql_script
from backend.security import hash_password


def init_schema() -> None:
    """Create the MySQL database (when permitted) and all relational tables."""
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    try:
        execute_sql_script(schema_path, use_database=False)
    except Exception:
        # Managed cloud DB providers (Railway/Aiven/TiDB) pre-create the database
        # and disallow CREATE DATABASE on the app user; connect directly instead.
        execute_sql_script(schema_path, use_database=True)


def seed_reference_data() -> None:
    """Seed initial departments, classes, admin, faculty, students, and subjects.

    Note: Intentionally does NOT seed fake attendance records so all attendance data
    reflects real ML recognition or explicit faculty marking.
    """
    with db_cursor(commit=True) as cursor:
        # System settings defaults
        defaults = [
            ("face_similarity_threshold", str(Config.FACE_SIMILARITY_THRESHOLD),
             "Cosine similarity threshold for face identification (not a probability)"),
            ("duplicate_enrollment_threshold", str(Config.DUPLICATE_ENROLLMENT_THRESHOLD),
             "Cross-student similarity guard preventing duplicate identity enrollment"),
            ("liveness_min_score", str(Config.LIVENESS_MIN_SCORE),
             "Minimum composite score required by the separate liveness component"),
            ("attendance_low_threshold_pct", str(Config.ATTENDANCE_LOW_THRESHOLD_PCT),
             "Threshold below which low-attendance warnings are triggered"),
        ]
        for key, val, desc in defaults:
            cursor.execute(
                """
                INSERT IGNORE INTO system_settings (setting_key, setting_value, description)
                VALUES (%s, %s, %s)
                """,
                (key, val, desc),
            )

        # Skip seeding sample users if admin already exists
        cursor.execute("SELECT id FROM users WHERE role = 'ADMIN' LIMIT 1")
        if cursor.fetchone():
            return

        # 1. Admin User
        cursor.execute(
            """
            INSERT INTO users (username, email, password_hash, role, full_name, is_active)
            VALUES (%s, %s, %s, 'ADMIN', %s, 1)
            """,
            ("admin", "admin@smartattend.ai", hash_password("Admin@123"), "System Administrator"),
        )

        # 2. Departments
        departments = [
            ("CSE", "Computer Science & Engineering", "Core computing, AI, and systems engineering"),
            ("ECE", "Electronics & Communication", "Embedded systems, VLSI, and signal processing"),
            ("AIML", "Artificial Intelligence & ML", "Machine learning, computer vision, and data science"),
        ]
        dept_ids: dict[str, int] = {}
        for code, name, desc in departments:
            cursor.execute(
                "INSERT INTO departments (code, name, description) VALUES (%s, %s, %s)",
                (code, name, desc),
            )
            dept_ids[code] = cursor.lastrowid

        # 3. Classes (Semesters & Sections)
        class_defs = [
            ("CSE", 5, "A", "2026-27"),
            ("CSE", 5, "B", "2026-27"),
            ("AIML", 5, "A", "2026-27"),
            ("ECE", 3, "A", "2026-27"),
        ]
        class_ids: dict[tuple[str, int, str], int] = {}
        for dcode, sem, sec, yr in class_defs:
            cursor.execute(
                """
                INSERT INTO classes (department_id, semester, section, academic_year)
                VALUES (%s, %s, %s, %s)
                """,
                (dept_ids[dcode], sem, sec, yr),
            )
            class_ids[(dcode, sem, sec)] = cursor.lastrowid

        # 4. Faculty Users + Profiles
        faculty_defs = [
            ("faculty1", "rajesh.sharma@smartattend.ai", "Faculty@123", "Dr. Rajesh Sharma", "FAC001", "CSE", "Associate Professor", "+91-9845011122"),
            ("faculty2", "ananya.rao@smartattend.ai", "Faculty@123", "Prof. Ananya Rao", "FAC002", "AIML", "Assistant Professor", "+91-9845033344"),
        ]
        faculty_ids: dict[str, int] = {}
        for uname, email, pwd, fname, emp, dcode, desig, phone in faculty_defs:
            cursor.execute(
                """
                INSERT INTO users (username, email, password_hash, role, full_name, is_active)
                VALUES (%s, %s, %s, 'FACULTY', %s, 1)
                """,
                (uname, email, hash_password(pwd), fname),
            )
            uid = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO faculty (user_id, employee_code, department_id, designation, phone)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (uid, emp, dept_ids[dcode], desig, phone),
            )
            faculty_ids[emp] = cursor.lastrowid

        # 5. Subjects
        subject_defs = [
            ("CS501", "Machine Learning & Vision", "CSE", ("CSE", 5, "A"), "FAC001", 4),
            ("CS502", "Database Management Systems", "CSE", ("CSE", 5, "A"), "FAC001", 4),
            ("AI501", "Deep Learning Architectures", "AIML", ("AIML", 5, "A"), "FAC002", 4),
        ]
        subject_ids: dict[str, int] = {}
        for scode, sname, dcode, cls_key, emp, credits in subject_defs:
            cursor.execute(
                """
                INSERT INTO subjects (code, name, department_id, class_id, semester, faculty_id, credits)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (scode, sname, dept_ids[dcode], class_ids[cls_key], cls_key[1], faculty_ids[emp], credits),
            )
            subject_ids[scode] = cursor.lastrowid

        # 6. Starter Students (enrolled in classes & subjects, ready for face enrollment)
        student_defs = [
            ("1SI23CS001", "Aarav Mehta", "aarav.mehta@smartattend.ai", "+91-9900112233", "CSE", ("CSE", 5, "A"), ["CS501", "CS502"]),
            ("1SI23CS002", "Priya Nair", "priya.nair@smartattend.ai", "+91-9900112244", "CSE", ("CSE", 5, "A"), ["CS501", "CS502"]),
            ("1SI23AI001", "Rohan Kulkarni", "rohan.k@smartattend.ai", "+91-9900112255", "AIML", ("AIML", 5, "A"), ["AI501"]),
        ]
        for usn, sname, email, phone, dcode, cls_key, subj_codes in student_defs:
            cursor.execute(
                """
                INSERT INTO users (username, email, password_hash, role, full_name, is_active)
                VALUES (%s, %s, %s, 'STUDENT', %s, 1)
                """,
                (usn, email, hash_password("Student@123"), sname),
            )
            uid = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO students
                    (user_id, usn, full_name, email, phone, department_id, class_id, semester, section)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (uid, usn, sname, email, phone, dept_ids[dcode], class_ids[cls_key], cls_key[1], cls_key[2]),
            )
            sid = cursor.lastrowid
            for scode in subj_codes:
                cursor.execute(
                    "INSERT INTO student_subjects (student_id, subject_id) VALUES (%s, %s)",
                    (sid, subject_ids[scode]),
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize SmartAttend AI MySQL database.")
    parser.add_argument("--seed", action="store_true", help="Seed initial departments, faculty, and students.")
    args = parser.parse_args()
    init_schema()
    if args.seed:
        seed_reference_data()
    print("Database initialization complete.")


if __name__ == "__main__":
    main()
