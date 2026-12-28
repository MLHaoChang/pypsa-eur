# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A battery's stated automatic control (BATTERY-RELIEF-2) through the API, on a StorageUnit and on a Store."""

import json
import math

import pandas as pd
import pypsa
import pytest

from models.process_unit import RELIEF_COLUMNS

CONTROL = {
    "relief_control": "automatic", "relief_protects": ["grid_import", "grid_import_2"], "relief_response_s": 2.0,
    "relief_failure_on_demand": 0.01, "relief_source": "site test",
}  # fmt: skip
KINDS = [
    ("storage_units", "bess", {"p_nom": 10.0}),
    ("stores", "tank", {"e_nom": 40.0}),
]


@pytest.fixture
def n(install_network):
    n = pypsa.Network()
    n.add("Carrier", ["AC", "battery"])
    n.add("Bus", ["grid", "site"], carrier="AC")
    n.add("Link", ["grid_import", "grid_import_2"], bus0="grid", bus1="site", carrier="AC", p_nom=60.0,
          eh_role="grid_import")  # fmt: skip
    n.add("Link", "feeder", bus0="site", bus1="site", carrier="AC", p_nom=5.0)
    n.links.loc["feeder", "eh_role"] = ""
    install_network(n)
    return n


def _url(kind, name=None):
    return f"/api/network/{kind}" + (f"/{name}" if name else "")


@pytest.mark.parametrize("kind, name, size", KINDS)
def test_a_control_round_trips_and_can_be_emptied(client, n, kind, name, size):
    r = client.post(
        _url(kind),
        json={"name": name, "bus": "site", "carrier": "battery", **size, **CONTROL},
    )
    assert r.status_code == 201, r.text
    frame = getattr(n, kind)
    assert frame.at[name, "relief_protects"] == '["grid_import", "grid_import_2"]'
    row = next(x for x in client.get(_url(kind)).json() if x["name"] == name)
    assert (
        row["relief_failure_on_demand"] == 0.01 and row["relief_source"] == "site test"
    )
    r = client.put(
        _url(kind, name),
        json={**row, "relief_failure_on_demand": None, "relief_protects": []},
    )
    assert r.status_code == 200, r.text
    frame = getattr(n, kind)
    assert (
        math.isnan(frame.at[name, "relief_failure_on_demand"])
        and frame.at[name, "relief_protects"] == ""
    )
    assert frame.at[name, "relief_control"] == "automatic"


@pytest.mark.parametrize("kind, name, size", KINDS)
def test_a_battery_that_states_nothing_gets_no_column(client, n, kind, name, size):
    r = client.post(
        _url(kind), json={"name": name, "bus": "site", "carrier": "battery", **size}
    )
    assert r.status_code == 201, r.text
    assert not set(RELIEF_COLUMNS) & set(getattr(n, kind).columns)


@pytest.mark.parametrize("patch, words", [
    ({"relief_control": "yes"}, "Automatic overload control: “yes”"),
    ({"relief_response_s": 0}, "Starts within: enter more than 0 and at most 60 s."),
    ({"relief_response_s": 61}, "Starts within: enter more than 0 and at most 60 s."),
    ({"relief_failure_on_demand": 1.01}, "Fails to start: enter 0 to 100 % of its starts."),
    ({"relief_failure_on_demand": 5}, "Fails to start: enter 0 to 100 % of its starts."),
    ({"relief_protects": "grid_import"}, "Connections it watches: give a list of names."),
    ({"relief_source": "x" * 501}, "Source: it is 501 characters long; the most is 500."),
    ({"relief_protects": ["feeder"]}, "Connections it watches: “feeder” is no grid connection of this site."),
    ({"relief_protects": ["grid_import", "gone"]}, "“gone” is no grid connection"),
])  # fmt: skip
def test_a_wrong_entry_is_refused_by_its_label(client, n, patch, words):
    bess = {"name": "bess", "bus": "site", "carrier": "battery", "p_nom": 10.0}
    r = client.post(_url("storage_units"), json={**bess, **CONTROL, **patch})
    assert r.status_code == 422 and words in r.text
    assert "bess" not in n.storage_units.index
    assert client.post(_url("storage_units"), json=bess).status_code == 201
    r = client.put(_url("storage_units", "bess"), json={**bess, **patch})
    assert r.status_code == 422 and words in r.text


