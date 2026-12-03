"""The audit log: who changed which setting, when, and from what to what."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import audit_admin
from ..db import get_db
from ..errors import ApiError
from ..models import Account, AuditEvent, User

router = APIRouter()
# The first part of an action names its group: session.log_in belongs to session.
GROUPS = ("trading", "assignment", "strategy", "account", "cash_flow", "notification", "service_key", "session", "viewer", "user")
PAGE = 50


def actor_label(event: AuditEvent, names: dict[str, str]) -> str:
    identity = names.get(event.actor_id or "") or (f"계정 #{event.actor_id}" if event.actor_id else None)
    if event.action == "session.log_in" and event.outcome == "failed":
        attempted_id = event.target_id if event.target_type == "user" else event.actor_id
        attempted = names.get(attempted_id or "")
        return f"미인증 (입력 계정 {attempted})" if attempted else "미인증"
    if event.action in {"viewer.add", "viewer.remove"}:
        return "서버 관리 명령"
    if event.actor_type in {"user", "viewer"} and identity:
        return identity
    return "시스템" if event.actor_type == "system" else "확인 불가"


def body(event: AuditEvent, aliases: dict[int, str], names: dict[str, str]) -> dict:
    return {"actor": actor_label(event, names), "viewer": names.get(event.actor_id or "", "삭제한 계정") if event.actor_type == "viewer" else None, "audit_id": str(event.audit_id), "occurred_at": event.occurred_at, "action": event.action, "outcome": event.outcome, "target_type": event.target_type,
            "target_id": event.target_id, "account_id": str(event.account_id) if event.account_id else None,
            # An account deleted since then has no name any more. The record stays.
            "account_alias": aliases.get(event.account_id) if event.account_id else None, "reason_code": event.reason_code,
            # {"field": [before, after]}. Keys and passwords are never recorded.
            "changes": {field: pair(value) for field, value in (event.changes or {}).items()}}


def pair(value) -> list:
    """Older records wrote a new value alone, or as {"before", "after"}. Every one is read as [before, after]."""
    if isinstance(value, dict) and set(value) == {"before", "after"}:
        return [value["before"], value["after"]]
    if isinstance(value, list) and len(value) == 2:
        return value
    return [None, value]


def aliases_of(db: Session, user: User) -> dict[int, str]:
    return dict(db.execute(select(Account.account_id, Account.account_alias).where(Account.user_id == user.user_id)).all())


def actor_names(db: Session, user: User) -> dict[str, str]:
    names = {str(user.user_id): user.login_name}
    names.update((str(i), name) for i, name in db.execute(select(User.user_id, User.login_name).where(User.views_user_id == user.user_id)))
    for target, changes in db.execute(select(AuditEvent.target_id, AuditEvent.changes).where(
        AuditEvent.owner_user_id == user.user_id, AuditEvent.action == "viewer.remove"
    )):
        previous, _ = pair((changes or {}).get("viewer"))
        if target and isinstance(previous, str):
            names.setdefault(target, previous)
    return names


@router.get("/audit")
def list_audit(group: str | None = None, before: str | None = None, user: User = Depends(audit_admin), db: Session = Depends(get_db)):
    """The investor's own records, newest first, a page at a time. `before` is the audit_id the last page ended on."""
    query = select(AuditEvent).where(AuditEvent.owner_user_id == user.user_id)
    if group:
        if group not in GROUPS:
            raise ApiError(422, "invalid_input", "group")
        query = query.where(AuditEvent.action.like(group + ".%"))
    if before:
        if not before.isdigit():
            raise ApiError(422, "invalid_input", "before")
        query = query.where(AuditEvent.audit_id < int(before))
    found = db.scalars(query.order_by(AuditEvent.audit_id.desc()).limit(PAGE + 1)).all()
    aliases, names = aliases_of(db, user), actor_names(db, user)
    return {"events": [body(e, aliases, names) for e in found[:PAGE]], "next_before": str(found[PAGE - 1].audit_id) if len(found) > PAGE else None, "groups": list(GROUPS)}


@router.get("/audit/{audit_id}")
def read_audit(audit_id: str, user: User = Depends(audit_admin), db: Session = Depends(get_db)):
    event = db.get(AuditEvent, int(audit_id)) if audit_id.isdigit() else None
    if not event or event.owner_user_id != user.user_id:
        raise ApiError(404, "audit_not_found", "audit_id")
    return body(event, aliases_of(db, user), actor_names(db, user))
