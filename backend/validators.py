"""Input validation helpers for SmartAttend AI."""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

USN_REGEX = re.compile(r"^[A-Za-z0-9_-]{4,30}$")
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_REGEX = re.compile(r"^[0-9+\-\s()]{7,20}$")
CODE_REGEX = re.compile(r"^[A-Za-z0-9_-]{2,30}$")


def clean_str(value: Any, max_len: int = 255) -> str:
    """Strip and truncate a string safely."""
    if value is None:
        return ""
    return str(value).strip()[:max_len]


def require_fields(payload: dict[str, Any], fields: Iterable[str]) -> Optional[str]:
    """Return an error message if any required field is missing or blank."""
    for field in fields:
        val = payload.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            return f"Missing required field: {field}"
    return None


def validate_usn(usn: str) -> bool:
    return bool(USN_REGEX.match(usn or ""))


def validate_email(email: str) -> bool:
    return bool(EMAIL_REGEX.match(email or ""))


def validate_phone(phone: str) -> bool:
    return bool(PHONE_REGEX.match(phone or ""))


def validate_code(code: str) -> bool:
    return bool(CODE_REGEX.match(code or ""))


def validate_semester(sem: Any) -> Optional[int]:
    try:
        val = int(sem)
    except (TypeError, ValueError):
        return None
    return val if 1 <= val <= 10 else None


def validate_password_strength(password: str) -> Optional[str]:
    if not password or len(password) < 6:
        return "Password must be at least 6 characters long."
    return None
