# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
LG-04 PR1: model-identified OEM equipment and footprints.

No OEM dimension could be admitted (research record:
.scratch/library-gap-implementation/research/lg04-oem-equipment-sources.md), so these tests pin
what holds instead, through the real consumer (pypsa-gui `site_service.asset_footprints`, #712).
LG-04-03: an explicit user envelope is stored and returned literally, and the footprint path
(`site_service`) has no link to the library, so a library edition cannot change it. LG-04-04
(partial): the library schema has no dimension field, so no footprint can come from it, and the
library refuses a rating of 0, NaN, infinity or a negative number by entry and field. These tests
prove the absence of a link; they do not prove a footprint is derived "with a named reason".
LG-04-01, -02, -05 and that named-reason path stay "planned, no consumer": there is no mm
converter, count-based sizing, model-only record type or library-to-footprint apply path to
exercise (GK A conditions O1, O3). The tests import `site_service` from pypsa-gui through a
test-only sys.path entry; gridspine itself imports nothing from pypsa-gui.
"""

import inspect
import json
import sys
from pathlib import Path

import pytest
import yaml

from gridspine.schema.contracts import ContractError
from gridspine.templates.campus_assets import _FIELDS, DEFAULT_PATH, load_asset_library

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pypsa-gui" / "backend"))

from services import site_service as ss  # noqa: E402

ENVELOPE = {"width_m": 12.2, "depth_m": 2.44, "height_m": 2.9}
KEY = "Transformer:T1"
DIMENSION_WORDS = (
    "width",
    "depth",
    "height",
    "footprint",
    "dimension",
    "clearance",
    "area",
)


def _doc():
    return {"version": 1, "sites": [], "asset_footprints": {KEY: dict(ENVELOPE)}}


def _library_variant(tmp_path, mutate):
    data = yaml.safe_load(Path(DEFAULT_PATH).read_text())
    mutate(data)
    p = tmp_path / "lib.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


def test_lg04_03_explicit_envelope_is_stored_and_returned_literally(tmp_path):
    doc = _doc()
    ss.validate_sites(doc)
    ss.write_sites(tmp_path, doc)
    assert json.loads((tmp_path / "sites.json").read_text())["asset_footprints"] == {
        KEY: ENVELOPE
    }
    assert ss.read_sites(tmp_path)["asset_footprints"] == {KEY: ENVELOPE}


def test_lg04_03_the_footprint_path_never_reads_the_library(tmp_path, monkeypatch):
    """A new library edition cannot reach a stored envelope: `site_service` has no link to it."""
    src = inspect.getsource(ss)
    assert "campus_assets" not in src and "load_asset_library" not in src

    def boom(*a, **k):
        raise AssertionError("the footprint path read the asset library")

    monkeypatch.setattr("gridspine.templates.campus_assets.load_asset_library", boom)
    doc = _doc()
    ss.validate_sites(doc)
    ss.write_sites(tmp_path, doc)
    assert ss.read_sites(tmp_path)["asset_footprints"] == {KEY: ENVELOPE}


def test_lg04_04_the_library_schema_has_no_dimension_field():
    lib = load_asset_library()
    fields = {f for fs in _FIELDS.values() for f in fs}
    assert not [f for f in fields if any(w in f.lower() for w in DIMENSION_WORDS)]
    for kind in _FIELDS:
        for entry in lib[kind]:
            assert not [
                k for k in entry if any(w in k.lower() for w in DIMENSION_WORDS)
            ], entry["id"]


@pytest.mark.parametrize("bad", [0, -5.0, float("nan"), float("inf")])
def test_lg04_04_the_library_refuses_an_invalid_rating_naming_entry_and_field(
    tmp_path, bad
):
    def corrupt(d):
        d["transformers"][0]["s_mva"]["value"] = bad

    entry_id = load_asset_library()["transformers"][0]["id"]
    with pytest.raises(ContractError) as err:
        load_asset_library(_library_variant(tmp_path, corrupt))
    assert entry_id in str(err.value) and "s_mva" in str(err.value)
