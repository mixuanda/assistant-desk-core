"""Send one signed, non-dispatching connectivity event to a custom ADC webhook."""

import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx

from adc.config import valid_origin
from adc.workers.node import access_headers

origin = valid_origin(os.environ.get("ADC_EVENTS_ORIGIN") or os.environ["ADC_ORIGIN"])
connection = os.environ["ADC_CONNECTION"]
if not connection.startswith("con_") or not connection[4:].isalnum():
    raise SystemExit("Use the connection ID from the signed webhook's detail view")
secret = Path(os.environ["ADC_SIGNING_SECRET_FILE"])
if secret.stat().st_mode & 0o077:
    raise SystemExit("Use a private secret file (0600)")
event_id = sys.argv[1] if len(sys.argv) == 2 else str(uuid4())
raw = json.dumps(
    {
        "version": 1,
        "event": {
            "id": event_id,
            "source": "sample-sender",
            "type": "connection.probe",
            "summary": "Confirm the signed delivery path.",
        },
    },
    separators=(",", ":"),
).encode()
timestamp = str(int(time.time()))
mac = hmac.new(secret.read_bytes().strip(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
headers = {
    **access_headers(),
    "Content-Type": "application/json",
    "X-ADC-Timestamp": timestamp,
    "X-ADC-Signature": "v1=" + mac,
}
response = httpx.post(origin + "/hooks/" + connection, headers=headers, content=raw, timeout=15)
response.raise_for_status()
receipt = response.json()
print(json.dumps({"event_id": event_id, "entry": receipt["id"], "duplicate": receipt["duplicate"]}))
