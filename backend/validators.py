"""Input validation helpers."""

from __future__ import annotations

import re
from typing import Any


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def is_valid_email(email: str) -> bool:
    return bool(email and EMAIL_RE.match(email.strip()))


def validate_password(password: str) -> tuple[bool, str]:
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters long."
    return True, ""


def missing_fields(payload: dict[str, Any], required: list[str]) -> list[str]:
    return [f for f in required if not str(payload.get(f, "")).strip()]
