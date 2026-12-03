"""
A campus declares its plant (GC-04e): ``pcc.plant: {unit, transformer}`` is
resolved at ingest to a ``psse_pack.Plant`` on its declared PoC transformer,
or refused with the field path. Oracles are hand-written literals: the test
campus builds TR1 as pandapower trafo 0 and the PCC as bus 0.
"""

import copy

import pytest

from gridspine.handoff.dyr_writer import PocBranch
from gridspine.handoff.psse_pack import Plant
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_campus_island_frequency_driver import campus_spec


def declaring(**plant):
    s = campus_spec()
    s["campus"]["pcc"]["plant"] = plant
    return s


def test_the_declared_plant_is_its_unit_on_its_poc_transformer():
    assert build_campus(declaring(unit="PV1", transformer="TR1")).plant == Plant(
        "PV1", PocBranch("trafo", 0, 0)
    )
    assert build_campus(declaring(unit="PV1", transformer="TR2")).plant == Plant(
        "PV1", PocBranch("trafo", 1, 0)
    )


def test_a_campus_without_the_key_declares_no_plant_and_builds_as_before():
    plain, declared = (
        build_campus(campus_spec()),
        build_campus(declaring(unit="PV1", transformer="TR1")),
    )
    assert plain.plant is None
    assert plain.params.equals(declared.params) and plain.units.equals(declared.units)
    assert plain.assumptions == declared.assumptions


def test_the_lv_end_of_a_transformer_is_not_the_poc():
    s = declaring(unit="PV1", transformer="TR3")
    s["campus"]["buses"]["LV1"] = {"vn_kv": 0.4}
    s["campus"]["transformers"]["TR3"] = {
        **copy.deepcopy(s["campus"]["transformers"]["TR1"]),
        "hv_bus": "MV1",
        "lv_bus": "LV1",
        "vn_hv_kv": s["campus"]["transformers"]["TR1"]["vn_lv_kv"],
    }
    s["campus"]["transformers"]["TR3"]["vn_lv_kv"] = {
        **s["campus"]["transformers"]["TR3"]["vn_lv_kv"],
        "value": 0.4,
    }
    with pytest.raises(
        ContractError,
        match=r"^campus\.pcc\.plant\.transformer: 'TR3' does not touch the PCC bus 'PCC'$",
    ):
        build_campus(s)


@pytest.mark.parametrize(
    "plant, message",
    [
        (
            {"unit": "GEN1", "transformer": "TR1"},
            r"^campus\.pcc\.plant\.unit: 'GEN1' is not a grid-following converter",
        ),
        (
            {"unit": "UPS1", "transformer": "TR1"},
            r"^campus\.pcc\.plant\.unit: 'UPS1' is not a grid-following converter",
        ),
        (
            {"unit": "BESS1", "transformer": "TR1"},
            r"^campus\.pcc\.plant\.unit: 'BESS1' is not a grid-following converter",
        ),
        (
            {"unit": "DC_LOAD", "transformer": "TR1"},
            r"^campus\.pcc\.plant\.unit: 'DC_LOAD' is not a grid-following converter",
        ),
        (
            {"unit": "PV9", "transformer": "TR1"},
            r"^campus\.pcc\.plant\.unit: 'PV9' is not a unit of this campus$",
        ),
        (
            {"unit": "PV1", "transformer": "TR9"},
            r"^campus\.pcc\.plant\.transformer: 'TR9' is not a transformer of this campus$",
        ),
        (
            {"unit": "PV1"},
            r"^campus\.pcc\.plant\.transformer: needs a transformer name, got None$",
        ),
        (
            {"transformer": "TR1"},
            r"^campus\.pcc\.plant\.unit: needs a unit id, got None$",
        ),
        (
            {"unit": "", "transformer": "TR1"},
            r"^campus\.pcc\.plant\.unit: needs a unit id, got ''$",
        ),
        (
            {"unit": "PV1", "transformer": True},
            r"^campus\.pcc\.plant\.transformer: needs a transformer name, got True$",
        ),
        (
            {"unit": "PV1", "transformer": 1},
            r"^campus\.pcc\.plant\.transformer: '1' is not a transformer of this campus$",
        ),
        (
            {"unit": "PV1", "transformer": ["TR1"]},
            r"^campus\.pcc\.plant\.transformer: needs a transformer name, got \['TR1'\]$",
        ),
        (
            {"unit": "PV1", "transformer": "TR1", "members": ["PV1"]},
            r"^campus\.pcc\.plant\.members: a single aggregated plant unit only",
        ),
        (
            {"unit": "PV1", "transformer": "TR1", "branch": 0},
            r"^campus\.pcc\.plant: unknown field\(s\) \['branch'\]",
        ),
    ],
)
def test_a_plant_that_is_not_a_grid_following_unit_on_a_pcc_transformer_is_refused(
    plant, message
):
    with pytest.raises(ContractError, match=message):
        build_campus(declaring(**plant))


def test_a_plant_that_is_not_a_mapping_is_refused():
    s = campus_spec()
    for plant in (
        "PV1",
        "members",
    ):  # a string naming the refused sub-key is not a mapping either
        s["campus"]["pcc"]["plant"] = plant
        with pytest.raises(
            ContractError, match=r"^campus\.pcc\.plant: expected a mapping, got str$"
        ):
            build_campus(s)


def test_a_yaml_integer_transformer_name_is_compared_as_its_name():
    s = campus_spec()
    trafos = s["campus"]["transformers"]
    trafos[7] = trafos.pop("TR1")  # now pandapower trafo 1, after TR2
    s["campus"]["pcc"]["plant"] = {"unit": "PV1", "transformer": 7}
    assert build_campus(s).plant == Plant("PV1", PocBranch("trafo", 1, 0))


@pytest.mark.parametrize("key", ["buses", "transformers", "cables", "units"])
@pytest.mark.parametrize("bad, kind", [("oops", "str"), (["oops"], "list")])
def test_a_section_that_is_not_a_mapping_is_refused_by_name(key, bad, kind):
    """
    GK A2 M1: a string or list section is a ContractError naming it, not
    an AttributeError the freeze would answer with a 500.
    """
    spec = copy.deepcopy(campus_spec())
    spec["campus"][key] = bad
    with pytest.raises(
        ContractError, match=rf"^campus\.{key} must be a mapping, got {kind}$"
    ):
        build_campus(spec)


def test_an_empty_section_is_read_as_no_entries_not_as_a_wrong_type():
    """
    ``cables:`` with nothing under it is YAML null: the campus is read without
    cables (here leaving MV2 unconnected), not refused as a non-mapping.
    """
    spec = copy.deepcopy(campus_spec())
    spec["campus"]["cables"] = None
    with pytest.raises(ContractError, match=r"are not connected to the PCC"):
        build_campus(spec)
