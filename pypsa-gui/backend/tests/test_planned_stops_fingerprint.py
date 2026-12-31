# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A planned stop of a process unit is an input of the plan (task 83, PR 1b; GK A2 (14) point 4)."""

from __future__ import annotations

import json

import pytest

from services.adequacy import planned_stops as S
from services.adequacy import ram_inputs as R
from services.pypsa_service import PyPSAService
from services.workflow_tools import _network_input_fingerprint
from tests.test_planned_stops_in_plan import _site


def _save(folder, *windows) -> None:
    version = R.load_windows(folder).version
    rows = [{"component": c, "start_h": a, "end_h": z} for c, a, z in windows]
    R.save_windows(folder, version, rows, lambda _w: None)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    n = _site()
    n.add("Generator", "genset", bus="site", p_nom=5.0)
    PyPSAService.set_network(n)
    ctx = PyPSAService.get_active_context()
    monkeypatch.setattr(ctx, "storage_dir", tmp_path, raising=False)
    return ctx


def test_the_part_holds_the_windows_of_process_units_alone(tmp_path):
    n = _site()
    assert (
        S.fingerprint_part(n, tmp_path) is None and S.fingerprint_part(n, None) is None
    )
    _save(tmp_path, ("conveyor", 0, 24))
    assert S.fingerprint_part(n, tmp_path) is None
    _save(tmp_path, ("conveyor", 0, 24), ("mill", 100, 340), ("mill", 10, 20))
    assert json.loads(S.fingerprint_part(n, tmp_path)) == [
        ["mill", 10, 20],
        ["mill", 100, 340],
    ]
    n.links.loc["mill", "eh_process"] = False
    assert S.fingerprint_part(n, tmp_path) is None
    n.links.loc["conveyor", "eh_process"] = True
    assert json.loads(S.fingerprint_part(n, tmp_path)) == [["conveyor", 0, 24]]


def test_a_file_that_cannot_be_read_is_its_own_input(tmp_path):
    (tmp_path / R.MW_FILE).write_text("{not json")
    assert "invalid" in json.loads(S.fingerprint_part(_site(), tmp_path))


def test_a_stop_of_a_process_unit_changes_the_plans_fingerprint_and_no_other_window_does(
    ctx, tmp_path
):
    none = _network_input_fingerprint(ctx)
    _save(tmp_path, ("genset", 0, 24))
    assert _network_input_fingerprint(ctx) == none  # the plan does not read it
    _save(tmp_path, ("genset", 0, 24), ("mill", 100, 340))
    one = _network_input_fingerprint(ctx)
    assert one != none  # a plan from before reads out of date
    _save(tmp_path, ("genset", 0, 24), ("mill", 100, 341))
    moved = _network_input_fingerprint(ctx)
    assert moved not in (none, one)
    _save(tmp_path, ("genset", 0, 24))
    assert _network_input_fingerprint(ctx) == none
    assert _network_input_fingerprint(ctx, exact=True) != _network_input_fingerprint(
        ctx
    )