def test_the_limits_themselves_are_allowed(client, n):
    bess = {
        "name": "bess",
        "bus": "site",
        "carrier": "battery",
        "p_nom": 10.0,
        **CONTROL,
    }
    for i, patch in enumerate(
        (
            {"relief_response_s": 60},
            {"relief_failure_on_demand": 0},
            {"relief_failure_on_demand": 1},
        )
    ):
        r = client.post(
            _url("storage_units"), json={**bess, **patch, "name": f"bess{i}"}
        )
        assert r.status_code == 201, r.text


@pytest.mark.parametrize("kind, name, size", KINDS)
def test_the_control_follows_a_renamed_connection(client, n, kind, name, size):
    body = {"name": name, "bus": "site", "carrier": "battery", **size, **CONTROL}
    assert client.post(_url(kind), json=body).status_code == 201
    link = next(
        x for x in client.get(_url("links")).json() if x["name"] == "grid_import_2"
    )
    r = client.put(_url("links", "grid_import_2"), json={**link, "name": "cable north"})
    assert r.status_code == 200, r.text
    frame = getattr(n, kind)
    assert frame.at[name, "relief_protects"] == '["cable north", "grid_import"]'


def test_a_connection_that_has_gone_does_not_block_another_edit(client, n):
    bess = {
        "name": "bess",
        "bus": "site",
        "carrier": "battery",
        "p_nom": 10.0,
        **CONTROL,
    }
    assert client.post(_url("storage_units"), json=bess).status_code == 201
    assert client.delete(_url("links", "grid_import_2")).status_code == 204
    row = next(
        x for x in client.get(_url("storage_units")).json() if x["name"] == "bess"
    )
    r = client.put(_url("storage_units", "bess"), json={**row, "p_nom": 12.0})
    assert r.status_code == 200, r.text


BESS = {"name": "bess", "bus": "site", "carrier": "battery", "p_nom": 10.0}


def test_a_rename_leaves_no_battery_on_the_old_name_and_undo_takes_both_back(
    client, n, monkeypatch
):
    from services import undo_service

    # Edits less than half a second apart are one undo step; here each is its own.
    monkeypatch.setattr(undo_service, "claim_push_slot", lambda *a, **k: True)
    for i in (1, 2):
        assert (
            client.post(
                _url("storage_units"), json={**BESS, **CONTROL, "name": f"bess{i}"}
            ).status_code
            == 201
        )
    link = next(
        x for x in client.get(_url("links")).json() if x["name"] == "grid_import_2"
    )
    assert (
        client.put(
            _url("links", "grid_import_2"), json={**link, "name": "cable, north; 2"}
        ).status_code
        == 200
    )
    assert [json.loads(x) for x in n.storage_units.relief_protects] == [
        ["cable, north; 2", "grid_import"]
    ] * 2
    assert client.post("/api/network/undo").status_code == 200
    assert "grid_import_2" in {x["name"] for x in client.get(_url("links")).json()}
    assert [
        json.loads(x["relief_protects"])
        for x in client.get(_url("storage_units")).json()
    ] == [["grid_import", "grid_import_2"]] * 2


def test_a_refused_rename_changes_no_statement(client, n):
    assert (
        client.post(_url("storage_units"), json={**BESS, **CONTROL}).status_code == 201
    )
    link = next(
        x for x in client.get(_url("links")).json() if x["name"] == "grid_import_2"
    )
    assert client.put(
        _url("links", "grid_import_2"), json={**link, "name": "feeder"}
    ).status_code in (409, 422)
    assert json.loads(n.storage_units.at["bess", "relief_protects"]) == [
        "grid_import",
        "grid_import_2",
    ]


def test_the_bulk_edit_holds_the_same_bounds(client, n):
    for i in (1, 2):
        assert (
            client.post(
                _url("storage_units"), json={**BESS, "name": f"bess{i}"}
            ).status_code
            == 201
        )
    names = ["bess1", "bess2"]

    def bulk(**updates):
        return client.patch(
            "/api/network/_bulk",
            json={"component_class": "StorageUnit", "names": names, "updates": updates},
        )

    assert bulk(**CONTROL).status_code == 200, bulk(**CONTROL).text
    assert set(n.storage_units.relief_protects) == {'["grid_import", "grid_import_2"]'}
    for bad in (
        {"relief_response_s": 61},
        {"relief_failure_on_demand": 5},
        {"relief_protects": ["feeder"]},
        {"relief_control": "x"},
    ):
        assert bulk(**bad).status_code == 422, bad
    assert set(n.storage_units.relief_response_s) == {2.0}


