"""Engine check E2-23: the API answers "saved" only for what it stored."""

import pypsa
import pytest
from services.transformer_rules import _sanitise_transformer_type

TYPES = "/api/network/transformers"


@pytest.fixture
def grid(client):
    client.post("/api/network/reset")
    for bus, kv in (("hv", 110.0), ("lv", 20.0)):
        assert (
            client.post(
                "/api/network/buses", json={"name": bus, "v_nom": kv}
            ).status_code
            == 201
        )
    return client


def _trafo(name="t1", **more):
    return {
        "name": name,
        "bus0": "hv",
        "bus1": "lv",
        "s_nom": 40.0,
        "x": 0.12,
        "r": 0.01,
        **more,
    }


def _row(client, path, name):
    return next(r for r in client.get(path).json() if r["name"] == name)


def test_an_unknown_transformer_type_is_refused_by_name_on_every_path(grid):
    r = grid.post(TYPES, json=_trafo(type="40 MVA 110/20 kX"))
    assert (
        r.status_code == 422 and "“40 MVA 110/20 kX”" in r.json()["detail"]["message"]
    )
    assert grid.get(TYPES).json() == []
    known = str(pypsa.Network().transformer_types.index[0])
    assert grid.post(TYPES, json=_trafo(type=f" {known} ")).status_code == 201
    assert _row(grid, TYPES, "t1")["type"] == known
    r = grid.put(f"{TYPES}/t1", json=_trafo(type="no such type"))
    assert r.status_code == 422 and _row(grid, TYPES, "t1")["type"] == known
    r = grid.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Transformer",
            "names": ["t1"],
            "updates": {"type": "no such type"},
        },
    )
    assert r.status_code == 422, r.text
    assert "no such type" in r.text and _row(grid, TYPES, "t1")["type"] == known


@pytest.mark.parametrize("label", ["110/20 kV", "Custom", "", "  "])
def test_a_presets_label_is_no_type_and_is_still_dropped(grid, label):
    assert grid.post(TYPES, json=_trafo(type=label)).status_code == 201
    assert _row(grid, TYPES, "t1")["type"] == ""


def test_an_imported_unknown_type_does_not_block_another_edit():
    n = pypsa.Network()
    given = {"type": "from a file", "s_nom": 50.0}
    assert _sanitise_transformer_type(n, given, ["from a file"]) == given


BATTERY = "/api/network/storage_units"


def test_a_cost_parts_lifetime_and_yearly_share_are_kept_before_the_price(grid):
    unit = {
        "name": "bess",
        "bus": "lv",
        "p_nom": 10.0,
        "max_hours": 2.0,
        "capital_cost": 123.0,
    }
    assert grid.post(BATTERY, json=unit).status_code == 201
    r = grid.put(
        f"{BATTERY}/bess",
        json={
            "name": "bess",
            "bus": "lv",
            "inv_power_lifetime": 15.0,
            "inv_power_fom_share": 0.02,
        },
    )
    assert r.status_code == 200, r.text
    row = _row(grid, BATTERY, "bess")
    assert row["inv_power_lifetime"] == 15.0 and row["inv_power_fom_share"] == 0.02
    assert row["capital_cost"] == 123.0
    r = grid.put(
        f"{BATTERY}/bess",
        json={"name": "bess", "bus": "lv", "inv_power_overnight": 100000.0},
    )
    assert r.status_code == 200, r.text
    row = _row(grid, BATTERY, "bess")
    assert row["fom_cost"] == pytest.approx(2000.0) and row["capital_cost"] > 6000.0
    # and cleared again: nothing is left of it
    r = grid.put(
        f"{BATTERY}/bess",
        json={
            "name": "bess",
            "bus": "lv",
            **dict.fromkeys(
                ("inv_power_overnight", "inv_power_lifetime", "inv_power_fom_share")
            ),
        },
    )
    assert r.status_code == 200, r.text
    row = _row(grid, BATTERY, "bess")
    assert row.get("inv_power_lifetime") is None
    assert row.get("inv_power_fom_share") is None
