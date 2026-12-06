"""Bearer-token verification; guest identity and room come only from a signed token."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re

import jwt


class AuthError(Exception):
    """Raised when a request carries invalid or missing trusted guest credentials."""


@dataclass(frozen=True)
class AuthenticatedCaller:
    subject: str
    room: str | None
    role: str


_CLOCK_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def caller_from_headers(headers: Mapping[str, str], secret: str) -> AuthenticatedCaller:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthError("Missing bearer token.")
    try:
        claims = jwt.decode(
            token.strip(), secret, algorithms=["HS256"], options={"require": ["exp", "sub"]}
        )
    except jwt.PyJWTError as exc:
        raise AuthError("Invalid or expired token.") from exc

    subject = str(claims.get("sub", "")).strip()
    if not subject:
        raise AuthError("Token has no subject identity.")
    role = str(claims.get("role", "guest")).strip().lower()
    room_raw = claims.get("room")
    room = str(room_raw).strip() if room_raw is not None and str(room_raw).strip() else None
    if role == "guest" and not room:
        raise AuthError("Guest token is missing trusted room claim.")
    return AuthenticatedCaller(subject=subject.upper() if role == "guest" else subject, room=room, role=role)


def idempotency_key_from_headers(headers: Mapping[str, str]) -> str:
    key = headers.get("idempotency-key", "").strip()
    if not key or len(key) > 200:
        raise AuthError("A valid Idempotency-Key header is required for write actions.")
    return key


def demo_clock_from_headers(headers: Mapping[str, str], default_clock: str | None) -> str | None:
    raw = headers.get("x-demo-clock", "").strip()
    if not raw:
        return default_clock
    if not _CLOCK_RE.match(raw):
        return default_clock
    return raw
