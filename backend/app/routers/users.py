import re

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit
from ..auth import COOKIE, can_read_audit, current_session, now, signed_in_user, start_session, throttle
from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..models import LoginSession, User
from ..security import hash_password, verify_password

router = APIRouter()
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


def body_of(db: Session, user: User) -> dict:
    """Who is signed in. A viewer also learns whose screens it sees, and the screens learn to offer no changes."""
    owner = db.get(User, user.views_user_id) if user.role == "viewer" and user.views_user_id else None
    return {"user_id": str(user.user_id), "username": user.login_name, "role": user.role, "can_read_audit": can_read_audit(user),
            "viewing": owner.login_name if owner else None}


def owner_of(user: User) -> dict:
    """Whose audit log a login belongs to: a viewer's logins are recorded for the owner it sees."""
    return {"user_id": user.views_user_id, "viewer_id": user.user_id} if user.role == "viewer" else {"user_id": user.user_id}


def signup_open(db: Session) -> bool:
    mode = settings().signup_mode
    return mode == "open" or (mode == "first_user" and not db.scalar(select(func.count()).select_from(User)))


@router.get("/setup")
def setup(db: Session = Depends(get_db)):
    """What the login screen needs before anyone is signed in: whether it may offer sign-up."""
    return {"signup_open": signup_open(db)}


@router.post("/users", status_code=201)
def sign_up(body: Credentials, response: Response, db: Session = Depends(get_db)):
    if not signup_open(db):
        raise ApiError(403, "signup_closed")
    name = body.username.strip().lower()
    if not NAME.fullmatch(name):
        raise ApiError(422, "invalid_username", "username")
    if len(body.password) < 10:
        raise ApiError(422, "password_too_short", "password")
    user = User(login_name=name, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise ApiError(409, "username_taken", "username") from None
    audit.record(db, action="user.sign_up", outcome="succeeded", user_id=user.user_id, target_type="user", target_id=str(user.user_id))
    start_session(db, response, user)
    db.commit()
    return body_of(db, user)


@router.post("/sessions", status_code=201)
def log_in(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    name = body.username.strip().lower()
    key = name + "|" + (request.client.host if request.client else "")
    throttle.check(key)
    user = db.scalar(select(User).where(User.login_name == name))
    # An unknown name and a wrong password give the same answer, in about the same time.
    if not verify_password(user.password_hash if user else None, body.password) or not user:
        throttle.fail(key)
        audit.record(db, action="session.log_in", outcome="failed", target_type="session", reason_code="authentication_failed", **(owner_of(user) if user else {"user_id": None}))
        db.commit()
        raise ApiError(401, "authentication_failed")
    throttle.clear(key)
    start_session(db, response, user)
    audit.record(db, action="session.log_in", outcome="succeeded", target_type="session", **owner_of(user))
    db.commit()
    return body_of(db, user)


@router.get("/sessions/current")
def who(user: User = Depends(signed_in_user), db: Session = Depends(get_db)):
    return body_of(db, user)


@router.delete("/sessions/current", status_code=204)
def log_out(response: Response, session: LoginSession = Depends(current_session), db: Session = Depends(get_db)):
    session.revoked_at = now()
    db.merge(session)
    user = db.get(User, session.user_id)
    audit.record(db, action="session.log_out", outcome="succeeded", target_type="session", **owner_of(user))
    db.commit()
    response.delete_cookie(COOKIE, path="/")
