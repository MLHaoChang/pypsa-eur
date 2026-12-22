# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A battery's stated automatic control (BATTERY-RELIEF-2) through the API, on a StorageUnit and on a Store."""

import math

import pypsa
import pytest

from models.process_unit import RELIEF_COLUMNS

CONTROL = {
    "relief_control": "automatic", "relief_protects": ["grid_import", "grid_import_2"], "relief_response_s": 2.0,
    "relief_failure_on_demand": 0.01, "relief_source": "site test",
}  # fmt: skip
KINDS = [("storage_units", "bess", {"p_nom": 10.0}), ("stores", "tank", {"e_nom": 40.0})]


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
    r = client.post(_url(kind), json={"name": name, "bus": "site", "carrier": "battery", **size, **CONTROL})
    assert r.status_code == 201, r.text
    frame = getattr(n, kind)
    assert frame.at[name, "relief_protects"] == "grid_import\ngrid_import_2"
    row = next(x for x in client.get(_url(kind)).json() if x["name"] == name)
    assert row["relief_failure_on_demand"] == 0.01 and row["relief_source"] == "site test"
    r = client.put(_url(kind, name), json={**row, "relief_failure_on_demand": None, "relief_protects": []})
    assert r.status_code == 200, r.text
    frame = getattr(n, kind)
    assert math.isnan(frame.at[name, "relief_failure_on_demand"]) and frame.at[name, "relief_protects"] == ""
    assert frame.at[name, "relief_control"] == "automatic"


@pytest.mark.parametrize("kind, name, size", KINDS)
def test_a_battery_that_states_nothing_gets_no_column(client, n, kind, name, size):
    r = client.post(_url(kind), json={"name": name, "bus": "site", "carrier": "battery", **size})
    assert r.status_code == 201, r.text
    assert not set(RELIEF_COLUMNS) & set(getattr(n, kind).columns)


@pytest.mark.parametrize("patch, words", [
    ({"relief_control": "yes"}, "Automatic overload control: “yes”"),
    ({"relief_response_s": 0}, "Starts within: enter more than 0 and at most 60 s."),
    ({"relief_response_s": 61}, "Starts within: enter more than 0 and at most 60 s."),
    ({"relief_failure_on_demand": 1.01}, "Fails to start: enter 0 to 100 % of its starts."),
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
    bess = {"name": "bess", "bus": "site", "carrier": "battery", "p_nom": 10.0, **CONTROL}
    for i, patch in enumerate(({"relief_response_s": 60}, {"relief_failure_on_demand": 0}, {"relief_failure_on_demand": 1})):
        r = client.post(_url("storage_units"), json={**bess, **patch, "name": f"bess{i}"})
        assert r.status_code == 201, r.text


def test_the_control_follows_a_renamed_connection(client, n):
    bess = {"name": "bess", "bus": "site", "carrier": "battery", "p_nom": 10.0, **CONTROL}
    assert client.post(_url("storage_units"), json=bess).status_code == 201
    link = next(x for x in client.get(_url("links")).json() if x["name"] == "grid_import_2")
    r = client.put(_url("links", "grid_import_2"), json={**link, "name": "cable north"})
    assert r.status_code == 200, r.text
    assert n.storage_units.at["bess", "relief_protects"] == "grid_import\ncable north"


def test_a_connection_that_has_gone_does_not_block_another_edit(client, n):
    bess = {"name": "bess", "bus": "site", "carrier": "battery", "p_nom": 10.0, **CONTROL}
    assert client.post(_url("storage_units"), json=bess).status_code == 201
    assert client.delete(_url("links", "grid_import_2")).status_code == 204
    row = next(x for x in client.get(_url("storage_units")).json() if x["name"] == "bess")
    r = client.put(_url("storage_units", "bess"), json={**row, "p_nom": 12.0})
    assert r.status_code == 200, r.text
