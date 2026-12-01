"""The language model an investor chose, asked for text. Reports use it. It never decides an order.

A model is reached with an API key (Anthropic) or through a coding agent signed in on the server (Claude Code, Codex).
"""
from dataclasses import dataclass

from sqlalchemy.orm import Session

from . import agents, external
from .models import ServiceKey, User, UserSetting

MAX_TOKENS = 2000


class AiError(Exception):
    """code says why there is no answer: ai_provider_not_ready, ai_failed, or what the agent said."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Answer:
    text: str
    provider: str
    model: str | None
    input_tokens: int | None
    output_tokens: int | None


def chosen(db: Session, user: User) -> tuple[str, str] | None:
    """The service and model the investor chose, when the service is still connected. None: reports are written by rule."""
    setting = db.get(UserSetting, user.user_id)
    if not setting or not setting.ai_provider or not setting.ai_model or not db.get(ServiceKey, (user.user_id, setting.ai_provider)):
        return None
    return setting.ai_provider, setting.ai_model


def ask(db: Session, user: User, system: str, prompt: str) -> Answer | None:
    """One prompt, one answer, from the chosen model. None when no model is chosen."""
    choice = chosen(db, user)
    if not choice:
        return None
    provider, model = choice
    if provider in agents.AGENTS:
        try:
            found = agents.ask(provider, model, system, prompt)
        except agents.AgentError as error:
            raise AiError(error.code, error.detail) from None
        return Answer(found["text"], provider, found["model"] or model, found["input_tokens"], found["output_tokens"])
    if provider == "anthropic":
        return _anthropic(external.key_of(db, user.user_id, provider), model, system, prompt)
    # OpenAI and Gemini keys are stored and checked, but nothing calls them yet.
    raise AiError("ai_provider_not_ready", provider)


def _anthropic(key: str, model: str, system: str, prompt: str) -> Answer:
    import anthropic
    import httpx2

    transport = external.anthropic_transport
    try:
        with anthropic.Anthropic(api_key=key, max_retries=1, timeout=90, http_client=httpx2.Client(transport=transport) if transport else None) as client:
            message = client.messages.create(model=model, max_tokens=MAX_TOKENS, system=system, messages=[{"role": "user", "content": prompt}])
    except anthropic.APIError as error:
        raise AiError("ai_failed", type(error).__name__) from None
    text = "".join(block.text for block in message.content if block.type == "text")
    if message.stop_reason == "max_tokens" or not text:
        raise AiError("ai_failed", str(message.stop_reason))
    return Answer(text, "anthropic", message.model, message.usage.input_tokens, message.usage.output_tokens)
