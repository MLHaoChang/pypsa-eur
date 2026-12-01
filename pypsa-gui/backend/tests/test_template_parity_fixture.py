"""`frontend/src/test/fixtures/templateParity.generated.json` is current with the shipped
templates, the asset schema and the Parameter catalogue (the frontend mode-parity test reads it)."""

import sys

from tests.test_packaging_requirements import BACKEND


def test_template_parity_fixture_is_current():
    sys.path.insert(0, str(BACKEND / "smoke"))
    try:
        import template_parity_fixture as gen
    finally:
        sys.path.pop(0)
    assert gen.TARGET.read_text("utf-8") == gen.render(), (
        "run python smoke/template_parity_fixture.py --write"
    )
