# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A campus file, an asset library and a grid-code draft that are wrong are
refused with 422 and a short text, on the save and at the chat card's preview,
which run the same three checks."""

import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_grid_code_service as gc


def nested():
    """A list of lists of lists."""
    v = ["0123456789"] * 10
    for _ in range(2):
        v = [v] * 10
    return v


@pytest.fixture(params=["campus", "library", "draft"])
def check(request, monkeypatch):
    """One of the three checks, on a text."""
    monkeypatch.setattr(ce, "require_capacity_expansion", lambda _project: None)
    return {
        "campus": ce.check_campus_text,
        "library": lambda text: ce.checked_library(None, text),
        "draft": lambda text: gc.check_draft_text("mine", text),
    }[request.param]


def refusal(check, text) -> str:
    with pytest.raises(HTTPException) as exc:
        check(text)
    assert exc.value.status_code == 422
    assert len(exc.value.detail) < 1500
    return exc.value.detail


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("a: " + "[" * 1000 + "]" * 1000, "nested more than 50 deep"),
        ("a: " + "9" * 5000, "a whole number has more than 3000 digits"),
        ("a: &a [*a]", "the value contains itself"),
        ("a: 2030-02-31", "a value cannot be read"),
        ("a: [", "not valid YAML"),
    ],
)
def test_a_text_that_cannot_be_read_is_refused(check, text, match):
    assert match in refusal(check, text)


@pytest.mark.parametrize(
    "value",
    [
        nested(),
        {"value": nested(), "source": "assumed"},
        {"value": 1.0, "source": nested()},
        {"value": 10**400, "source": "assumed"},
        {"value": 1.0, "source": ["assumed"]},
    ],
    ids=["bare", "value", "source", "number", "source list"],
)
def test_a_wrong_field_of_a_campus_file_is_named_in_a_short_text(value):
    pcc = {"bus": "PCC", "vn_kv": 110.0, "vm_pu": value}
    text = yaml.safe_dump({"campus": {"pcc": pcc, "units": {"L": {}}}})
    assert "pcc.PCC.vm_pu" in refusal(ce.check_campus_text, text)


def test_a_wrong_field_of_a_library_is_named_in_a_short_text(monkeypatch):
    monkeypatch.setattr(ce, "require_capacity_expansion", lambda _project: None)
    lib = yaml.safe_load(open(ce.cs.ASSET_LIBRARY_PATH).read())
    lib["discount_rate"] = nested()
    assert "library.discount_rate must be a mapping" in refusal(
        lambda t: ce.checked_library(None, t), yaml.safe_dump(lib)
    )


def test_a_wrong_field_of_a_grid_code_draft_is_named_in_a_short_text():
    profile = ce.cs.load_grid_code("eu_rfg_dcc_ce")
    profile["voltage_bands"][0]["source"] = nested()
    assert "voltage_bands[0] has unknown source" in refusal(
        lambda t: gc.check_draft_text("mine", t), yaml.safe_dump(profile)
    )


def test_a_library_the_app_wrote_is_accepted(monkeypatch):
    """What ``yaml.safe_dump`` writes for one object used twice."""
    monkeypatch.setattr(ce, "require_capacity_expansion", lambda _project: None)
    lib = yaml.safe_load(open(ce.cs.ASSET_LIBRARY_PATH).read())
    lib["cables"][0]["opex_frac"] = lib["cables"][1]["opex_frac"]
    text = yaml.safe_dump(lib)
    assert "*id001" in text
    assert ce.checked_library(None, text) == lib


@pytest.mark.parametrize(
    "text",
    ["a: *" + "x" * 50_000, "? " + "x" * 900 + "y" * 50_000 + "\n: 1"],
    ids=["alias", "key"],
)
def test_a_long_name_is_not_printed_in_full(check, text):
    with pytest.raises(HTTPException) as exc:
        check(text)
    assert exc.value.status_code == 422
    assert len(exc.value.detail) <= 4000
