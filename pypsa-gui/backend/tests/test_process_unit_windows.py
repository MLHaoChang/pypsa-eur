# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A planned stop may name a process unit (task 83, PR 1): it is saved, and the electricity views name it instead of
refusing it or counting it."""

from __future__ import annotations

import pytest

from services.adequacy import ram_inputs as R
from tests.test_adequacy_maintenance_store import (  # noqa: F401
    URL,
    _fleet,
    _install,
    _payload,
    _put,
    _snaps,
    _w,
    dc_network,
    ram_dir,
)


@pytest.fixture
def with_mill(dc_network):  # noqa: F811
    n = dc_network.copy()
    n.add("Bus", ["mill_site", "concentrate"])
    n.add("Link", "mill", bus0="mill_site", bus1="concentrate", p_nom=10.0, eh_process=True)  # fmt: skip
    n.add("Link", "conveyor", bus0="mill_site", bus1="concentrate", p_nom=10.0)
    return n


def test_the_process_units_are_the_marked_links_outside_the_diagram(
    with_mill, dc_network
):  # noqa: F811
    assert R.process_units(with_mill) == {"mill"}
    assert R.process_units(dc_network) == frozenset()


def test_windows_are_told_apart_by_the_unit_they_name():
    windows = [R.Window("mill", 0, 24), R.Window("genset_1", 0, 24), R.Window("mill", 48, 72)]  # fmt: skip
    assert R.without_process_units(windows, {"mill"}) == (windows[1],)
    assert R.without_process_units(windows, frozenset()) == tuple(windows)
    assert R.process_windows_note(windows, frozenset()) is None
    assert R.process_windows_note(windows, {"mill"}).startswith("2 planned stops of process units are not part")  # fmt: skip
    assert R.process_windows_note(windows[:1], {"mill"}).startswith("1 planned stop of process units is not part")  # fmt: skip


def test_the_fmeca_names_the_stop_of_a_process_unit_and_counts_none(with_mill):
    alone = _payload(with_mill, windows=[R.Window("mill", 100, 340)])
    assert "maintenance" not in alone
    assert alone["process_unit_windows"].startswith("1 planned stop of process units is not part")  # fmt: skip
    both = _payload(with_mill, windows=[R.Window("mill", 100, 340), R.Window("genset_1", 100, 148)])  # fmt: skip
    assert (both["maintenance"]["windows"], both["maintenance"]["maintenance_h"]) == (1, 48)  # fmt: skip
    assert "process_unit_windows" not in _payload(with_mill, windows=[R.Window("genset_1", 100, 148)])  # fmt: skip


def test_the_electricity_simulation_lists_it_as_not_sampled():
    fleet, snaps = _fleet(), _snaps()
    same, block = R.apply_windows_to_fleet(fleet, [R.Window("mill", 0, 24)], snaps, {"mill"})  # fmt: skip
    assert block["not_in_fleet"] == ["mill"] and block["applied"] == []
    assert same.planned_out == fleet.planned_out


def test_a_stop_of_a_mill_can_be_saved_and_read(
    client, install_network, with_mill, ram_dir
):  # noqa: F811
    _install(client, install_network, with_mill)
    names = [c["name"] for c in client.get(URL).json()["candidates"]]
    assert "mill" in names and "conveyor" not in names
    assert {"name": "mill", "why": None} in client.get(URL).json()["candidates"]
    r = _put(client, [_w("mill", 100, 340), _w()])
    assert r.status_code == 200, r.text
    body = client.get(URL).json()
    assert body["unknown_components"] == []
    assert _w("mill", 100, 340) in body["windows"]
    f = client.get("/api/results/fmeca")
    assert f.status_code == 200, f.text
    assert "process_unit_windows" in f.json() and f.json()["maintenance"]["windows"] == 1  # fmt: skip


def test_a_name_that_is_no_unit_is_still_refused(
    client, install_network, with_mill, ram_dir
):  # noqa: F811
    _install(client, install_network, with_mill)
    r = _put(client, [_w("conveyor", 100, 340)])
    assert r.status_code in (409, 422), r.text
    assert "mw_component" in r.text
