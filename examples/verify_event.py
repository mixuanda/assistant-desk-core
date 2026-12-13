"""Use before parsing an incoming ADC delivery. Persist event IDs before replying."""

import hashlib
import hmac
import json
import time


def verify(secret: str, headers, body: bytes) -> dict:
    timestamp = headers["X-ADC-Timestamp"]
    if abs(int(time.time()) - int(timestamp)) > 300:
        raise ValueError("Expired delivery")
    content = timestamp.encode("ascii") + b"." + body
    expected = "v1=" + hmac.new(secret.encode(), content, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, headers["X-ADC-Signature"]):
        raise ValueError("Invalid signature")
    data = json.loads(body)
    if data.get("version") != 1 or not data.get("event", {}).get("id"):
        raise ValueError("Unsupported envelope")
    return data
