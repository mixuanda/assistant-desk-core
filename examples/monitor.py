"""Read aggregate health using a monitor-only key. Run once per authorized check."""

import json
import os
from pathlib import Path

import httpx

from adc.config import valid_origin
from adc.workers.node import access_headers

keyfile = Path(os.environ["ADC_TOKEN_FILE"])
if keyfile.stat().st_mode & 0o077:
    raise SystemExit("Use a private credential file (0600)")
origin = valid_origin(os.environ["ADC_ORIGIN"])
headers = {**access_headers(), "Authorization": "Bearer " + keyfile.read_text().strip()}
response = httpx.get(
    origin + "/api/v1/projects/" + os.environ["ADC_PROJECT"] + "/monitor", headers=headers, timeout=15
)
response.raise_for_status()
data = response.json()
print(
    json.dumps(
        {
            "as_of": data["as_of"],
            "tasks": data["tasks"],
            "counts": data["counts"],
            "worker_states": [(w["name"], w["availability"]) for w in data["workers"]],
        },
        indent=2,
    )
)