@pytest.mark.parametrize("suffix", ["nc", "xlsx"])
def test_the_statement_survives_a_file_and_a_bad_value_still_opens(
    client, n, tmp_path, suffix
):
    from services.adequacy.eh_columns import normalise_eh_columns
    from services.adequacy.grid_connection import protected_names

    for i in (1, 2):
        assert (
            client.post(
                _url("storage_units"), json={**BESS, **CONTROL, "name": f"bess{i}"}
            ).status_code
            == 201
        )
    n.storage_units.loc[
        "bess2", ["relief_protects", "relief_failure_on_demand", "relief_response_s"]
    ] = ["a, b", 5.0, -1.0]
    if suffix == "nc":
        n.export_to_netcdf(str(tmp_path / "x.nc"))
        back = pypsa.Network(str(tmp_path / "x.nc"))
        normalise_eh_columns(back)
    else:
        from services.excel_workbook import _write, prepare

        back = prepare(
            _write(n, None, template=False), "x.xlsx", new_project=True
        ).network
    row = back.storage_units.loc["bess1"]
    assert protected_names(row.relief_protects) == ("grid_import", "grid_import_2")
    assert (
        row.relief_control,
        row.relief_response_s,
        row.relief_failure_on_demand,
    ) == ("automatic", 2.0, 0.01)
    assert protected_names(back.storage_units.at["bess2", "relief_protects"]) == ()


def test_the_move_to_a_split_storage_keeps_the_statement(client, n):
    from services.solver.split_storage import migrate_storage_unit

    n.add(
        "StorageUnit",
        ["bess", "plain"],
        bus="site",
        carrier="battery",
        p_nom=10.0,
        max_hours=4.0,
    )
    assert (
        client.put(_url("storage_units", "bess"), json={**BESS, **CONTROL}).status_code
        == 200
    )
    migrate_storage_unit(n, "plain")
    assert not set(RELIEF_COLUMNS) & set(n.stores.columns)
    before = n.storage_units.loc["bess", list(RELIEF_COLUMNS)].to_dict()
    migrate_storage_unit(n, "bess")
    assert n.stores.loc["bess", list(RELIEF_COLUMNS)].to_dict() == before
    assert n.stores.at["plain", "relief_control"] in ("", None) or pd.isna(
        n.stores.at["plain", "relief_control"]
    )


def test_the_fingerprints_move_only_with_an_entered_value(client, n, session_ctx):
    from services.adequacy.portfolio import network_fingerprint
    from services.workflow_tools import _network_input_fingerprint

    n.add(
        "StorageUnit", "bess", bus="site", carrier="battery", p_nom=10.0, max_hours=4.0
    )
    ctx = session_ctx(client)

    def prints():
        return (
            _network_input_fingerprint(ctx),
            _network_input_fingerprint(ctx, exact=True),
            network_fingerprint(n),
        )

    plain = prints()
    n.storage_units["relief_control"], n.storage_units["relief_response_s"] = (
        "",
        float("nan"),
    )
    assert prints() == plain
    seen = [plain]
    for column, value in {**CONTROL, "relief_protects": '["grid_import"]'}.items():
        if column not in n.storage_units.columns:
            n.storage_units[column] = pd.Series(
                "" if isinstance(value, str) else float("nan"),
                index=n.storage_units.index,
            )
        n.storage_units.at["bess", column] = value
        now = prints()
        assert all(a != b for a, b in zip(now, seen[-1], strict=True)), column
        seen.append(now)


