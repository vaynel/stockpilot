"""Keys of outside services that are not brokers. The key itself never comes back: only its last characters."""
from datetime import datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import agents, audit, external
from ..auth import current_user, now
from ..db import get_db
from ..errors import ApiError
from ..models import ServiceKey, User, UserSetting
from ..security import decrypt_json, encrypt_json, mask_tail

router = APIRouter()
STATUS = {"key_format": 422, "key_refused": 422, "service_busy": 503, "service_unavailable": 503, "agent_not_installed": 422, "agent_failed": 503, "agent_timeout": 503}


class Service(BaseModel):
    provider: str = Field(description="서비스의 이름표. `dart`, `tavily`, `finnhub`, `anthropic`, `openai`, `google`, `claude_code`, `codex`, `gemini_cli`")
    access: str = Field(description="`key`는 키를 저장해 쓰는 서비스다. `agent`는 서버에 로그인된 코딩 에이전트이고 키가 없다.")
    installed: bool | None = Field(description="에이전트가 서버에 설치돼 있는지. 키로 쓰는 서비스는 `null`이다.")
    name: str = Field(description="화면에 보이는 이름")
    category: str = Field(description="`data`는 자료를 주는 서비스, `ai`는 언어 모델이다.")
    purpose: str = Field(description="이 키로 하는 일")
    configured: bool = Field(description="키를 저장했는지. 에이전트는 연결 확인에 한 번 답했는지다.")
    key_hint: str | None = Field(description="가려진 키. 마지막 네 글자만 보인다.")
    verified_at: datetime | None = Field(description="서비스가 이 키를 마지막으로 받아 준 시각")


class AiChoice(BaseModel):
    provider: str | None = Field(default=None, description="`anthropic`, `openai`, `google` 가운데 하나. 고르지 않았으면 `null`이다.")
    model: str | None = Field(default=None, description="그 서비스의 모델 이름")


class Services(BaseModel):
    services: list[Service]
    ai: AiChoice = Field(description="리포트와 판단에 쓸 AI")


class AiModel(BaseModel):
    id: str
    name: str


class AiModels(BaseModel):
    models: list[AiModel] = Field(description="저장한 키로 쓸 수 있는 모델")


class KeyInput(BaseModel):
    api_key: str = Field(min_length=1, max_length=200, description="서비스가 발급한 키")


def body(db: Session, user: User, provider: str) -> dict:
    known_ = external.PROVIDERS[provider]
    found = db.get(ServiceKey, (user.user_id, provider))
    agent = known_.access == "agent"
    return {"provider": provider, "access": known_.access, "installed": agents.path_of(provider) is not None if agent else None, "name": known_.name, "category": known_.category,
            "purpose": known_.purpose, "configured": bool(found), "key_hint": (found.key_hint or None) if found else None, "verified_at": found.verified_at if found else None}


def is_agent(provider: str) -> bool:
    return external.PROVIDERS[provider].access == "agent"


def ai_choice(db: Session, user: User) -> dict:
    """The chosen language model. A choice whose key was deleted since is no choice."""
    setting = db.get(UserSetting, user.user_id)
    if not setting or not setting.ai_provider or not db.get(ServiceKey, (user.user_id, setting.ai_provider)):
        return {"provider": None, "model": None}
    return {"provider": setting.ai_provider, "model": setting.ai_model}


def stored_key(db: Session, user: User, provider: str) -> str:
    found = db.get(ServiceKey, (user.user_id, known(provider)))
    if not found:
        raise ApiError(404, "service_key_not_found", "provider")
    return decrypt_json(found.secret_ciphertext)["api_key"]


def known(provider: str) -> str:
    if provider not in external.PROVIDERS:
        raise ApiError(404, "service_not_found", "provider")
    return provider


def checked(provider: str, key: str) -> None:
    """Tries the key at its service. The refusal of the service becomes the answer of this API."""
    try:
        external.PROVIDERS[provider].check(key)
    except (external.ServiceError, agents.AgentError) as error:
        raise ApiError(STATUS[error.code], error.code, "provider" if is_agent(provider) else "api_key", retryable=STATUS[error.code] == 503, detail=error.detail or None) from None


@router.get("/settings/service-keys", response_model=Services)
def list_services(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"services": [body(db, user, provider) for provider in external.PROVIDERS], "ai": ai_choice(db, user)}


@router.put("/settings/service-keys/{provider}", response_model=Service)
def save_key(provider: str, data: KeyInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Stores the key only after its service accepted it. A refused key leaves the stored one as it was."""
    if is_agent(known(provider)):
        raise ApiError(422, "no_key_needed", "provider")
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
    """Tries the stored key again. An agent has no key: it is asked for one word, and an agent that answers is connected from then on."""
    if is_agent(known(provider)):
        checked(provider, "")
        found = db.get(ServiceKey, (user.user_id, provider))
        if not found:
            found = ServiceKey(user_id=user.user_id, provider=provider, secret_ciphertext=encrypt_json({}), key_hint="")
            db.add(found)
            audit.record(db, action="service_key.save", outcome="succeeded", user_id=user.user_id, target_type="service_key", target_id=provider, reason_code="agent_connected")
    else:
        checked(provider, stored_key(db, user, provider))
        found = db.get(ServiceKey, (user.user_id, provider))
    found.verified_at = now()
    db.commit()
    return body(db, user, provider)


@router.get("/settings/service-keys/{provider}/models", response_model=AiModels)
def list_models(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Asks the service which models the stored key can use. Only a language model has an answer."""
    key = "" if is_agent(known(provider)) else stored_key(db, user, provider)
    listing = external.PROVIDERS[provider].models
    if not listing:
        raise ApiError(422, "not_a_language_model", "provider")
    try:
        return {"models": listing(key)}
    except external.ServiceError as error:
        raise ApiError(STATUS[error.code], error.code, "provider", retryable=STATUS[error.code] == 503, detail=error.detail or None) from None


@router.put("/settings/ai", response_model=AiChoice)
def choose_ai(body: AiChoice, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Which language model reports and decisions use. The service must have a stored key. Both empty takes the choice away."""
    if bool(body.provider) != bool(body.model):
        raise ApiError(422, "invalid_input", "model")
    if body.provider:
        if known(body.provider) and not external.PROVIDERS[body.provider].models:
            raise ApiError(422, "not_a_language_model", "provider")
        # An agent is chosen once it has answered a check. A service with a key, once the key is stored.
        if not db.get(ServiceKey, (user.user_id, body.provider)):
            raise ApiError(404, "service_key_not_found", "provider")
    setting = db.get(UserSetting, user.user_id)
    if not setting:
        setting = UserSetting(user_id=user.user_id)
        db.add(setting)
    audit.record(db, action="service_key.ai", outcome="succeeded", user_id=user.user_id, target_type="user", target_id=str(user.user_id),
                 changes={"provider": [setting.ai_provider, body.provider], "model": [setting.ai_model, body.model]})
    setting.ai_provider, setting.ai_model = body.provider, (body.model or "").strip()[:100] or None
    db.commit()
    return ai_choice(db, user)


@router.delete("/settings/service-keys/{provider}", status_code=204)
def delete_key(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    found = db.get(ServiceKey, (user.user_id, known(provider)))
    if found:
        db.delete(found)
        audit.record(db, action="service_key.delete", outcome="succeeded", user_id=user.user_id, target_type="service_key", target_id=provider)
        db.commit()
    return Response(status_code=204)
