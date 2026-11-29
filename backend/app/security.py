import hashlib
import hmac
import json
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet

from .config import settings

_hasher = PasswordHasher()
# Verified when the name is unknown, so a missing user takes as long as a wrong password.
_dummy_hash = _hasher.hash("stockpilot-dummy-password")

KEY_REF = "env:CREDENTIAL_KEY:v1"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored or _dummy_hash, password) and stored is not None
    except VerificationError:
        return False


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def session_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _fernet() -> Fernet:
    return Fernet(settings().credential_key)


def encrypt_json(value: dict) -> bytes:
    return _fernet().encrypt(json.dumps(value).encode())


def decrypt_json(ciphertext: bytes) -> dict:
    return json.loads(_fernet().decrypt(bytes(ciphertext)))


def account_key(broker: str, environment: str, account_number: str) -> str:
    """Keyed hash of an account number: equal numbers give equal keys, and the number cannot be read back."""
    message = f"{broker}:{environment}:{account_number}".encode()
    return hmac.new(settings().credential_key.encode(), message, hashlib.sha256).hexdigest()


def mask_tail(value: str, shown: int = 4) -> str:
    return "••••" + value[-shown:]
