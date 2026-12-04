"""Analytics aggregation queries for Chart.js dashboards."""

from __future__ import annotations

from typing import Any, Optional

from config.settings import Config
from database.db import execute_query, get_system_setting


def get_admin_kpis() -> dict[str, Any]:
    """Compute top-level KPI metrics for the Admin dashboard."""
    row = execute_query(
        """
        SELECT
            (SELECT COUNT(*) FROM students) AS total_students,
            (SELECT COUNT(*) FROM faculty) AS total_faculty,
            (SELECT COUNT(*) FROM subjects) AS total_subjects,
            (SELECT COUNT(*) FROM attendance_sessions) AS total_sessions,
            (SELECT COUNT(*) FROM attendance_sessions WHERE status = 'ACTIVE') AS active_sessions,
            (SELECT COUNT(*) FROM students WHERE face_enrolled = 1) AS enrolled_faces,
            (SELECT COUNT(*) FROM attendance
             WHERE attendance_date = CURDATE() AND status IN ('PRESENT', 'LATE')) AS today_present,
            (SELECT COUNT(*) FROM attendance
             WHERE attendance_date = CURDATE() AND status = 'ABSENT') AS today_absent,
            (SELECT COUNT(*) FROM attendance WHERE status IN ('PRESENT', 'LATE')) AS total_attended,
            (SELECT COUNT(*) FROM attendance) AS total_attendance_rows
        """,
        fetch_one=True,
    ) or {}

    total_rows = int(row.get("total_attendance_rows") or 0)
    total_attended = int(row.get("total_attended") or 0)
    overall_pct = round((total_attended / total_rows) * 100.0, 2) if total_rows > 0 else 0.0

    return {
        "total_students": int(row.get("total_students") or 0),
        "total_faculty": int(row.get("total_faculty") or 0),
        "total_subjects": int(row.get("total_subjects") or 0),
        "total_sessions": int(row.get("total_sessions") or 0),
        "active_sessions": int(row.get("active_sessions") or 0),
        "enrolled_faces": int(row.get("enrolled_faces") or 0),
        "today_present": int(row.get("today_present") or 0),
        "today_absent": int(row.get("today_absent") or 0),
        "overall_attendance_pct": overall_pct,
    }


