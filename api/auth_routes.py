"""Authentication and session management routes."""

from __future__ import annotations

from datetime import datetime

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from backend.security import (
    current_user,
    hash_password,
    log_audit,
    login_required,
    verify_password,
)
from backend.validators import clean_str, require_fields, validate_password_strength
from database.db import execute_query

auth_bp = Blueprint("auth_views", __name__)


def _dashboard_url_for_role(role: str) -> str:
    role_u = (role or "").upper()
    if role_u == "ADMIN":
        return url_for("admin_views.admin_dashboard")
    if role_u == "FACULTY":
        return url_for("faculty_views.faculty_dashboard")
    return url_for("student_views.student_dashboard")


@auth_bp.get("/")
def home() -> object:
    user = current_user()
    if user:
        return redirect(_dashboard_url_for_role(user.get("role", "")))
    return redirect(url_for("auth_views.login_page"))


@auth_bp.get("/login")
def login_page() -> object:
    user = current_user()
    if user:
        return redirect(_dashboard_url_for_role(user.get("role", "")))
    return render_template("login.html")


@auth_bp.get("/logout")
def logout_redirect() -> object:
    user = current_user()
    if user:
        log_audit(
            action="USER_LOGOUT",
            target_table="users",
            target_id=user.get("id"),
            actor_user_id=user.get("id"),
            actor_role=user.get("role"),
        )
    session.clear()
    return redirect(url_for("auth_views.login_page"))


@auth_bp.post("/api/auth/login")
def api_login() -> object:
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("identifier", "password"))
    if err:
        return jsonify({"error": err}), 400

    identifier = clean_str(data.get("identifier"), 150)
    password = str(data.get("password") or "")

    user_row = execute_query(
        """
        SELECT id, username, email, password_hash, role, full_name, is_active
        FROM users
        WHERE username = %s OR email = %s
        LIMIT 1
        """,
        (identifier, identifier),
        fetch_one=True,
    )
    if not user_row or not verify_password(user_row["password_hash"], password):
        log_audit(
            action="LOGIN_FAILED",
            target_table="users",
            target_id=identifier,
            reason="Invalid username/email or password",
        )
        return jsonify({"error": "Invalid credentials."}), 401

    if not user_row["is_active"]:
        return jsonify({"error": "Your account has been deactivated. Contact Admin."}), 403

    execute_query(
        "UPDATE users SET last_login_at = %s WHERE id = %s",
        (datetime.now(), user_row["id"]),
        commit=True,
    )

    session_payload: dict = {
        "id": user_row["id"],
        "username": user_row["username"],
        "email": user_row["email"],
        "role": user_row["role"],
        "full_name": user_row["full_name"],
    }

    if user_row["role"] == "FACULTY":
        fac = execute_query(
            "SELECT id, employee_code, department_id FROM faculty WHERE user_id = %s",
            (user_row["id"],),
            fetch_one=True,
        )
        if fac:
            session_payload["faculty_id"] = fac["id"]
            session_payload["employee_code"] = fac["employee_code"]
            session_payload["department_id"] = fac["department_id"]
    elif user_row["role"] == "STUDENT":
        stu = execute_query(
            "SELECT id, usn, department_id, class_id, semester, section FROM students WHERE user_id = %s",
            (user_row["id"],),
            fetch_one=True,
        )
        if stu:
            session_payload["student_id"] = stu["id"]
            session_payload["usn"] = stu["usn"]
            session_payload["department_id"] = stu["department_id"]
            session_payload["class_id"] = stu["class_id"]

    session.clear()
    session["user"] = session_payload
    session.permanent = False

    log_audit(
        action="USER_LOGIN",
        target_table="users",
        target_id=user_row["id"],
        actor_user_id=user_row["id"],
        actor_role=user_row["role"],
    )

    return jsonify(
        {
            "message": "Login successful.",
            "user": session_payload,
            "redirect_url": _dashboard_url_for_role(user_row["role"]),
        }
    )


@auth_bp.post("/api/auth/logout")
@login_required
def api_logout() -> object:
    user = current_user()
    if user:
        log_audit(
            action="USER_LOGOUT",
            target_table="users",
            target_id=user.get("id"),
            actor_user_id=user.get("id"),
            actor_role=user.get("role"),
        )
    session.clear()
    return jsonify({"message": "Logged out successfully."})


@auth_bp.get("/api/auth/me")
@login_required
def api_me() -> object:
    return jsonify({"user": current_user()})


@auth_bp.post("/api/auth/change-password")
@login_required
def api_change_password() -> object:
    user = current_user()
    data = request.get_json(silent=True) or {}
    err = require_fields(data, ("current_password", "new_password"))
    if err:
        return jsonify({"error": err}), 400

    pwd_err = validate_password_strength(str(data.get("new_password") or ""))
    if pwd_err:
        return jsonify({"error": pwd_err}), 400

    row = execute_query(
        "SELECT password_hash FROM users WHERE id = %s",
        (user["id"],),
        fetch_one=True,
    )
    if not row or not verify_password(row["password_hash"], str(data["current_password"])):
        return jsonify({"error": "Current password is incorrect."}), 400

    execute_query(
        "UPDATE users SET password_hash = %s WHERE id = %s",
        (hash_password(str(data["new_password"])), user["id"]),
        commit=True,
    )
    log_audit(
        action="PASSWORD_CHANGED",
        target_table="users",
        target_id=user["id"],
    )
    return jsonify({"message": "Password updated successfully."})
