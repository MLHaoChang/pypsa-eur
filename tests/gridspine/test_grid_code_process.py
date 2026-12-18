"""
The optional ``process`` key of a grid-code profile (owner decision GRID-04; GK A G4-6).

It names the submission chain the profile puts in force (``trgc``, the SAGC
Technical Requirements for Grid Connection chain). Absent is valid; any other
value or type is refused, naming the profile and the key.
"""

import copy

import pytest

from gridspine.schema.contracts import ContractError
from gridspine.templates.grid_codes import (
    PROCESSES,
    PROFILE_KEYS,
    load_grid_code,
    validate_profile,
)

BASE = load_grid_code("generic_assumed", raw=True)


def test_process_is_a_known_key_with_trgc_its_one_value():
    assert "process" in PROFILE_KEYS and PROCESSES == ("trgc",)


def test_absent_is_valid_and_sets_no_process():
    assert "process" not in validate_profile("mine", copy.deepcopy(BASE))


def test_trgc_is_kept():
    assert (
        validate_profile("mine", {**copy.deepcopy(BASE), "process": "trgc"})["process"]
        == "trgc"
    )


@pytest.mark.parametrize(
    "bad", ["TRGC", "rfg", "", 1, True, None, ["trgc"], {"id": "trgc"}]
)
def test_any_other_value_or_type_is_refused_naming_profile_and_key(bad):
    with pytest.raises(
        ContractError,
        match=r"grid-code profile 'mine': process must be one of \['trgc'\]",
    ):
        validate_profile("mine", {**copy.deepcopy(BASE), "process": bad})


def test_only_the_shipped_sagc_profile_puts_trgc_in_force_and_its_limits_are_all_assumed():
    """GRID-04a: SAGC with its limits assumed until the code is uploaded."""
    from gridspine.drivers.campus_study import grid_code_profiles

    processes = {p: load_grid_code(p).get("process") for p in grid_code_profiles()}
    assert processes == {
        "eu_rfg_dcc_ce": None,
        "generic_assumed": None,
        "us_ieee2800_nerc": None,
        "sagc_assumed": "trgc",
    }
    sagc = load_grid_code("sagc_assumed")
    assert sagc["title"].startswith("SAGC (Saudi Arabian Grid Code), limits assumed")
    limits = [v for v in sagc.values() if isinstance(v, dict)]
    limits += [b for b in sagc["voltage_bands"]]
    assert limits and all(lim.get("source") == "assumed" for lim in limits)


def test_the_sagc_assumed_limits_stay_the_generic_profiles():
    """
    GRID-04a: until the code is uploaded, every SAGC limit is the generic profile's. Only the title,
    the clause wording and ``process`` differ, so an edit to one profile's numbers fails here.
    """

    def numbers(p):
        if isinstance(p, dict):
            return {
                k: numbers(v)
                for k, v in p.items()
                if k not in ("title", "clause", "process")
            }
        if isinstance(p, list):
            return [numbers(v) for v in p]
        return p

    sagc = load_grid_code("sagc_assumed", raw=True)
    assert sagc["process"] == "trgc"
    assert numbers(sagc) == numbers(BASE)
