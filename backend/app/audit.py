import uuid

from sqlalchemy.orm import Session

from .models import AuditEvent


def record(db: Session, *, action: str, outcome: str, user_id: int | None, target_type: str, target_id: str | None = None,
           account_id: int | None = None, reason_code: str | None = None, changes: dict | None = None, viewer_id: int | None = None) -> None:
    """Adds one audit row to the caller's transaction. Never put a key, a token or a password in changes.

    `user_id` is the investor whose log the row belongs to. `viewer_id` names a viewer of that investor who did it.
    """
    key = uuid.uuid4().hex
    actor_type = "viewer" if viewer_id else "user" if user_id else "anonymous"
    actor_id = str(viewer_id or user_id) if user_id else None
    if action in {"viewer.add", "viewer.remove"}:
        actor_type, actor_id = "system", None
    elif action == "session.log_in" and outcome == "failed":
        target_type, target_id = "user", actor_id
        actor_type, actor_id = "anonymous", None
    db.add(AuditEvent(event_key=key, request_id=key, owner_user_id=user_id, actor_type=actor_type,
                      actor_id=actor_id, account_id=account_id, action=action, target_type=target_type,
                      target_id=target_id, outcome=outcome, reason_code=reason_code, changes=changes))
