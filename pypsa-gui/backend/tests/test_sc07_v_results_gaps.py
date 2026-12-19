"""
SC-07 V rows left partial in sc-07/record.md, results half (issue 08).

`site_scene_results` read the way a chat turn reads it, on the D07 oracle
project (solved; the shed holds the ammonia process `haber`). V69: process mass,
energy and allocated demand stay apart. V97: the read never turns an output
series into a model component and never starts a solve.
"""

from __future__ import annotations

import pytest

from services.site_scene import chat_results
from tests.test_site_scene_results import (
    A,
    B,
    C,
    PLANT,
    T3,
    _bind,
)
from tests import test_site_scene_results as _results

# Fixtures shared with their home module (assigned, not imported, so the
# test parameters that name them do not shadow an import).
project = _results.project
solved = _results.solved


def _read(client, bound_ctx, **kwargs):
    with bound_ctx(client):
        return chat_results.read(site_id="campus", snapshot=T3, **kwargs)


def _target(out, words, name):
    feature = next(f for f in out["features"] if f["feature"] == words)
    return next(t for t in feature["targets"] if t["name"] == name)


def _spy_solves(monkeypatch, solves):
    """The solve entry points themselves, not the chat tools' names for them."""
    from services import solver_service

    monkeypatch.setattr(
        solver_service, "run_simulation", lambda *a, **k: solves.append(a)
    )


def _counts(ctx):
    n = ctx.network
    return {
        c: len(getattr(n, c))
        for c in ("buses", "loads", "links", "stores", "storage_units", "generators")
    }


def test_v69_mass_energy_and_allocated_demand_are_three_quantities(
    client, solved, bound_ctx
):
    _bind(
        client,
        [  # a bind is the whole set: keep the shed's process
            {"feature": B, "target": {"class": "Link", "name": "haber"}},
            {
                "feature": A,
                "target": {"class": "Load", "name": "office"},
                "weight": 0.4,
            },
            {
                "feature": C,
                "target": {"class": "Load", "name": "office"},
                "weight": 0.6,
            },
        ],
        [PLANT],
    )
    out = _read(client, bound_ctx, window_from="2030-01-01T00:00:00", window_to=T3)
    nh3 = next(
        p
        for p in _target(out, "Proposed building 2", "haber")["ports"]
        if p["role"] == "output"
    )
    # Mass beside the energy rate, never in its place.
    assert nh3["rate"]["unit"] != "t/h" and nh3["rate_t"]["unit"] == "t/h"
    assert nh3["rate_t"]["value"] != pytest.approx(nh3["rate"]["value"])
    assert "allocated" not in nh3  # a whole process: nothing is allocated
    # An allocated demand is the native value times its explicit share, labelled as such.
    hall = _target(out, "Proposed building 1", "office")
    assert hall["allocation"] == {"basis": "explicit", "weight": 0.4}
    port = hall["ports"][0]
    assert port["allocated"]["value"] == pytest.approx(0.4 * port["rate"]["value"])
    assert port["allocated"]["unit"] == port["rate"]["unit"] == "MW"
    assert port["window_allocated"]["unit"] == "MWh"
    assert port["window_allocated"]["value"] == pytest.approx(
        0.4 * port["window_energy"]["value"]
    )


def test_v97_an_output_series_never_becomes_a_component_and_no_solve_starts(
    client, solved, bound_ctx, monkeypatch
):
    solves = []
    _spy_solves(monkeypatch, solves)
    with bound_ctx(client) as ctx:
        counts = _counts(ctx)
        carriers = set(ctx.network.carriers.index)
    _read(client, bound_ctx, window_from="2030-01-01T00:00:00", window_to=T3)
    with bound_ctx(client) as ctx:
        assert _counts(ctx) == counts and set(ctx.network.carriers.index) == carriers
    assert solves == []


def test_v97_before_a_solve_the_read_starts_none_and_says_unavailable(
    client, project, bound_ctx, monkeypatch
):
    solves = []
    _spy_solves(monkeypatch, solves)
    out = _read(client, bound_ctx)
    port = _target(out, "Proposed building 2", "haber")["ports"][0]
    assert port["rate"]["available"] is False and port["rate"]["reason"]
    assert solves == []
