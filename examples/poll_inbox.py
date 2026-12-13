"""One authorized read. No task claims, receipts or automatic dispatch."""

import os
from pathlib import Path

import httpx

from adc.config import valid_origin
from adc.workers.node import access_headers

origin = valid_origin(os.environ["ADC_ORIGIN"])
project = os.environ["ADC_PROJECT"]
credential = Path(os.environ["ADC_TOKEN_FILE"])
if credential.stat().st_mode & 0o077:
    raise SystemExit("Expected a private file with mode 0600")
headers = {**access_headers(), "Authorization": "Bearer " + credential.read_text().strip()}
with httpx.Client(base_url=origin, headers=headers, timeout=15) as client:
    after = 0
    while True:
        response = client.get(
            f"/api/v1/projects/{project}/events",
            params={"pending": "true", "after": after, "limit": 100},
        )
        response.raise_for_status()
        page = response.json()
        for event in page:
            print(event["id"], event["type"], event["at"])
            after = event["seq"]
        if len(page) < 100:
            break
