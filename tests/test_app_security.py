"""Tests for Flask application security, RBAC, CSRF enforcement, and validators."""

from __future__ import annotations

from app import create_app
from backend.security import hash_password, verify_password
from backend.validators import validate_email, validate_phone, validate_semester, validate_usn
from config.settings import parse_mysql_url


def test_health_and_unauthenticated_guards():
    app = create_app({"TESTING": True})
    client = app.test_client()

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "ok"

    for protected_api in [
        "/api/admin/students",
        "/api/faculty/overview",
        "/api/faculty/students",
        "/api/student/dashboard",
        "/api/analytics/overview",
    ]:
        resp = client.get(protected_api)
        assert resp.status_code == 401


def test_csrf_enforced_when_enabled():
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": True})
    client = app.test_client()
    resp = client.post("/api/auth/login", json={"identifier": "admin", "password": "x"})
    assert resp.status_code == 400
    assert "csrf" in resp.get_json()["error"].lower()


def test_rbac_blocks_cross_role_access():
    app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False})
    client = app.test_client()

    with client.session_transaction() as sess:
        sess["user"] = {"id": 99, "role": "STUDENT", "student_id": 1, "usn": "1SI23CS001", "full_name": "Student"}

    assert client.get("/api/admin/students").status_code == 403
    assert client.get("/api/faculty/overview").status_code == 403
    assert client.get("/api/faculty/students").status_code == 403
    assert client.post("/api/face/enroll", json={}).status_code == 403


def test_password_hashing_and_validators():
    pw_hash = hash_password("StrongPass@2026")
    assert pw_hash != "StrongPass@2026"
    assert verify_password(pw_hash, "StrongPass@2026")
    assert not verify_password(pw_hash, "WrongPass")

    assert validate_usn("1SI23CS001")
    assert not validate_usn("ab")
    assert validate_email("student@smartattend.ai")
    assert not validate_email("bad-email")
    assert validate_phone("+91-9900112233")
    assert validate_semester(5) == 5
    assert validate_semester(15) is None


def test_cloud_mysql_url_parser_and_proxy_headers():
    parsed = parse_mysql_url("mysql+pymysql://clouduser:p%40ss%231@db.example.com:3308/railway")
    assert parsed["host"] == "db.example.com"
    assert parsed["port"] == 3308
    assert parsed["user"] == "clouduser"
    assert parsed["password"] == "p@ss#1"
    assert parsed["database"] == "railway"

    app = create_app({"TESTING": True})
    client = app.test_client()
    resp = client.get("/api/health", headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "smartattend.up.railway.app"})
    assert resp.status_code == 200

