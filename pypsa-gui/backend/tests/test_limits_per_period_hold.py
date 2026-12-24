"""The limits per period of every asset hold in the solve, not only those of the first asset of its kind."""

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services import solver_service
from services.pypsa_service import PyPSAService
from services.solver import solve_rules
from services.vintage_service import (
    apply_vintage_bounds,
    outside_limits,
    set_bounds_for_asset,
)

PERIODS = [2030, 2035]
#: What each kind needs besides its bus, and its size attribute.
KINDS = {
    "Generator": ({"marginal_cost": 1.0}, "p_nom"),
    "Link": ({"bus0": "far"}, "p_nom"),
    "StorageUnit": ({"max_hours": 4.0, "cyclic_state_of_charge": True}, "p_nom"),
    "Store": ({"e_cyclic": True}, "e_nom"),
}


def _site(kind, names=("a", "b"), order=None, **more):
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product([PERIODS, range(4)], names=["period", "timestep"])
    )
    n.investment_periods = PERIODS
    n.add("Carrier", ["AC", "x"])
    n.add("Bus", ["site", "far"], carrier="AC")
    n.add("Generator", "cheap", bus="far", carrier="x", p_nom=1e4, marginal_cost=1.0)
    n.add("Generator", "dear", bus="site", carrier="x", p_nom=500.0, marginal_cost=9e4)
    solar = pd.Series([300.0, 300.0, 0.0, 0.0] * 2, n.snapshots)
    n.add("Generator", "sun", bus="site", carrier="x", p_nom=1.0, p_max_pu=solar)
    n.add("Load", "load", bus="site", p_set=100.0)
    keys, nom = KINDS[kind]
    bus = {"bus1": "site"} if kind == "Link" else {"bus": "site"}
    for i, name in enumerate(names):
        n.add(
            kind,
            name,
            carrier="x",
            capital_cost=1000.0 + i,
            **{f"{nom}_extendable": True, f"{nom}_max": 500.0},
            **{**bus, **keys, **more},
        )
    for name in order or names:
        set_bounds_for_asset(
            n, kind, name, {"2030": {"p_nom_max": 10.0}, "2035": {"p_nom_max": 20.0}}
        )
    return n


def _run(n):
    PyPSAService.set_network(n)
    return solver_service.run_simulation(
        solver_service.SolverConfig(
            multi_investment_periods=True, investment_periods=PERIODS, voll=0.0
        ),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )


def _solve(n):
    status, condition = _run(n)
    assert status == "ok", condition


@pytest.mark.parametrize("order", [("a", "b", "c"), ("c", "b", "a")])
@pytest.mark.parametrize("kind", list(KINDS))
def test_no_asset_is_built_beyond_its_limits(kind, order):
    n = _site(kind, names=("a", "b", "c"), order=order)
    _solve(n)
    built = n.meta["vintage_results"][kind]
    assert set(built) == set(order)
    for name in order:
        for stage, highest in zip(built[name]["periods"], (10.0, 20.0)):
            assert stage["p_nom_opt"] <= highest + 1e-6, (name, stage)
    total = n.components[kind].static[f"{KINDS[kind][1]}_opt"][list(order)].sum()
    assert total > 30.0  # the site wants more than one asset may give


@pytest.mark.parametrize("kind", list(KINDS))
def test_only_the_stages_are_sized_and_the_project_gets_its_assets_back(kind):
    n = _site(kind)
    frame, nom = n.components[kind].static, KINDS[kind][1]
    before = frame[f"{nom}_extendable"].copy()
    undo = []
    assert apply_vintage_bounds(n, undo, lambda _msg: None) == 4
    sized = n.components[kind].static[f"{nom}_extendable"]
    assert not sized[["a", "b"]].any() and sized[["a@2030", "b@2035"]].all()
    for action in reversed(undo):
        if action[0] == "col":
            _, attr, col, idx, original = action
            getattr(n, attr).loc[idx, col] = original
        else:
            action[1]()
    pd.testing.assert_series_equal(
        n.components[kind].static[f"{nom}_extendable"], before
    )


def test_an_asset_without_limits_beside_two_with_them_is_still_sized_freely():
    n = _site("Generator", names=("a", "b", "free"), order=("a", "b"))
    n.generators.loc["free", "capital_cost"] = 5000.0
    _solve(n)
    assert set(n.meta["vintage_results"]["Generator"]) == {"a", "b"}
    assert n.generators.p_nom_opt[["a", "b"]].tolist() == pytest.approx([10.0, 10.0])
    assert n.generators.at["free", "p_nom_opt"] == pytest.approx(80.0)


@pytest.mark.parametrize("highest", [10.0, 500.0])
@pytest.mark.parametrize("kind", list(KINDS))
def test_what_a_size_already_there_delivers_is_not_stored_as_built(kind, highest):
    """Too dear to extend: nothing is built, and the total stays the size that is there."""
    nom = KINDS[kind][1]
    n = _site(kind, names=("a",), **{nom: 60.0})
    n.components[kind].static.loc["a", "capital_cost"] = 1e9
    limits = {str(p): {"p_nom_max": highest} for p in PERIODS}
    set_bounds_for_asset(n, kind, "a", limits)
    _solve(n)
    held = n.meta["vintage_results"][kind]["a"]
    assert [e["p_nom_opt"] for e in held["periods"]] == pytest.approx([0.0, 0.0])
    assert held["initial_capacity"] == 60.0
    assert n.components[kind].static.at["a", f"{nom}_opt"] == pytest.approx(60.0)


