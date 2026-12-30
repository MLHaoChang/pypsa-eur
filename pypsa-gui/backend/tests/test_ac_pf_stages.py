# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The AC power flow of a project built in stages (issue 43, STAGED-AC-1): one flow per investment period, with
only the assets that stand in it. Each period is checked against hand figures or against a one-period project
that holds only its assets."""

from __future__ import annotations

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver_service import SolverConfig, run_simulation

PERIODS = [2030, 2040]


def _staged(periods=PERIODS, hours=1) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.set_investment_periods(periods)
    n.add("Carrier", "AC")
    return n


def two_lines(old_lifetime=40.0) -> pypsa.Network:
    """33 kV, a 40 MW load over one line, a second one built in 2040; each r 0.1 and x 1.0 ohm."""
    n = _staged()
    n.add("Bus", ["a", "b"], v_nom=33.0, carrier="AC")
    n.add("Generator", "g", bus="a", p_nom=100.0, control="Slack", build_year=2025, lifetime=40)
    n.add("Load", "l", bus="b", p_set=40.0, q_set=0.0)
    for name, year, life in (("old", 2030, old_lifetime), ("new", 2040, 40.0)):
        n.add("Line", name, bus0="a", bus1="b", r=0.1, x=1.0, s_nom=60.0, build_year=year, lifetime=life)
    return n


def run(n, **config):
    """A run of the power flow alone, and its log."""
    log = queue.SimpleQueue()
    config = {"mode": "pf", "multi_investment_periods": True} | config
    status = run_simulation(
        SolverConfig(**config), n, threading.Lock(), threading.Event(), log, state_update=lambda **_: None
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return tuple(status), "\n".join(lines)


def at(table: pd.DataFrame, period: int) -> pd.Series:
    return table.loc[period].iloc[0]


def test_each_period_has_only_the_lines_that_stand():
    n = two_lines()
    status, _ = run(n)
    assert status == ("ok", "ok")
    p0, volts = n.lines_t.p0, n.buses_t.v_mag_pu
    # One line: losses r P² / V² = 0.1 x 40² / 33² = 0.147 MW, the rest is the voltage drop.
    assert at(p0, 2030)["old"] == pytest.approx(40.148, abs=1e-3)
    assert at(p0, 2030)["new"] == 0.0
    assert at(volts, 2030)["b"] == pytest.approx(0.9956, abs=5e-5)
    assert at(p0, 2040).tolist() == pytest.approx([20.037, 20.037], abs=1e-3)
    assert at(volts, 2040)["b"] == pytest.approx(0.9980, abs=5e-5)


def test_a_line_whose_life_ends_is_out_of_the_later_period():
    n = two_lines(old_lifetime=10.0)
    assert run(n)[0] == ("ok", "ok")
    p0 = n.lines_t.p0
    assert at(p0, 2030).tolist() == pytest.approx([40.148, 0.0], abs=1e-3)
    assert at(p0, 2040).tolist() == pytest.approx([0.0, 40.148], abs=1e-3)


def inputs(n) -> dict:
    """Every input of ``n``, static and by snapshot."""
    out = {}
    for c in n.components:
        d = c.defaults
        given = d.index[d["status"].astype(str).str.startswith("Input")]
        out[c.name, "static"] = c.static.reindex(columns=c.static.columns.intersection(given)).copy()
        for attr, table in c.dynamic.items():
            if attr in given and not table.empty:
                out[c.name, attr] = table.copy()
    return out


def assert_same_inputs(before: dict, after: dict) -> None:
    assert before.keys() == after.keys()
    for key, table in before.items():
        pd.testing.assert_frame_equal(table, after[key], obj=str(key))


def test_a_flow_leaves_the_inputs_as_they_were():
    n = two_lines()
    before = inputs(n)
    run(n)
    assert_same_inputs(before, inputs(n))


def test_a_flow_that_raises_leaves_the_inputs_as_they_were(monkeypatch):
    n = two_lines()
    before = inputs(n)
    calls = []
    real = pypsa.Network.pf

    def second_one_raises(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("stop in the second period")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pypsa.Network, "pf", second_one_raises)
    status, log = run(n)
    assert status[0] == "error"
    assert "stop in the second period" in log
    assert_same_inputs(before, inputs(n))
    assert n.lines_t.p0.empty or not np.any(n.lines_t.p0.to_numpy())
