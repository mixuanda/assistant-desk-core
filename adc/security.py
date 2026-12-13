"""Passwords, scoped capabilities, redaction and authenticated secret storage."""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException


def now() -> int:
    return int(time.time())


def uid(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def json_text(data) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def require(condition, message: str, status: int = 409):
    if not condition:
        raise HTTPException(status, message)


def digest(s: str | bytes) -> str:
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


def token(kind="key") -> str:
    return f"adc_{kind}_" + secrets.token_urlsafe(32)


def password_hash(password: str, salt: bytes | None = None):
    salt = salt or secrets.token_bytes(16)
    result = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=2, maxmem=64 * 1024**2)
    return salt.hex() + "." + result.hex()


def password_ok(password: str, encoded: str):
    candidate = password_hash(password, bytes.fromhex(encoded.split(".")[0]))
    return hmac.compare_digest(candidate, encoded)


class Vault:
    def __init__(self, key):
        self.cipher = AESGCM(key)

    def seal(self, label: str, data: dict) -> str:
        nonce = secrets.token_bytes(12)
        return base64.urlsafe_b64encode(
            nonce + self.cipher.encrypt(nonce, json_text(data).encode(), label.encode())
        ).decode()

    def open(self, label, encoded) -> dict:
        if not encoded:
            return {}
        raw = base64.urlsafe_b64decode(encoded)
        return json.loads(self.cipher.decrypt(raw[:12], raw[12:], label.encode()))


_SECRET_KEYS = re.compile(
    r"(?i)(password|passwd|api[_-]?key|authorization|cookie|access[_-]?token|refresh[_-]?token|"
    r"private[_-]?key|client[_-]?secret|signing[_-]?secret|downloadurl|^token$|^secret$|^signature$)"
)
_SECRETS = [
    re.compile(r"\b(?:whsec_[a-zA-Z0-9+/=_-]{12,}|GOCSPX-[\w-]{8,}|1//[\w-]{16,})"),
    re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"(?i)\b(?:bearer|basic)\s+[a-z\d._+~/=-]{6,}"),
    re.compile(
        r"\b(?:adc_[a-z]+_|sk-|gh[pousr]_|github_pat_|xox[baprs]-|lin_api_|AIza|ya29\.)[\w._-]{8,}"
    ),
    re.compile(
        r"""(?i)\b(?:authorization|cookie|password|passwd|secret|(?:access[_-]?|refresh[_-]?)?token|api[_-]?key|private[_-]?key|client[_-]?secret|signing[_-]?secret|signature|x-(?:amz|goog)-signature|sig)\s*['"]?\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,'"&}]+)"""
    ),
    re.compile(r"""(?i)https?://[^\s/]*:[^\s/@]+@[^\s]+"""),
    re.compile(r"""(?i)[?&](?:code|key|auth|x-goog-credential|x-amz-credential)=[^\s&]+"""),
    re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"),
]


def redact(value: Any):
    if isinstance(value, dict):
        return {k: "[redacted]" if _SECRET_KEYS.search(k) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        for pattern in _SECRETS:
            value = pattern.sub("[redacted]", value)
    return value
