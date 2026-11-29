import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .errors import ApiError
from .models import LoginSession, User
from .security import new_session_token, session_hash

COOKIE = "stockpilot_session"


def now() -> datetime:
    return datetime.now(timezone.utc)


def start_session(db: Session, response: Response, user: User) -> None:
    token = new_session_token()
    hours = settings().session_hours
    db.add(LoginSession(session_key_hash=session_hash(token), user_id=user.user_id, expires_at=now() + timedelta(hours=hours)))
    response.set_cookie(COOKIE, token, max_age=hours * 3600, httponly=True, samesite="lax", secure=settings().cookie_secure, path="/")


def current_session(request: Request, db: Session = Depends(get_db)) -> LoginSession:
    token = request.cookies.get(COOKIE)
    session = db.get(LoginSession, session_hash(token)) if token else None
    if not session or session.revoked_at or session.expires_at <= now():
        raise ApiError(401, "session_expired")
    return session


def current_user(session: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    user = db.scalar(select(User).where(User.user_id == session.user_id))
    if not user:
        raise ApiError(401, "session_expired")
    return user


def same_origin(request: Request) -> None:
    """A browser sends Origin on cross-site writes. A write from another site is refused even if it carries the cookie."""
    origin = request.headers.get("origin")
    if request.method in ("GET", "HEAD", "OPTIONS") or not origin:
        return
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    if origin.split("://", 1)[-1] != host:
        raise ApiError(403, "cross_site_request")


class Throttle:
    """Counts failed logins per name and address in memory. Five failures lock that pair for five minutes."""

    LIMIT, WINDOW = 5, 300.0

    def __init__(self):
        self.failures: dict[str, list[float]] = {}

    def check(self, key: str) -> None:
        recent = [t for t in self.failures.get(key, []) if t > time.monotonic() - self.WINDOW]
        self.failures[key] = recent
        if len(recent) >= self.LIMIT:
            raise ApiError(429, "too_many_attempts", retryable=True)

    def fail(self, key: str) -> None:
        self.failures.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        self.failures.pop(key, None)


throttle = Throttle()
