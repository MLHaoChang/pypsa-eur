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


def _bulk_type(client, name, *names):
    return client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Transformer",
            "names": list(names),
            "updates": {"type": name},
        },
    )


def _stored_types(session_ctx, client, **types):
    """Set types as an older file or an import leaves them: past the app's own check."""
    n = session_ctx(client).network
    for name, stored in types.items():
        n.transformers.loc[name, "type"] = stored
    return n.transformers["type"]


def test_a_bulk_edit_compares_each_transformer_with_its_own_type(grid, session_ctx):
    for name in ("t1", "t2"):
        assert grid.post(TYPES, json=_trafo(name)).status_code == 201
    types = _stored_types(session_ctx, grid, t1="from file")
    r = _bulk_type(grid, "from file", "t1", "t2")
    assert r.status_code == 422 and "“from file”" in r.text
    assert types.to_dict() == {"t1": "from file", "t2": ""}
    assert _bulk_type(grid, "from file", "t1").status_code == 200
    assert _row(grid, TYPES, "t1")["type"] == "from file"


@pytest.mark.parametrize(
    ("stored", "sent"), [(" pad ", " pad "), ("from file", " from file ")]
)
def test_an_old_type_comes_back_as_it_is_stored(grid, session_ctx, stored, sent):
    """Blanks around it are neither a change nor a reason to refuse it."""
    assert grid.post(TYPES, json=_trafo()).status_code == 201
    _stored_types(session_ctx, grid, t1=stored)
    for r in (
        grid.put(f"{TYPES}/t1", json=_trafo(type=sent)),
        _bulk_type(grid, sent, "t1"),
    ):
        assert r.status_code == 200, r.text
        assert _row(grid, TYPES, "t1")["type"] == stored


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
