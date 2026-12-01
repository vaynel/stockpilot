"""Outside services that are not brokers: which ones there are, and whether a key of theirs works.

A key is tried against its service before it is stored, so a wrong key is refused at the form and not found weeks
later by the job that needs it.
"""
import re

import httpx
from sqlalchemy.orm import Session

from .models import ServiceKey
from .security import decrypt_json

# Tests replace this to answer without the network.
transport = None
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


# provider -> (name, what the key is for, the check). The order is the order of the screen.
PROVIDERS = {
    "dart": ("DART 전자공시", "금융감독원 전자공시의 공시와 재무 자료를 읽는다. opendart.fss.or.kr에서 인증키를 받는다.", check_dart),
}


def key_of(db: Session, user_id: int, provider: str) -> str | None:
    """The stored key of the investor for a service, for the code that calls the service. None when there is none."""
    found = db.get(ServiceKey, (user_id, provider))
    return decrypt_json(found.secret_ciphertext)["api_key"] if found else None