# ── the check after each solve ───────────────────────────────────────────────


def test_a_plan_beyond_its_limits_is_an_error_by_name(monkeypatch):
    """The stages lose their upper limit on their way into the solve."""
    from services.solver import assumptions

    real = apply_vintage_bounds

    def unbounded(n, undo, phase):
        added = real(n, undo, phase)
        n.generators.loc["b@2030", "p_nom_max"] = 500.0
        return added

    monkeypatch.setattr(assumptions, "apply_vintage_bounds", unbounded)
    status, condition = _run(_site("Generator"))
    assert status == "error"
    assert condition == (
        "limits_per_period_broken: Generator “b”: 90 MW built in 2030, but the limit is "
        "0 to 10 MW"
    )


def test_limits_that_could_not_be_applied_are_an_error_by_name(monkeypatch):
    """The solve goes on without them otherwise, and only its log says so."""
    from services.solver import assumptions

    def fails(*_args):
        raise RuntimeError("no stages")

    monkeypatch.setattr(assumptions, "apply_vintage_bounds", fails)
    status, condition = _run(_site("Generator", names=("a",)))
    assert status == "error"
    assert "Generator “a”: its limits for 2030 were not used" in condition


def test_a_size_below_its_lower_limit_is_named_and_rounding_is_not():
    n = _site("Generator", names=("a",))
    set_bounds_for_asset(
        n, "Generator", "a", {"2030": {"p_nom_min": 5.0, "p_nom_max": 10.0}}
    )

    def stored(size):
        n.meta["vintage_results"] = {
            "Generator": {"a": {"periods": [{"build_year": 2030, "p_nom_opt": size}]}}
        }
        return outside_limits(n)

    assert stored(10.0005) == [] and stored(4.9995) == []
    assert stored(10.05) == [
        "Generator “a”: 10.05 MW built in 2030, but the limit is 5 to 10 MW"
    ]
    assert stored(4.9) == [
        "Generator “a”: 4.9 MW built in 2030, but the limit is 5 to 10 MW"
    ]


def test_a_store_is_named_in_mwh_and_a_missing_upper_limit_is_no_number():
    n = _site("Store", names=("a",))
    set_bounds_for_asset(n, "Store", "a", {"2030": {"p_nom_min": 5.0}})
    n.meta["vintage_results"] = {
        "Store": {"a": {"periods": [{"build_year": 2030, "p_nom_opt": 1.0}]}}
    }
    assert outside_limits(n) == [
        "Store “a”: 1 MWh built in 2030, but at least 5 MWh is required"
    ]


# ── which stored plans read out of date ──────────────────────────────────────


def _reached(n):
    return "limits_per_period" in solve_rules.touching(n, None)


def test_the_rule_reaches_only_a_project_with_two_such_assets_of_a_kind():
    assert _reached(_site("Generator"))
    assert not _reached(_site("Generator", names=("a",)))
    mixed = _site("Generator", names=("a",))
    mixed.add("Store", "s", bus="site", e_nom_extendable=True)
    set_bounds_for_asset(mixed, "Store", "s", {"2030": {"p_nom_max": 5.0}})
    assert not _reached(mixed)


def test_one_asset_that_may_grow_beside_a_fixed_one_is_enough():
    n = _site("Generator")
    n.generators.loc["a", "p_nom_extendable"] = False
    assert _reached(n)


@pytest.mark.parametrize("kind", list(KINDS))
def test_the_rule_reaches_one_asset_with_a_size_already(kind):
    """What that size delivered was stored as built in the first period."""
    nom = KINDS[kind][1]
    n = _site(kind, names=("a",), **{nom: 60.0})
    assert _reached(n)
    # Its own growth switched off changes nothing: the old top-up ran all the same.
    n.components[kind].static.loc["a", f"{nom}_extendable"] = False
    assert _reached(n)
    n.components[kind].static.loc["a", nom] = 0.0
    assert not _reached(n)


def test_the_rule_leaves_a_project_whose_plan_did_not_change():
    fixed = _site("Generator")
    fixed.generators.loc[["a", "b"], "p_nom_extendable"] = False
    assert not _reached(fixed)
    other_years = _site("Generator")
    for name in ("a", "b"):
        set_bounds_for_asset(
            other_years, "Generator", name, {"2040": {"p_nom_max": 5.0}}
        )
    assert not _reached(other_years)
    flat = pypsa.Network()
    flat.add("Bus", "site")
    flat.add("Generator", ["a", "b"], bus="site", p_nom_extendable=True)
    flat.meta["vintage_bounds"] = _site("Generator").meta["vintage_bounds"]
    assert not _reached(flat)
    lines = _site("Generator", names=("a",))
    for name in ("l1", "l2"):
        lines.add("Line", name, bus0="site", bus1="far", x=0.1, s_nom_extendable=True)
        set_bounds_for_asset(lines, "Line", name, {"2030": {"p_nom_max": 5.0}})
    assert not _reached(lines)


def test_a_plan_from_before_reads_out_of_date_until_it_is_solved_again():
    n = _site("Generator")
    assert solve_rules.outdated(n, None) == ("limits_per_period",)
    _solve(n)
    solve_rules.record(n, None)
    assert solve_rules.outdated(n, None) == ()
