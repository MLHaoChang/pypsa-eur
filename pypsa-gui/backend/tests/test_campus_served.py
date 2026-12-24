"""Equipment that serves only a plant takes no default write-off (CAMPUS-DEPR-1)."""

from __future__ import annotations

import pytest
import yaml

from services import campus_electrical_service as ce
from services.campus_served import serving_only_plant
from tests.test_campus_electrical_service import (  # noqa: F401  (fixtures)
    fake_investment,
    hub,
    inv_row,
    user_and_db,
)


def _spec(*extra_cables, units=None):
    """Grid - two transformers - MV; from MV a cable to the hall (load) and one to the PV field."""
    cables = {"HALL": ("MV", "HALL_BUS"), "PV": ("MV", "PV_BUS"), **dict(extra_cables)}
    return {
        "campus": {
            "pcc": {"bus": "GRID"},
            "buses": {"MV": {}, "HALL_BUS": {}, "PV_BUS": {}},
            "transformers": {
                "T2": {"hv_bus": "GRID", "lv_bus": "MV"},
                "T1": {"hv_bus": "GRID", "lv_bus": "MV"},
            },
            "cables": {k: {"from_bus": a, "to_bus": b} for k, (a, b) in cables.items()},
            "units": units
            or {
                "HALL_1": {"kind": "load", "bus": "HALL_BUS"},
                "PV_1": {"kind": "pv", "bus": "PV_BUS"},
            },
        }
    }


NEEDS = {
    "transformer T1+T2",
    "cable HALL",
    "cable PV",
    "switchgear GRID",
    "switchgear MV",
    "switchgear HALL_BUS",
    "switchgear PV_BUS",
    "reactive",
}


def test_the_plants_own_cable_and_switchgear_serve_only_it():
    assert serving_only_plant(_spec(), NEEDS) == {"cable PV", "switchgear PV_BUS"}


def test_a_battery_is_a_plant_and_two_cables_to_it_serve_only_it():
    units = {
        "HALL_1": {"kind": "load", "bus": "HALL_BUS"},
        "B": {"kind": "bess", "bus": "PV_BUS"},
    }
    spec = _spec(("PV_2", ("MV", "PV_BUS")), units=units)
    assert serving_only_plant(spec, {"cable PV", "cable PV_2", "cable HALL"}) == {
        "cable PV",
        "cable PV_2",
    }


def test_a_ring_through_the_plant_serves_the_load():
    spec = _spec(("RING", ("PV_BUS", "HALL_BUS")))
    assert serving_only_plant(spec, NEEDS | {"cable RING"}) == set()


def test_a_site_without_a_load_serves_only_its_plant():
    spec = _spec(units={"PV_1": {"kind": "pv", "bus": "PV_BUS"}})
    assert serving_only_plant(spec, NEEDS) == NEEDS - {
        "cable HALL",
        "switchgear HALL_BUS",
    }


def test_a_load_at_the_connection_point_keeps_its_switchgear():
    units = {
        "L": {"kind": "load", "bus": "GRID"},
        "PV_1": {"kind": "pv", "bus": "PV_BUS"},
    }
    found = serving_only_plant(_spec(units=units), NEEDS)
    assert "switchgear GRID" not in found and "transformer T1+T2" in found


def test_a_need_the_campus_file_does_not_hold_is_not_judged():
    assert serving_only_plant(_spec(), {"cable GONE", "load flow"}) == set()


def test_the_compensation_stands_behind_the_first_transformer():
    """Behind it is only the PV field; the connection point itself also feeds the hall."""
    spec = _spec(("HALL", ("GRID", "HALL_BUS")))
    assert serving_only_plant(spec, {"reactive"}) == {"reactive"}


@pytest.mark.parametrize("load_mw", [40.0, 0.1])  # a 100 kW site reads the same
def test_the_study_hands_voltage_and_use_through_the_route(hub, load_mw):  # noqa: F811
    from routers.results import _ic_campus_from_response
    from tests.test_finance_campus_default_write_off import _resolve

    spec = _spec()
    spec["campus"]["units"]["HALL_1"]["p_mw"] = {"value": load_mw}
    run = fake_investment(
        hub,
        [
            inv_row("cable HALL", "CB_33_AL240", "cable", 1, length_km=1.0),
            inv_row("cable PV", "CB_33_AL240", "cable", 1, length_km=1.0),
        ],
    )
    (run / "campus.yaml").write_text(yaml.safe_dump(spec))
    response = ce.owner_assets_response(hub) | {"stale": False}
    hall, pv = _ic_campus_from_response(response, None, unsaved=False).extras
    assert (hall.voltage_kv, hall.only_plant) == (33.0, False)
    assert (pv.voltage_kv, pv.only_plant) == (33.0, True)
    res = _resolve(
        hall.kind, hall.voltage_kv, only_plant=hall.only_plant, hebesatz_pct=400.0
    )
    assert res.layers[0].depreciation[0].name.endswith(":afa_35")


@pytest.mark.parametrize("damage", [b"campus: [", b"\xff\xfe", None, "unit"])
def test_a_campus_file_that_cannot_be_read_claims_nothing(hub, damage):  # noqa: F811
    """No valid YAML, no UTF-8, no file of the run's own, a unit at a bus the file does not hold. A file
    that is no YAML refuses the list: what stands for the network's equipment is not known either (E6-13)."""
    run = fake_investment(
        hub, [inv_row("cable PV", "CB_33_AL240", "cable", 1, length_km=1.0)]
    )
    (run.parent / ce.CAMPUS_FILE).write_text(yaml.safe_dump(_spec()))
    if damage == "unit":
        units = {"PV_1": {"kind": "pv", "bus": "GONE"}}
        (run / "campus.yaml").write_text(yaml.safe_dump(_spec(units=units)))
    elif damage is None:
        (run / "campus.yaml").unlink(missing_ok=True)
    else:
        (run / "campus.yaml").write_bytes(damage)
    if isinstance(damage, bytes):
        assert ce._only_plant(run, {"cable PV"}) == set()
        with pytest.raises(yaml.YAMLError):
            ce.extra_owner_assets(hub)
        return
    (asset,) = ce.extra_owner_assets(hub)
    assert asset["only_plant"] is False


def test_a_changed_voltage_or_use_changes_the_case_hash_through_the_source_hash(hub):  # noqa: F811
    from tests.test_campus_electrical_service import default_library_text
    from tests.test_campus_ic_replacements import _fold, _hash_fixture

    from services.results.finance_case import finance_case_hash

    def case_hash(library, spec):
        rows = [inv_row("cable PV", "CB_33_AL240", "cable", 1, length_km=1.0)]
        run = fake_investment(hub, rows, library_text=yaml.safe_dump(library))
        (run / "campus.yaml").write_text(yaml.safe_dump(spec))
        extras = tuple(_fold(ce.owner_assets_response(hub)).extras)
        return finance_case_hash(_hash_fixture(extra_assets=extras)), extras[0]

    library = yaml.safe_load(default_library_text())
    first, asset = case_hash(library, _spec())
    ring, looped = case_hash(library, _spec(("RING", ("PV_BUS", "HALL_BUS"))))
    assert asset.only_plant and not looped.only_plant and ring != first
    entry = next(c for c in library["cables"] if c["id"] == "CB_33_AL240")
    entry["vn_kv"]["value"] = 30.0
    changed, other = case_hash(library, _spec())
    assert other.voltage_kv == 30.0 and changed != first
