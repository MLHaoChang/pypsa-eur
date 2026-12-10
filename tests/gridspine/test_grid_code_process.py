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


def test_no_shipped_profile_sets_a_process_yet():
    from gridspine.drivers.campus_study import grid_code_profiles

    assert all("process" not in load_grid_code(p) for p in grid_code_profiles())
