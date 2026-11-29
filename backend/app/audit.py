import uuid

from sqlalchemy.orm import Session

from .models import AuditEvent


def record(db: Session, *, action: str, outcome: str, user_id: int | None, target_type: str, target_id: str | None = None,
           account_id: int | None = None, reason_code: str | None = None, changes: dict | None = None) -> None:
    """Adds one audit row to the caller's transaction. Never put a key, a token or a password in changes."""
    key = uuid.uuid4().hex
    db.add(AuditEvent(event_key=key, request_id=key, owner_user_id=user_id, actor_type="user" if user_id else "anonymous",
                      actor_id=str(user_id) if user_id else None, account_id=account_id, action=action, target_type=target_type,
                      target_id=target_id, outcome=outcome, reason_code=reason_code, changes=changes))
