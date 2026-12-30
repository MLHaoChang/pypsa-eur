# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
FIXED-RESERVES-1 on the data centre: a design taken into the project, so with every size fixed, gets from the project's
own solve the same answer as from the integrated design.
"""

from __future__ import annotations

import json
import threading

import pytest
from tests.test_integrated_design_grid_checks import FOUR, built, project  # noqa: F401

from services.adequacy.island_config import load_island_config
from services.integrated_design import contracts as C
from services.integrated_design import grid_checks as G
from services.integrated_design import normal_operation
from services.solver import held_reserves as H


def of(project, units):  # noqa: F811
    """The design's network, the settings, and the folder of a project that has it, with its own settings for the island."""
    offered, cfg, island, folder = project
    own = normal_operation.island_of(island, offered.members, units)
    n = built(offered, units)
    path = folder / "island_config.json"
    path.write_text(json.dumps(G._of_units(n, own)), encoding="utf-8")
    return n, cfg, own, folder


def by_the_project(n, cfg, folder, *, island=None, stop=None):
    """The project's own solve: nobody holds the reserves for it."""
    return normal_operation._dispatch(n, cfg, folder, True, stop)


def test_both_ways_to_solve_one_design_give_one_answer(project, monkeypatch):  # noqa: F811
    """That the integrated design's passes the check, ``test_four_generators_run_the_data_centre_without_the_grid`` says."""
    n, cfg, own, folder = of(project, FOUR)
    rules = load_island_config(folder / "island_config.json")
    without = normal_operation._dispatch(n.copy(), cfg, folder, False, None)
    integrated = normal_operation.dispatch(n.copy(), cfg, folder, island=rules)
    found = []
    monkeypatch.setattr(
        normal_operation,
        "dispatch",
        lambda *a, **kw: found.append(by_the_project(*a, **kw)) or found[0],
    )
    got, _ = G.run(n, cfg, own, folder, None, "pin", "d", stop=threading.Event())
    (alone,) = [x for x in got.checks if x.id == G.ISLAND]
    assert alone.status == C.PASS, alone.detail
    assert "reserves" not in alone.detail
    for x in (integrated, *found):
        assert x.solved.meta[H.META_KEY]["state"] == H.HELD
        stored = x.solved.storage_units_t.state_of_charge["ups_battery"]
        assert stored.min() == pytest.approx(6.59, abs=0.01)
        # The reserves cost this site nothing.
        assert x.running_eur == pytest.approx(without.running_eur, rel=1e-6)
    empty = without.solved.storage_units_t.state_of_charge["ups_battery"]
    assert empty.min() < 1.0
    assert found[0].running_eur == pytest.approx(integrated.running_eur, rel=1e-6)


def test_the_site_as_it_is_solves_as_before_and_says_so(project):  # noqa: F811
    n, cfg, _, folder = of(project, C.UnitSet())
    before = normal_operation._dispatch(n.copy(), cfg, folder, False, None)
    found = by_the_project(n, cfg, folder)
    assert found.state == C.SERVED, found.reason
    assert found.solved.meta[H.META_KEY]["state"] == H.NOT_HELD
    assert H.said(found.solved.meta).startswith(H.NOT_HELD_TEXT)
    assert found.running_eur == pytest.approx(before.running_eur, rel=1e-9)
