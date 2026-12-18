# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
LG-04 PR1: model-identified OEM equipment and footprints.

No OEM dimension could be admitted (research record:
.scratch/library-gap-implementation/research/lg04-oem-equipment-sources.md), so these tests pin
what holds instead, through the real consumer (pypsa-gui `site_service.asset_footprints`, #712).
LG-04-03: an explicit user envelope stays byte-equal whatever the library does. LG-04-04: the
library never supplies a footprint, and a rating that is 0, NaN or negative is refused by name.
LG-04-01, -02 and -05 stay "planned, no consumer": there is no mm converter, count-based sizing
or library-to-footprint apply path to exercise (GK A condition O1).
"""

import copy
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pypsa-gui" / "backend"))

from services import site_service as ss  # noqa: E402

from gridspine.schema.contracts import ContractError  # noqa: E402
from gridspine.templates.campus_assets import DEFAULT_PATH, load_asset_library  # noqa: E402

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


def test_lg04_03_explicit_envelope_is_byte_equal_when_the_library_changes(tmp_path):
    doc = _doc()
    ss.validate_sites(doc)
    ss.write_sites(tmp_path, doc)
    stored = (tmp_path / "sites.json").read_bytes()
    returned = ss.read_sites(tmp_path)
    assert returned["asset_footprints"][KEY] == ENVELOPE

    def reprice(
        d,
    ):  # a new library edition: other prices and another transformer rating
        d["transformers"][0]["capex_eur"]["value"] += 1
        d["transformers"][0]["s_mva"]["value"] *= 2

    for lib in (
        load_asset_library(),
        load_asset_library(_library_variant(tmp_path, reprice)),
    ):
        assert lib["transformers"]
        assert (tmp_path / "sites.json").read_bytes() == stored
        assert ss.read_sites(tmp_path)["asset_footprints"][KEY] == ENVELOPE
        assert ss.serialise(ss.read_sites(tmp_path)) == stored.decode()


def test_lg04_04_the_library_carries_no_dimension_field():
    lib = load_asset_library()
    for kind in (
        "transformers",
        "cables",
        "capacitor_banks",
        "shunt_reactors",
        "statcoms",
        "switchgear",
    ):
        for entry in lib[kind]:
            assert not [
                k for k in entry if any(w in k.lower() for w in DIMENSION_WORDS)
            ], entry["id"]


def test_lg04_04_no_footprint_is_derived_for_a_model_only_asset(tmp_path):
    doc = {"version": 1, "sites": []}
    before = copy.deepcopy(doc)
    ss.validate_sites(doc)
    ss.write_sites(tmp_path, doc)
    load_asset_library()
    assert ss.read_sites(tmp_path).get("asset_footprints", {}) == {}
    assert doc == before


@pytest.mark.parametrize("bad", [0, -5.0, float("nan"), float("inf")])
def test_lg04_04_an_invalid_rating_is_refused_naming_the_entry_and_field(tmp_path, bad):
    def corrupt(d):
        d["transformers"][0]["s_mva"]["value"] = bad

    entry_id = load_asset_library()["transformers"][0]["id"]
    with pytest.raises(ContractError) as err:
        load_asset_library(_library_variant(tmp_path, corrupt))
    assert entry_id in str(err.value) and "s_mva" in str(err.value)
