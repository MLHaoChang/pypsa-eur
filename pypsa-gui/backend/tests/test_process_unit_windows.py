# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A planned stop may name a process unit (task 83, PR 1): it is saved, and the electricity views name it instead of
refusing it or counting it."""

# ruff: noqa: F811
from __future__ import annotations

import pytest

from services.adequacy import ram_inputs as R
from tests.test_adequacy_maintenance_store import (  # noqa: F401
    URL,
    _fleet,
    _install,
    _payload,
    _put,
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


def test_the_electricity_simulation_neither_samples_nor_counts_it(with_mill, tmp_path):
    from services.adequacy import mc_loop_runner as M

    R.save_windows(tmp_path, 0, [_w("mill", 0, 24)], lambda _w: None)
    fleet = _fleet(len(with_mill.snapshots))
    same, block, _basis = M._maintenance(with_mill, fleet, tmp_path, {})
    assert block["applied"] == [] and block["not_in_fleet"] == [] and block["summary"] == ""  # fmt: skip
    assert block["process_units"].startswith("1 planned stop of process units is not part")  # fmt: skip
    assert same.planned_out == fleet.planned_out
    assert M._ram_steps(with_mill, tmp_path)(fleet).planned_out == fleet.planned_out


def test_the_editor_plans_no_run_for_a_stop_of_a_process_unit(
    client, install_network, with_mill, ram_dir
):  # noqa: F811
    _install(client, install_network, with_mill)
    assert _put(client, [_w("mill", 100, 340)]).status_code == 200
    body = client.get(URL).json()
    assert "simulation_note" not in body and "simulation_refused" not in body


@pytest.mark.parametrize(
    "start, step, span, out",
    [
        ([100.0], [1.5], (101, 102), [True]),  # the second half hour of a step of 1.5 h
        ([100.0], [1.0], (101, 102), [False]),
        ([8759], [2.0], (0, 1), [True]),  # a step over the end of the year
        ([8759], [1.0], (0, 1), [False]),
    ],
)
def test_a_step_is_out_if_a_window_takes_any_hour_of_it(start, step, span, out):
    import numpy as np

    got = R.on_steps([span], np.array(start, dtype=int), np.array(step))
    assert got.tolist() == out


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
