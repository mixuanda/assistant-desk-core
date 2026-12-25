"""Import order for stand-alone organization clients must not depend on the web app."""

import subprocess
import sys
from pathlib import Path

import pytest

import adc


@pytest.mark.parametrize(
    "first", ["enterprise", "pilots", "protocols.enterprise", "integrations", "intake_receipts"]
)
def test_private_client_cold_start(first):
    root = Path(adc.__file__).resolve().parent.parent
    # The in-process test client has already loaded most modules by collection time.
    probe = (
        f"import adc.{first}; "
        "from adc import enterprise, pilots, transfer; "
        "from pathlib import Path; "
        "assert Path(enterprise.__file__).resolve().parent.parent == Path.cwd(); "
        "assert pilots.Offer.model_fields['selection'].annotation is enterprise.Selection"
    )
    process = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert process.returncode == 0, process.stderr
