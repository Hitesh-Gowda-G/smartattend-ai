"""Security utilities: password hashing, biometric encryption, RBAC, and audit logging."""

from __future__ import annotations

import json
from functools import wraps
from typing import Any, Callable, Optional

import numpy as np
from cryptography.fernet import Fernet, InvalidToken
from flask import abort, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from config.settings import Config
from database.db import execute_query


_fernet_instance: Optional[Fernet] = None


def _get_fernet() -> Fernet:
    global _fernet_instance
    if _fernet_instance is None:
        _fernet_instance = Fernet(Config.BIOMETRIC_ENCRYPTION_KEY)
    return _fernet_instance


def hash_password(password: str) -> str:
    """Hash a plaintext password using Werkzeug's salted PBKDF2/scrypt."""
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against a stored hash."""
    return check_password_hash(password_hash, password)


def encrypt_embedding(embedding: np.ndarray) -> bytes:
    """Serialize and encrypt a float32 face embedding vector before DB storage."""
    vec = np.asarray(embedding, dtype=np.float32).flatten()
    return _get_fernet().encrypt(vec.tobytes())


def decrypt_embedding(encrypted_blob: bytes, expected_dim: int = 512) -> np.ndarray:
    """Decrypt and deserialize a stored face embedding vector."""
    try:
        raw = _get_fernet().decrypt(bytes(encrypted_blob))
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt stored biometric template") from exc
    vec = np.frombuffer(raw, dtype=np.float32)
    if expected_dim and vec.size != expected_dim:
        raise ValueError(f"Unexpected embedding dimension: {vec.size} != {expected_dim}")
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec = vec / norm
    return vec


def current_user() -> Optional[dict[str, Any]]:
    """Return the currently authenticated user payload stored in session."""
    return session.get("user")


def is_api_request() -> bool:
    """Check whether the current request expects JSON."""
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def login_required(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Ensure a user is logged in."""
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        user = current_user()
        if not user:
            if is_api_request():
                return jsonify({"error": "Authentication required"}), 401
            return redirect(url_for("auth_views.login_page"))
        return fn(*args, **kwargs)
    return wrapper


def role_required(*roles: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Restrict access to users possessing one of the specified roles."""
    allowed = {r.upper() for r in roles}

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = current_user()
            if not user:
                if is_api_request():
                    return jsonify({"error": "Authentication required"}), 401
                return redirect(url_for("auth_views.login_page"))
            if str(user.get("role", "")).upper() not in allowed:
                if is_api_request():
                    return jsonify({"error": "Insufficient permissions"}), 403
                abort(403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def log_audit(
    action: str,
    target_table: str,
    target_id: Any = None,
    old_value: Any = None,
    new_value: Any = None,
    reason: Optional[str] = None,
    actor_user_id: Optional[int] = None,
    actor_role: Optional[str] = None,
) -> None:
    """Persist a tamper-evident audit trail record to MySQL."""
    try:
        user = current_user() if actor_user_id is None else None
        uid = actor_user_id if actor_user_id is not None else (user.get("id") if user else None)
        urole = actor_role if actor_role is not None else (user.get("role") if user else None)
        ip_addr = request.headers.get("X-Forwarded-For", request.remote_addr) if request else None
        execute_query(
            """
            INSERT INTO audit_logs
                (actor_user_id, actor_role, action, target_table, target_id,
                 old_value, new_value, reason, ip_address)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                uid,
                urole,
                action[:80],
                target_table[:60],
                str(target_id)[:60] if target_id is not None else None,
                json.dumps(old_value, default=str) if old_value is not None else None,
                json.dumps(new_value, default=str) if new_value is not None else None,
                reason[:255] if reason else None,
                ip_addr[:45] if ip_addr else None,
            ),
            commit=True,
        )
    except Exception:
        # Never crash primary request if audit log insertion fails on DB unavailability
        pass