def test_the_assistants_edit_card_shows_every_value(client, n, session_ctx):
    from harness import edit_card
    from services.pypsa_service import PyPSAService

    assert client.post(_url("storage_units"), json=BESS).status_code == 201
    args = {"component_class": "StorageUnit", "name": "bess", "attrs": CONTROL}
    bound = PyPSAService.bind_request_context(session_ctx(client))
    try:
        card = edit_card.preview("update_component", args)
    finally:
        PyPSAService.reset_request_context(bound)
    rows = {r["field"]: r for r in card["rows"] if r["role"] == "typed"}
    assert set(rows) == set(RELIEF_COLUMNS)
    assert json.loads(rows["relief_protects"]["new"]) == CONTROL["relief_protects"]
    assert (
        rows["relief_failure_on_demand"]["new"] == 0.01
        and rows["relief_source"]["new"] == "site test"
    )
    assert "relief_control" not in n.storage_units.columns


def test_a_scenario_carries_the_statement(client, n):
    assert (
        client.post(_url("storage_units"), json={**BESS, **CONTROL}).status_code == 201
    )
    assert client.post("/api/projects/relief base").status_code == 200
    r = client.post("/api/projects/relief base/scenarios", json={"name": "relief copy"})
    assert r.status_code == 201, r.text
    n.storage_units["relief_control"] = ""
    r = client.get("/api/projects/relief copy")
    assert r.status_code == 200, r.text
    row = next(
        x for x in client.get(_url("storage_units")).json() if x["name"] == BESS["name"]
    )
    assert {k: row[k] for k in ("relief_control", "relief_response_s", "relief_failure_on_demand", "relief_source")} == {
        k: v for k, v in CONTROL.items() if k != "relief_protects"}  # fmt: skip
    assert json.loads(row["relief_protects"]) == CONTROL["relief_protects"]


def test_a_network_without_a_statement_keeps_masters_fingerprints(
    client, install_network, session_ctx
):
    """The values were read on master, before the fields existed."""
    from services.adequacy.portfolio import network_fingerprint
    from services.workflow_tools import _network_input_fingerprint

    n = pypsa.Network()
    n.add("Bus", ["grid", "site"])
    n.add("Link", "grid_import", bus0="grid", bus1="site", p_nom=60.0)
    n.add(
        "StorageUnit", "bess", bus="site", carrier="battery", p_nom=10.0, max_hours=4.0
    )
    install_network(n)
    ctx = session_ctx(client)
    assert (
        _network_input_fingerprint(ctx)
        == "2396de0429a2017b304fb3eead55f50616d179f14cafbeec44c4a1bee25ec6be"
    )
    assert (
        _network_input_fingerprint(ctx, exact=True)
        == "93c0eb24a5feb39672909f571db3585f40bc98c63b07d6b34faffd033c7fdb15"
    )
    assert (
        network_fingerprint(n)
        == "v2:d3f993093d720e3f3f7d6b1734a40076caafd196f74b397e79b97e033cd483d3"
    )


def test_the_stored_columns_take_an_empty_and_a_full_length_entry():
    """The bulk edit and the workbook check the values by themselves, without the form's model."""
    from services.adequacy.eh_columns import coerce_eh_value

    assert coerce_eh_value("StorageUnit", "relief_source", "x" * 500) == "x" * 500
    for empty in (None, ""):
        assert coerce_eh_value("StorageUnit", "relief_control", empty) == ""
        assert coerce_eh_value("StorageUnit", "relief_protects", empty) == ""
        assert math.isnan(coerce_eh_value("StorageUnit", "relief_response_s", empty))


def test_the_form_offers_the_statement_and_only_the_connections_that_can_be_saved(n):
    from services.adequacy.grid_connection import check_protected
    from services.flow_service import import_capacity
    from services.asset_schema import fields as F

    for component in ("StorageUnit", "Store"):
        specs = {
            f.key: f for f in F.fields_for(component) if f.key.startswith("relief_")
        }
        assert set(specs) == set(RELIEF_COLUMNS)
        assert specs["relief_control"].reveal_when is None
        assert all(
            f.reveal_when == {"relief_control": "automatic"}
            for k, f in specs.items()
            if k != "relief_control"
        )
        assert not any(f.required for f in specs.values())
    # The form's list is the flow's connection row.
    names = list(import_capacity(n, {"archetype": "strong_grid"}).links)
    assert names == ["grid_import", "grid_import_2"]
    check_protected(n, names)
    with pytest.raises(ValueError, match="is no grid connection"):
        check_protected(n, ["feeder"])
