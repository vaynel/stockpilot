"""Keys of outside services that are not brokers. The key itself never comes back: only its last characters."""
from datetime import datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import audit, external
from ..auth import current_user, now
from ..db import get_db
from ..errors import ApiError
from ..models import ServiceKey, User
from ..security import decrypt_json, encrypt_json, mask_tail

router = APIRouter()
STATUS = {"key_format": 422, "key_refused": 422, "service_busy": 503, "service_unavailable": 503}


class Service(BaseModel):
    provider: str = Field(description="서비스의 이름표. 지금은 `dart`뿐이다.")
    name: str = Field(description="화면에 보이는 이름")
    purpose: str = Field(description="이 키로 하는 일")
    configured: bool = Field(description="키를 저장했는지")
    key_hint: str | None = Field(description="가려진 키. 마지막 네 글자만 보인다.")
    verified_at: datetime | None = Field(description="서비스가 이 키를 마지막으로 받아 준 시각")


class Services(BaseModel):
    services: list[Service]


class KeyInput(BaseModel):
    api_key: str = Field(min_length=1, max_length=200, description="서비스가 발급한 키")


def body(db: Session, user: User, provider: str) -> dict:
    name, purpose, _ = external.PROVIDERS[provider]
    found = db.get(ServiceKey, (user.user_id, provider))
    return {"provider": provider, "name": name, "purpose": purpose, "configured": bool(found), "key_hint": found.key_hint if found else None, "verified_at": found.verified_at if found else None}


def known(provider: str) -> str:
    if provider not in external.PROVIDERS:
        raise ApiError(404, "service_not_found", "provider")
    return provider


def checked(provider: str, key: str) -> None:
    """Tries the key at its service. The refusal of the service becomes the answer of this API."""
    try:
        external.PROVIDERS[provider][2](key)
    except external.ServiceError as error:
        raise ApiError(STATUS[error.code], error.code, "api_key", retryable=STATUS[error.code] == 503, detail=error.detail or None) from None


@router.get("/settings/service-keys", response_model=Services)
def list_services(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"services": [body(db, user, provider) for provider in external.PROVIDERS]}


@router.put("/settings/service-keys/{provider}", response_model=Service)
def save_key(provider: str, data: KeyInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Stores the key only after its service accepted it. A refused key leaves the stored one as it was."""
    known(provider)
    key = data.api_key.strip()
    checked(provider, key)
    found = db.get(ServiceKey, (user.user_id, provider))
    replaced = bool(found)
    if not found:
        found = ServiceKey(user_id=user.user_id, provider=provider)
        db.add(found)
    found.secret_ciphertext, found.key_hint, found.verified_at = encrypt_json({"api_key": key}), mask_tail(key), now()
    audit.record(db, action="service_key.save", outcome="succeeded", user_id=user.user_id, target_type="service_key", target_id=provider, reason_code="replaced" if replaced else "added")
    db.commit()
    return body(db, user, provider)


@router.post("/settings/service-keys/{provider}/checks", response_model=Service)
def check_key(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Tries the stored key again."""
    found = db.get(ServiceKey, (user.user_id, known(provider)))
    if not found:
        raise ApiError(404, "service_key_not_found", "provider")
    checked(provider, decrypt_json(found.secret_ciphertext)["api_key"])
    found.verified_at = now()
    db.commit()
    return body(db, user, provider)


@router.delete("/settings/service-keys/{provider}", status_code=204)
def delete_key(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = db.get(ServiceKey, (user.user_id, known(provider)))
    if found:
        db.delete(found)
        audit.record(db, action="service_key.delete", outcome="succeeded", user_id=user.user_id, target_type="service_key", target_id=provider)
        db.commit()
    return Response(status_code=204)
