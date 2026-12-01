"""Outside services that are not brokers: which ones there are, and whether a key of theirs works.

A key is tried against its service before it is stored, so a wrong key is refused at the form and not found weeks
later by the job that needs it.
"""
import re
from dataclasses import dataclass
from typing import Callable

import httpx
from sqlalchemy.orm import Session

from . import agents
from .models import ServiceKey
from .security import decrypt_json

# Tests replace these to answer without the network. Anthropic's client takes a transport of its own library.
transport = None
anthropic_transport = None
DART = "https://opendart.fss.or.kr/api"


class ServiceError(Exception):
    """code is key_format, key_refused, service_busy or service_unavailable. detail is what the service said."""

    def __init__(self, code: str, detail: str = ""):
        self.code, self.detail = code, detail


def check_dart(key: str) -> None:
    """Asks DART for one disclosure with the key. Raises ServiceError unless DART accepts the key.

    DART answers 200 with a status of its own: 000 found, 013 nothing found (the key is fine), 010 unknown key,
    011 key switched off, 012 not from this address, 020 over the daily number of calls, 901 key expired.
    """
    if not re.fullmatch(r"[0-9A-Za-z]{40}", key):
        raise ServiceError("key_format")
    try:
        with httpx.Client(transport=transport, timeout=15) as client:
            response = client.get(DART + "/list.json", params={"crtfc_key": key, "page_count": "1"})
        data = response.json() if response.status_code == 200 else {}
    except (httpx.HTTPError, ValueError) as error:
        raise ServiceError("service_unavailable", type(error).__name__) from None
    status = str(data.get("status", ""))
    if status in ("000", "013"):
        return
    if status in ("010", "011", "012", "901"):
        raise ServiceError("key_refused", f"DART {status} {str(data.get('message', ''))[:100]}")
    if status == "020":
        raise ServiceError("service_busy", "DART 020")
    raise ServiceError("service_unavailable", f"HTTP {response.status_code} DART {status}")


def _ask(method: str, url: str, **kwargs) -> httpx.Response:
    try:
        with httpx.Client(transport=transport, timeout=15) as client:
            return client.request(method, url, **kwargs)
    except httpx.HTTPError as error:
        raise ServiceError("service_unavailable", type(error).__name__) from None


def _judge(response: httpx.Response, refused: tuple[int, ...] = (400, 401, 403)) -> None:
    """Raises unless the service answered 200. What the service wrote is not passed on: some services repeat the key in it."""
    if response.status_code == 200:
        return
    if response.status_code in refused:
        raise ServiceError("key_refused", f"HTTP {response.status_code}")
    if response.status_code == 429:
        raise ServiceError("service_busy", "HTTP 429")
    raise ServiceError("service_unavailable", f"HTTP {response.status_code}")


def check_tavily(key: str) -> None:
    """Asks Tavily how much of the key's allowance is used. The question costs no search."""
    _judge(_ask("GET", "https://api.tavily.com/usage", headers={"Authorization": "Bearer " + key}))


def check_finnhub(key: str) -> None:
    """Asks Finnhub for one quote."""
    _judge(_ask("GET", "https://finnhub.io/api/v1/quote", params={"symbol": "AAPL", "token": key}))


def anthropic_models(key: str) -> list[dict]:
    """The models the key can use, newest first, through Anthropic's own client. Listing models costs nothing."""
    import anthropic
    import httpx2  # the HTTP library Anthropic's client is built on

    try:
        with anthropic.Anthropic(api_key=key, max_retries=0, timeout=15, http_client=httpx2.Client(transport=anthropic_transport) if anthropic_transport else None) as client:
            return [{"id": m.id, "name": m.display_name} for m in client.models.list(limit=100)]
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
        raise ServiceError("key_refused", f"HTTP {error.status_code}") from None
    except anthropic.RateLimitError:
        raise ServiceError("service_busy", "HTTP 429") from None
    except anthropic.APIStatusError as error:
        raise ServiceError("service_unavailable", f"HTTP {error.status_code}") from None
    except anthropic.APIConnectionError as error:
        raise ServiceError("service_unavailable", type(error).__name__) from None


def openai_models(key: str) -> list[dict]:
    response = _ask("GET", "https://api.openai.com/v1/models", headers={"Authorization": "Bearer " + key})
    _judge(response)
    # The list holds every kind of model. The ones that write text start with gpt, o or chatgpt.
    found = sorted((m for m in response.json().get("data", []) if str(m.get("id", "")).startswith(("gpt-", "o1", "o3", "o4", "chatgpt-"))), key=lambda m: -int(m.get("created", 0)))
    return [{"id": m["id"], "name": m["id"]} for m in found]


def google_models(key: str) -> list[dict]:
    response = _ask("GET", "https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": "200"}, headers={"x-goog-api-key": key})
    _judge(response)
    found = [m for m in response.json().get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
    return [{"id": str(m["name"]).removeprefix("models/"), "name": m.get("displayName") or m["name"]} for m in found]


@dataclass(frozen=True)
class Provider:
    name: str
    # data: a source of market or company data. ai: a language model.
    category: str
    purpose: str
    check: Callable[[str], None]
    # For a language model: the models the key can use. Asking for them is also the check of the key.
    models: Callable[[str], list[dict]] | None = None
    # key: reached with a key the investor stores. agent: a coding agent signed in on the server, with no key.
    access: str = "key"


def _listing(models: Callable[[str], list[dict]]) -> Callable[[str], None]:
    def check(key: str) -> None:
        models(key)

    return check


# The order is the order of the screen.
PROVIDERS: dict[str, Provider] = {
    "dart": Provider("DART 전자공시", "data", "국내 종목의 공시와 재무 자료", check_dart),
    "tavily": Provider("Tavily", "data", "뉴스와 웹 검색", check_tavily),
    "finnhub": Provider("Finnhub", "data", "미국 종목의 재무 지표", check_finnhub),
    "anthropic": Provider("Anthropic Claude", "ai", "리포트와 판단에 쓰는 AI", _listing(anthropic_models), anthropic_models),
    "openai": Provider("OpenAI", "ai", "리포트와 판단에 쓰는 AI", _listing(openai_models), openai_models),
    "google": Provider("Google Gemini", "ai", "리포트와 판단에 쓰는 AI", _listing(google_models), google_models),
    **{key: Provider(agent.name, "ai", "서버에 로그인된 " + agent.name + "로 쓰는 AI. 키가 필요 없다", lambda _, key=key: agents.check(key),
                     lambda _, agent=agent: [{"id": model, "name": name} for model, name in agent.models], "agent") for key, agent in agents.AGENTS.items()},
}


def key_of(db: Session, user_id: int, provider: str) -> str | None:
    """The stored key of the investor for a service, for the code that calls the service. None when there is none."""
    found = db.get(ServiceKey, (user_id, provider))
    return decrypt_json(found.secret_ciphertext)["api_key"] if found else None
