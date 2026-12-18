"""`frontend/src/catalogue/modelNames.generated.json` is current with the Parameter catalogue."""

import dataclasses
import sys

import pytest

from tests.test_packaging_requirements import BACKEND


def test_generated_model_names_are_current():
    sys.path.insert(0, str(BACKEND / "smoke"))
    try:
        import catalogue_model_names as gen
    finally:
        sys.path.pop(0)
    assert gen.TARGET.read_text("utf-8") == gen.render(), (
        "run python smoke/catalogue_model_names.py --write"
    )


def test_a_catalogue_scope_named_output_is_refused_not_overwritten(monkeypatch):
    from services.asset_schema import catalogue

    first = catalogue.entries()[0]
    monkeypatch.setattr(
        catalogue,
        "entries",
        lambda: (dataclasses.replace(first, scope=catalogue.OUTPUT_SCOPE),),
    )
    with pytest.raises(ValueError, match="reserved for solver output names"):
        catalogue.model_names()
