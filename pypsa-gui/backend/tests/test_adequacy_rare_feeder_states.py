# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Outages the runs hardly hold, per combination of feeders out (E4-06 with
``rare_outages``): two feeders of which neither alone carries the load."""

from __future__ import annotations

import itertools

import numpy as np
import pypsa
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy import mc
from services.adequacy.rare_outages import (
    joint_chance,
    _state_chances,
    expected_state_outages,
    left_out,
)

H = 6
FEEDERS = (("a", 0.2, 3.0), ("b", 0.05, 2.0))
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)


def _brute(out, load):
    """Every sequence of up and down of both feeders, one after the other."""
    total = 0.0
    chains = {x: mc.transition_probs(q, m, name=x) for x, q, m in FEEDERS}
    for seq in itertools.product(
        itertools.product((0, 1), repeat=len(FEEDERS)), repeat=H
    ):
        p = 1.0
        for i, (x, q, _m) in enumerate(FEEDERS):
            t = chains[x]
            p *= q if seq[0][i] else 1.0 - q
            for h in range(1, H):
                was, now = seq[h - 1][i], seq[h][i]
                go = t.p_repair if was else t.p_fail
                p *= go if was != now else 1.0 - go
        want = tuple(int(x in out) for x, _q, _m in FEEDERS)
        if any(seq[h] == want and load[h] > 0 for h in range(H)):
            total += p
    return total


@pytest.mark.parametrize("out", [("a",), ("b",), ("a", "b")])
def test_the_chance_of_a_combination_equals_every_sequence_counted(out):
    load = [1.0, 0.0, 1.0, 1.0, 0.0, 1.0]
    short = np.array([load]) > 0
    [got] = _state_chances(FEEDERS, short, [out])
    assert got == pytest.approx(_brute(out, load), rel=1e-12)


def test_all_out_equals_the_joint_chance_with_steps_of_unequal_length():
    load, steps = (
        np.array([0.0, 1.0, 1.0, 0.0, 1.0, 1.0]),
        [1.0, 3.0, 3.0, 1.0, 2.0, 2.0],
    )
    three = (*FEEDERS, ("c", 0.3, 5.0))
    outs = [("a",), ("a", "b", "c"), ("c", "b")]
    got = _state_chances(three, np.tile(load > 0, (3, 1)), outs, steps)
    assert got[1] == pytest.approx(joint_chance(three, load, steps), rel=1e-12)


def test_with_many_feeders_the_chance_is_never_too_high():
    many = tuple((f"f{i}", 0.1, 4.0) for i in range(9))
    out = ("f0", "f1")
    [got] = _state_chances(many, np.ones((1, H), dtype=bool), [out])
    assert got == pytest.approx(0.1**2 * 0.9**7)
    [none] = _state_chances(many, np.zeros((1, H), dtype=bool), [out])
    assert none == 0.0


def _hub(feeders, mw, load=10.0):
    pocket = mc.PocketSpec(
        name="crit",
        load=np.full(H, load),
        feeders=feeders,
        feeder_mw=tuple(np.full(H, x) for x in mw),
    )
    return mc.MCInputs(
        units=(),
        residual=np.full(H, load),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        pockets=(pocket,),
    )


def test_draws_are_expected_per_combination():
    hub = _hub(FEEDERS, (6.0, 6.0))
    states = {"crit": [{"out": ["a"], "cells": 5}, {"out": ["b"], "cells": 5}]}
    got = expected_state_outages(hub, states, 100)["crit"]
    assert got[("a",)] == pytest.approx(100 * _brute(("a",), np.ones(H)))
    assert got[("b",)] == pytest.approx(100 * _brute(("b",), np.ones(H)))


def test_an_hour_the_other_feeder_carries_is_no_outage():
    hub = _hub(FEEDERS, (6.0, 12.0))
    got = expected_state_outages(hub, {"crit": [{"out": ["a"], "cells": 0}]}, 100)
    assert got["crit"][("a",)] == 0.0


def test_the_front_hears_of_a_rare_combination_behind_a_common_one():
    # Out together about once in a million hours, "a" alone all the time.
    rare = (("a", 0.2, 3.0), ("b", 1e-5, 2.0))
    hub = _hub(rare, (6.0, 12.0))
    seen = {"crit": [{"out": ["b"], "cells": 1}]}
    assert left_out(hub, 1000, states=seen)
    often = {"crit": [{"out": ["b"], "cells": 9}]}
    assert not left_out(_hub(FEEDERS, (12.0, 6.0)), 100000, states=often)


def test_a_point_of_the_front_goes_by_the_combinations_it_drew(monkeypatch):
    import types

    # ``mc_zonal`` takes ``mc_adequacy`` when it is first loaded: not the stand-in.
    from services.adequacy import eh_stages, front, mc_zonal  # noqa: F401
    from tests.test_adequacy_front import _cfg, _mc_result

    # 5,000 draws hold "b" out alone some 15 times, both out some 4 times.
    hub = _hub((("a", 0.2, 3.0), ("b", 1e-3, 2.0)), (6.0, 12.0))
    frozen = types.SimpleNamespace(mc_inputs=hub, zonal_inputs=None, mc_error=None)
    monkeypatch.setattr(eh_stages, "freeze_fixed_plan", lambda *a, **k: frozen)
    marks = []
    for outs in ([["b"]], [["b"], ["a", "b"]]):
        states = [{"out": out, "cells": 9} for out in outs]
        res = {
            **_mc_result(0.5),
            "n_samples": 5000,
            "pocket_states_drawn": {"crit": states},
        }
        monkeypatch.setattr(mc, "mc_adequacy", lambda *a, res=res, **k: res)
        rec, err = front._mc_point(pypsa.Network(), _cfg(), None, None, 7, 3)
        assert err is None
        marks.append(rec.get("rare_outages_left_out", False))
    assert marks == [False, True]


def _pocket():
    w = np.ones(8760)
    return cf.Pocket(
        buses=["crit"],
        feeders=["a", "b"],
        u=1e-6,
        q={"a": 0.01, "b": 1e-4},
        load=10.0 * w,
        feeder_mw={"a": 6.0 * w, "b": 6.0 * w},
        sampled=True,
    )


def test_a_combination_drawn_rarely_is_carried_and_said():
    p = _pocket()
    name = cf.mc_pocket_name(p)
    rows = [
        {"name": x, "buses": ["crit"], "model": cf.SAMPLED, "critical": True}
        for x in p.feeders
    ]
    cells = {("a",): 900, ("b",): 2, ("a", "b"): 0}
    res = {
        "lole_hours": 88.0,
        "lole_ci": [80.0, 96.0],
        "eue_mwh": 1.0,
        "eue_ci": [0.5, 1.5],
        "pocket_cut_cells_drawn": {name: 902},
        "pocket_states_drawn": {
            name: [{"out": list(k), "cells": v} for k, v in cells.items()]
        },
    }
    draws = {name: {("a",): 400.0, ("b",): 1.0, ("a", "b"): 0.01}}
    out = cf.bound_undrawn(
        res,
        [p],
        rows,
        weights=np.ones(8760),
        periods=(),
        years=1.0,
        expected={name: 0.01},
        expected_states=draws,
    )
    # "b" alone and both: 8,760 h x 1e-4. "a" alone is in the draws.
    assert out["lole_ci"][1] == pytest.approx(96.0 + 0.876)
    assert rows[0]["method"] == cf.RARELY_DRAWN_METHOD
    note = cf.certification_note(rows)
    assert "came up rarely or not at all in the simulation" in note


@pytest.mark.parametrize("most", [500, 256_000])
def test_a_rare_outage_of_a_feeder_counts_for_the_hub_that_lives_on_the_bus(
    monkeypatch, most
):
    monkeypatch.setattr("services.adequacy.enough_draws.MAX_LOOP_DRAWS", most)
    # A plant at the must-stay-on bus sends the hub the 5 MW it lacks 8 h a
    # night; the feeder is out 1e-3, for 500 h at a time: 2.92 h/yr. The bus's
    # own load runs 2 h a day, so its closed form has 0.73 h of them.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-3)
    n.links.at["crit_feeder", "mttr_hours"] = 500.0
    n.links.at["crit_feeder", "p_min_pu"] = -1.0
    hour = np.arange(168) % 24
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [40.0, 1.0]
    n.generators.loc[["gen_a", "gen_b"], "outage_rate_value"] = 1e-9
    n.loads_t.p_set["town"] = np.where(hour < 8, 46.0, 5.0)
    n.loads_t.p_set["hospital"] = np.where((hour == 12) | (hour == 13), 10.0, 0.0)
    n.add(
        "Generator",
        "plant",
        bus="crit",
        carrier="gas",
        p_nom=16.0,
        marginal_cost=5.0,
        outage_rate_value=1e-9,
        outage_rate_basis="EFORd",
        mttr_hours=8.0,
    )
    n.generators["start_failure_rate"] = 0.0  # the plant starts every night (E4-40)
    payload = _run(n, _pack(target_lole_h=2.0)).sections["certification"].payload
    assert payload["critical_feeders"][0]["model"] == "sampled"
    if most == 500:  # too few draws for it: on the upper end
        assert "crit_feeder" in [x["name"] for x in payload["rare_outages"]]
        assert payload["lole_ci"][1] >= 2.92
        assert payload["verdict"] == "inconclusive"
    else:  # drawn often enough: the hub's hours and the bus's own
        assert payload["lole_h_per_year"] == pytest.approx(2.92 + 0.73, rel=0.3)
        assert payload["verdict"] == "fail"
