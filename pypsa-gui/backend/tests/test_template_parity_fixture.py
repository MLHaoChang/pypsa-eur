"""`frontend/src/test/fixtures/templateParity.generated.json` is current with the shipped
templates, the asset schema and the Parameter catalogue (the frontend mode-parity test reads it)."""

import subprocess
import sys

from tests.test_packaging_requirements import BACKEND


def test_template_parity_fixture_is_current():
    # A fresh interpreter: other tests in the shard change PyPSA's shared component defaults
    # and the catalogue's caches, which the fixture must not depend on.
    r = subprocess.run(
        [sys.executable, str(BACKEND / "smoke" / "template_parity_fixture.py")],
        cwd=BACKEND,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr[-500:]
