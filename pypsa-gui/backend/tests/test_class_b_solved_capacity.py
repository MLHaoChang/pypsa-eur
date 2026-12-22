# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Coherence issue 15: the class-B link sweep reads the solved size.

``class_b_scan`` read ``p_nom``, so a link the solver sized from 0 dropped out
of the sweep and out of every list. It now reads ``copt.solved_capacity`` under
the activity mask, and names each link with outage data that it leaves out.
"""

from __future__ import annotations

import queue

import pandas as pd
import pypsa
import pytest

from services.adequacy import sweep as S
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig

LOAD_MW = 50.0
OUTAGE = {"outage_rate_value": 0.02, "outage_rate_basis": "FOR", "mttr_hours": 24.0}


def _net(periods=None) -> pypsa.Network:
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    if periods:
        n.set_snapshots(pd.MultiIndex.from_product([periods, hours]))
        n.investment_periods = periods
    else:
        n.set_snapshots(hours)
    n.add("Carrier", "gas")
    for b in ("bus_gen", "bus_load"):
        n.add("Bus", b, carrier="AC")
    n.add("Load", "l", bus="bus_load", p_set=LOAD_MW)
    n.add("Generator", "g", bus="bus_gen", carrier="gas", p_nom=200.0, marginal_cost=10.0)
    return n


def _link(n, name, **kw):
    n.add("Link", name, bus0="bus_gen", bus1="bus_load", **{"p_nom": 100.0, **OUTAGE, **kw})


def _sized(n, name, p_nom_opt, **kw):
    """An extendable link as a solve leaves it: ``p_nom`` 0, ``p_nom_opt`` set."""
    _link(n, name, p_nom=0.0, p_nom_extendable=True, p_nom_max=200.0, capital_cost=1.0, **kw)
    n.links.at[name, "p_nom_opt"] = p_nom_opt


def _swept(n):
    return [c["meta"]["name"] for c in S.class_b_contingencies(n)]


def _left_out(n):
    return {e["name"]: e["reason"] for e in S.class_b_left_out(n)}


def test_a_link_the_solver_sized_is_swept_and_its_outage_priced():
    n = _net()
    _link(n, "tie", p_nom=0.0, p_nom_extendable=True, p_nom_max=200.0, capital_cost=1.0)
    status = n.optimize(solver_name="highs", include_objective_constant=False)
    assert status == ("ok", "optimal")
    assert n.links.at["tie", "p_nom"] == 0.0
    assert n.links.at["tie", "p_nom_opt"] == pytest.approx(LOAD_MW)

    assert _swept(n) == ["tie"]
    PyPSAService.set_network(n)
    rows, restore = S.run_class_b_sweep(
        n, PyPSAService.get_lock(), SolverConfig(voll=3000.0), log_queue=queue.SimpleQueue()
    )
    assert [r["meta"]["name"] for r in rows] == ["tie"]
    # The whole load strands for the whole year.
    assert rows[0]["full_outage_eue_mwh"] == pytest.approx(LOAD_MW * 8760.0, rel=1e-3)
    assert "left_out" not in restore


def test_a_declined_link_is_not_swept_and_is_named():
    n = _net()
    _link(n, "tie")
    _sized(n, "declined", 0.0)
    assert _swept(n) == ["tie"]
    assert _left_out(n) == {"declined": S.LEFT_OUT_NOT_BUILT}


def test_an_inactive_link_is_not_swept_and_is_named():
    n = _net()
    _link(n, "tie")
    _link(n, "off", active=False)
    assert _swept(n) == ["tie"]
    assert _left_out(n) == {"off": "not active in any period"}


def test_a_link_is_swept_when_any_period_has_it():
    n = _net(periods=[2030, 2040])
    _link(n, "late", build_year=2040, lifetime=30.0)
    _link(n, "gone", build_year=2000, lifetime=20.0)
    assert _swept(n) == ["late"]
    assert _left_out(n) == {"gone": "not active in any period"}


def test_a_link_without_outage_data_is_not_listed():
    n = _net()
    n.add("Link", "silent", bus0="bus_gen", bus1="bus_load", p_nom=0.0)
    assert _swept(n) == [] and _left_out(n) == {}


def test_the_sweep_names_the_left_out_link_when_nothing_is_swept():
    n = _net()
    _link(n, "off", active=False)
    rows, restore = S.run_class_b_sweep(n, None, SolverConfig(voll=3000.0))
    assert rows == []
    assert restore["left_out"] == [{"name": "off", "reason": "not active in any period"}]
