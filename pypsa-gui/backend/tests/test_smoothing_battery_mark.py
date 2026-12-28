# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The setting that marks a smoothing battery (E6-18): the write, what earlier results read as, and the sizing's
note when no battery is marked."""

from __future__ import annotations

import math
import types

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.eh_columns import coerce_eh_value, normalise_eh_columns
from services.adequacy.sizing_loop_runner import _no_smoothing_battery
from services.solver import envelope_floors as EF


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", ["site", "cells"], carrier="AC")
    n.add("Load", "racks", bus="site", p_set=10.0)
    for b, role in (("a", "load_side"), ("b", "both"), ("shift", "generation_side"), ("plain", "")):
        n.add("StorageUnit", b, bus="site", carrier="battery", p_nom=5.0, max_hours=2.0)
        n.storage_units.loc[b, "eh_bess_role"] = role
    return n


def _split(n, name="own", role=None) -> None:
    """A battery as a store with its own charger and discharger."""
    n.add("Store", name, bus="cells", carrier="battery", e_nom=10.0)
    n.add("Link", f"{name} charger", bus0="site", bus1="cells", p_nom=5.0)
    n.add("Link", f"{name} discharger", bus0="cells", bus1="site", p_nom=5.0)
    for end in ("charger", "discharger"):
        n.stores.loc[name, end] = f"{name} {end}"
    if role:
        n.stores.loc[name, "eh_bess_role"] = role


def _fingerprint(n):
    from services.workflow_tools import _network_input_fingerprint

    return _network_input_fingerprint(
        types.SimpleNamespace(network=n, solver_state={"solver_config": {}}, user_ts={}, storage_dir=None))


def _body(b="a", **more):
    return {"name": b, "bus": "site", "carrier": "battery", "p_nom": 5.0, "max_hours": 2.0, **more}


def test_the_mark_is_set_and_removed_and_nobody_else_gets_one(client, install_network):
    n = _net()
    install_network(n)
    before = _fingerprint(n)
    r = client.put("/api/network/storage_units/a", json=_body(smoothing_tier=True))
    assert r.status_code == 200, r.text
    assert EF.smoothing_units(n) == ["a"]
    assert n.storage_units["smoothing_tier"].dtype == float
    assert n.storage_units["smoothing_tier"].drop("a").isna().all()
    assert _fingerprint(n) != before            # an earlier sizing reads out of date
    row = next(u for u in client.get("/api/network/storage_units").json() if u["name"] == "a")
    assert row["smoothing_tier"] == 1.0
    # The role's change leaves the mark; the solve refuses the pair by name.
    r = client.put("/api/network/storage_units/a", json=_body(eh_bess_role="generation_side"))
    assert r.status_code == 200, r.text
    assert EF.smoothing_units(n) == ["a"]
    r = client.put("/api/network/storage_units/a", json=_body(smoothing_tier=False, eh_bess_role="load_side"))
    assert r.status_code == 200, r.text
    assert EF.smoothing_units(n) == [] and _fingerprint(n) == before


def test_a_store_takes_the_mark_too(client, install_network):
    n = _net()
    _split(n)
    install_network(n)
    before = _fingerprint(n)
    r = client.put("/api/network/stores/own",
                   json={"name": "own", "bus": "cells", "carrier": "battery", "e_nom": 10.0, "smoothing_tier": True})
    assert r.status_code == 200, r.text
    assert EF.has_smoothing_battery(n) and _fingerprint(n) != before


def test_a_value_that_is_no_yes_or_no_is_refused(client, install_network):
    n = _net()
    install_network(n)
    r = client.put("/api/network/storage_units/a", json=_body(smoothing_tier="maybe"))
    assert r.status_code == 422 and "Smoothing battery: expected true/false" in r.text
    assert EF.smoothing_units(n) == []


@pytest.mark.parametrize("value, stored", [(True, 1.0), (False, 0.0), (1.0, 1.0), ("true", 1.0), (None, None), ("", None),
                                           (float("nan"), 0.0)])
def test_how_a_value_is_stored(value, stored):
    got = coerce_eh_value("StorageUnit", "smoothing_tier", value)
    assert math.isnan(got) if stored is None else got == stored


def test_a_save_keeps_the_stored_marks_as_they_are():
    n = _net()
    n.storage_units["smoothing_tier"] = [1.0, 0.0, np.nan, np.nan]
    before = _fingerprint(n)
    normalise_eh_columns(n)
    assert n.storage_units["smoothing_tier"].tolist()[:2] == [1.0, 0.0]
    assert n.storage_units["smoothing_tier"].isna().tolist() == [False, False, True, True]
    assert _fingerprint(n) == before


NONE = ("No battery is marked as a smoothing battery, and none has a battery role that allows it. Add a battery for this, "
        "or set the role of one to load side, then mark it.")


def test_the_note_names_the_batteries_that_could_be_marked():
    n = _net()
    assert _no_smoothing_battery(n) == (
        "No battery is marked as a smoothing battery. “a” and “b” could be by their battery roles. Mark those that "
        "smooth the load swing.")
    _split(n)
    assert "“a”, “b” and “own” could be" in _no_smoothing_battery(n)
    n.storage_units.loc[["a", "b"], "active"] = False
    assert _no_smoothing_battery(n) == (
        "No battery is marked as a smoothing battery. “own” could be one by its battery role. If it smooths the load "
        "swing, mark it.")
    n.links.loc["own discharger", "active"] = False
    assert _no_smoothing_battery(n) == NONE


@pytest.mark.parametrize("role, named", [("load_side", True), ("both", True), ("generation_side", False)])
def test_a_store_with_a_role_is_named_by_it(role, named):
    n = _net()
    _split(n, role=role)
    assert ("“own”" in _no_smoothing_battery(n)) is named


def test_a_store_without_a_charger_and_a_network_without_batteries():
    n = pypsa.Network()
    n.add("Bus", "site")
    assert _no_smoothing_battery(n) == NONE
    n.add("Store", "tank", bus="site")
    assert _no_smoothing_battery(n) == NONE
    m = _net()
    _split(m)
    m.stores.loc["own", "charger"] = ""
    assert "“own”" not in _no_smoothing_battery(m)


@pytest.mark.parametrize("more, said", [(3, "“x0”, “x1”, “x2”, “a” and “b” could"), (5, "“x3”, “x4” and 2 more could")])
def test_at_most_five_names(more, said):
    n = _net()
    for k in range(more):
        n.add("StorageUnit", f"x{k}", bus="site", carrier="battery", p_nom=1.0)
        n.storage_units.loc[f"x{k}", "eh_bess_role"] = "load_side"
    order = [f"x{k}" for k in range(more)] + ["a", "b", "shift", "plain"]
    n.storage_units = n.storage_units.loc[order]
    assert said in _no_smoothing_battery(n)