def get_full_analytics(
    department_id: Optional[int] = None,
    subject_id: Optional[int] = None,
) -> dict[str, Any]:
    """Return Chart.js-ready analytics series across daily, weekly, monthly, subject, dept, and low-attendance."""
    low_threshold = float(
        get_system_setting("attendance_low_threshold_pct", str(Config.ATTENDANCE_LOW_THRESHOLD_PCT))
    )

    filter_clauses = ["1=1"]
    params: list[Any] = []
    if department_id:
        filter_clauses.append("st.department_id = %s")
        params.append(int(department_id))
    if subject_id:
        filter_clauses.append("a.subject_id = %s")
        params.append(int(subject_id))
    where_sql = " AND ".join(filter_clauses)

    # 1. Daily Attendance (last 14 days with records)
    daily = execute_query(
        f"""
        SELECT
            DATE_FORMAT(a.attendance_date, '%%Y-%%m-%%d') AS label,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            COUNT(*) AS total_count,
            ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct
        FROM attendance a
        JOIN students st ON st.id = a.student_id
        WHERE {where_sql}
        GROUP BY a.attendance_date
        ORDER BY a.attendance_date DESC
        LIMIT 14
        """,
        params,
        fetch_all=True,
    ) or []
    daily.reverse()

    # 2. Weekly Attendance
    weekly = execute_query(
        f"""
        SELECT
            DATE_FORMAT(DATE_SUB(a.attendance_date, INTERVAL WEEKDAY(a.attendance_date) DAY), '%%Y-%%m-%%d') AS label,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct
        FROM attendance a
        JOIN students st ON st.id = a.student_id
        WHERE {where_sql}
        GROUP BY label
        ORDER BY label DESC
        LIMIT 8
        """,
        params,
        fetch_all=True,
    ) or []
    weekly.reverse()

    # 3. Monthly Attendance
    monthly = execute_query(
        f"""
        SELECT
            DATE_FORMAT(a.attendance_date, '%%Y-%%m') AS label,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct
        FROM attendance a
        JOIN students st ON st.id = a.student_id
        WHERE {where_sql}
        GROUP BY label
        ORDER BY label DESC
        LIMIT 6
        """,
        params,
        fetch_all=True,
    ) or []
    monthly.reverse()

    # 4. Subject-wise Attendance
    subject_wise = execute_query(
        f"""
        SELECT
            sub.id AS subject_id,
            sub.code AS subject_code,
            sub.name AS subject_name,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            COUNT(a.id) AS total_count,
            COALESCE(ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / NULLIF(COUNT(a.id), 0), 2), 0) AS pct
        FROM subjects sub
        LEFT JOIN attendance a ON a.subject_id = sub.id
        LEFT JOIN students st ON st.id = a.student_id
        WHERE 1=1 {"AND sub.department_id = %s" if department_id else ""} {"AND sub.id = %s" if subject_id else ""}
        GROUP BY sub.id, sub.code, sub.name
        ORDER BY sub.code
        """,
        ([int(department_id)] if department_id else []) + ([int(subject_id)] if subject_id else []),
        fetch_all=True,
    ) or []

    # 5. Department-wise Attendance
    department_wise = execute_query(
        """
        SELECT
            d.id AS department_id,
            d.code AS department_code,
            d.name AS department_name,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent_count,
            COUNT(a.id) AS total_count,
            COALESCE(ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / NULLIF(COUNT(a.id), 0), 2), 0) AS pct
        FROM departments d
        LEFT JOIN students st ON st.department_id = d.id
        LEFT JOIN attendance a ON a.student_id = st.id
        GROUP BY d.id, d.code, d.name
        ORDER BY d.code
        """,
        fetch_all=True,
    ) or []

    # 6. Present vs Absent Totals
    totals = execute_query(
        f"""
        SELECT
            SUM(CASE WHEN a.status = 'PRESENT' THEN 1 ELSE 0 END) AS present,
            SUM(CASE WHEN a.status = 'LATE' THEN 1 ELSE 0 END) AS late,
            SUM(CASE WHEN a.status = 'ABSENT' THEN 1 ELSE 0 END) AS absent
        FROM attendance a
        JOIN students st ON st.id = a.student_id
        WHERE {where_sql}
        """,
        params,
        fetch_one=True,
    ) or {}

    # 7. Students Below 75%
    below_75 = execute_query(
        """
        SELECT
            st.id AS student_id,
            st.usn,
            st.full_name AS student_name,
            d.code AS department_code,
            st.semester,
            st.section,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS attended_sessions,
            COUNT(a.id) AS total_sessions,
            ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / COUNT(a.id), 2) AS attendance_pct
        FROM students st
        JOIN departments d ON d.id = st.department_id
        JOIN attendance a ON a.student_id = st.id
        GROUP BY st.id, st.usn, st.full_name, d.code, st.semester, st.section
        HAVING COUNT(a.id) > 0 AND attendance_pct < %s
        ORDER BY attendance_pct ASC, st.usn ASC
        """,
        (low_threshold,),
        fetch_all=True,
    ) or []

    # 8. Session-by-session Trend
    trends = execute_query(
        """
        SELECT
            sess.session_code AS label,
            sub.code AS subject_code,
            DATE_FORMAT(sess.session_date, '%%Y-%%m-%%d') AS session_date,
            SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) AS present_count,
            COUNT(a.id) AS total_count,
            COALESCE(ROUND(100.0 * SUM(CASE WHEN a.status IN ('PRESENT', 'LATE') THEN 1 ELSE 0 END) / NULLIF(COUNT(a.id), 0), 2), 0) AS pct
        FROM attendance_sessions sess
        JOIN subjects sub ON sub.id = sess.subject_id
        LEFT JOIN attendance a ON a.session_id = sess.id
        GROUP BY sess.id, sess.session_code, sub.code, sess.session_date
        HAVING total_count > 0
        ORDER BY sess.start_time DESC
        LIMIT 15
        """,
        fetch_all=True,
    ) or []
    trends.reverse()

    return {
        "low_threshold_pct": low_threshold,
        "daily": daily,
        "weekly": weekly,
        "monthly": monthly,
        "subject_wise": subject_wise,
        "department_wise": department_wise,
        "present_vs_absent": {
            "present": int(totals.get("present") or 0),
            "late": int(totals.get("late") or 0),
            "absent": int(totals.get("absent") or 0),
        },
        "below_75": below_75,
        "trends": trends,
    }
