"""
I7 of the campus island plan: frequency cuts back into sizing.

A cut is one failed I6 hour turned into a row of the hub LP: at that
(period, hour), the quantity the I2b rows already build must reach what the
frequency engine says passes (``frequency.cuts``, gridspine):

- ``inertia``: M(t) ≥ required, MW·s, M as in the RoCoF row (2M there);
- ``headroom_up`` / ``headroom_down``: the upward / downward power at 0⁺ of
  the (b↑) / (b↓) rows ≥ required, MW;
- ``droop``: ΣK(t) ≥ required, MW/Hz, ΣK as in the qss row.

The cuts ride on the sidecar the solve reads (``island["cuts"]``). The hand
case: 10 MW import, a GFM droop BESS at 100/MW and nothing else, so the
seamless headroom alone buys p_nom = 10. Per MW the BESS gives
M = τ_f/(2R) = 0.1/(2·0.04) = 1.25 MW·s and K = 1/(R·f0) = 0.5 MW/Hz.
"""
import pandas as pd
import pytest

from services.solver.island import IslandRefusal
from tests.test_island_rows import _BESS, TOL, _hub, _p_nom, _seamless, _solve, _units


def _cut(kind, required, hour=0, period=2030, scenario="seamless"):
    return {"period": period, "hour": hour, "scenario": scenario, "kind": kind, "required": required}


def _with(cuts, **kw):
    island = _seamless(_units(), **kw)
    island["cuts"] = list(cuts)
    return island


def test_without_cuts_the_headroom_alone_sizes_the_bess():
    n = _solve(_hub(load=10.0), _with([]))
    assert _p_nom(n) == pytest.approx(10.0, abs=TOL)


def test_an_inertia_cut_buys_the_bess_its_inertia_needs():
    """M ≥ 25 MW·s at 1.25 MW·s per MW: p_nom = 20."""
    n = _solve(_hub(load=10.0), _with([_cut("inertia", 25.0, hour=2)]))
    assert _p_nom(n) == pytest.approx(20.0, abs=TOL)


def test_a_droop_cut_buys_the_bess_its_gain_needs():
    """ΣK ≥ 15 MW/Hz at 0.5 MW/Hz per MW: p_nom = 30."""
    n = _solve(_hub(load=10.0), _with([_cut("droop_gain", 15.0, hour=1)]))
    assert _p_nom(n) == pytest.approx(30.0, abs=TOL)


@pytest.mark.parametrize("kind", ["headroom_up", "headroom_down"])
def test_a_headroom_cut_buys_the_headroom(kind):
    """A BESS that cannot charge (p_min_pu 0), so cyclic storage cannot
    dispatch at all and cannot buy headroom with dispatch: its headroom is
    p_nom both ways, and a 12 MW cut buys 12. (Were it free to charge, the
    cut would cost nothing: charging raises the import, so the seamless step
    grows with the headroom it buys.)"""
    n = _hub(load=10.0)
    n.storage_units.at["bess", "p_min_pu"] = 0.0
    n = _solve(n, _with([_cut(kind, 12.0, hour=1)]))
    assert _p_nom(n) == pytest.approx(12.0, abs=TOL)


def test_a_cut_is_one_row_at_its_own_hour():
    n = _hub(load=10.0)
    _solve(n, _with([_cut("inertia", 25.0, hour=2), _cut("droop_gain", 1.0, hour=3)]))
    rows = {name: c for name, c in n.model.constraints.items() if name.startswith("Island-cut-")}
    assert sorted(rows) == ["Island-cut-droop_gain-2030-3", "Island-cut-inertia-2030-2"]
    assert all(c.data.sizes.get("snapshot", 1) == 1 for c in rows.values())
    assert n._island_facts["cuts"] == {"applied": ["Island-cut-droop_gain-2030-3", "Island-cut-inertia-2030-2"],
                                       "not_applied": []}


def test_the_tightest_cut_wins_and_a_slack_one_changes_nothing():
    n = _solve(_hub(load=10.0), _with([_cut("inertia", 5.0, hour=0), _cut("inertia", 25.0, hour=1)]))
    assert _p_nom(n) == pytest.approx(20.0, abs=TOL)


def test_a_cut_for_another_period_or_scenario_is_kept_out_and_said_so():
    n = _hub(load=10.0)
    _solve(n, _with([_cut("inertia", 1e6, period=2040), _cut("inertia", 1e6, scenario="planned")]))
    assert _p_nom(n) == pytest.approx(10.0, abs=TOL)
    out = n._island_facts["cuts"]
    assert out["applied"] == []
    assert [c["reason"] for c in out["not_applied"]] == [
        "no period 2040 in this solve", "planned: only seamless cuts have rows (the 0⁺ rows I2b builds)"]


def test_a_cut_past_the_periods_hours_is_refused():
    with pytest.raises(IslandRefusal, match="hour 9"):
        _solve(_hub(load=10.0), _with([_cut("inertia", 1.0, hour=9)]))


def test_a_cut_of_an_unknown_kind_is_refused():
    with pytest.raises(IslandRefusal, match="kind"):
        _solve(_hub(load=10.0), _with([_cut("damping", 1.0)]))


# ── the primal estimate (Q6): the cheapest candidate that meets the cut ─────


from services.solver.island import _cut_coefficients as island_cut_coefficients  # noqa: E402
from services.solver.island import cut_estimates  # noqa: E402
from services.solver_service import SolverConfig  # noqa: E402
from tests.test_island_rows import _a, _genset  # noqa: E402


def _estimate(cut, n=None, units=None, cfg=None):
    n = n if n is not None else _hub(load=10.0)
    island = _seamless(units or _units())
    (row,) = cut_estimates(n, island, [cut], cfg or SolverConfig())
    return row


def test_the_estimate_is_the_shortfall_over_the_bess_coefficient_times_its_cost():
    """Inertia: ΔM = 25 − 12.5 at 1.25 MW·s/MW is 10 MW at 100/MW = 1000.
    Droop: ΔK = 15 − 5 at 0.5 MW/Hz per MW is 20 MW = 2000. Headroom up:
    12 − 10 = 2 MW = 200."""
    for kind, required, current, mw, cost in (("inertia", 25.0, 12.5, 10.0, 1000.0),
                                              ("droop_gain", 15.0, 5.0, 20.0, 2000.0),
                                              ("headroom_up", 12.0, 10.0, 2.0, 200.0)):
        row = _estimate({**_cut(kind, required), "current": current})
        assert row["candidate"] == "bess", kind
        assert row["added_mw"] == pytest.approx(mw), kind
        assert row["estimate"] == pytest.approx(cost), kind
        assert row["label"].startswith("estimate")


def _staged(**units):
    """Two periods, 2030 and 2040; ``units`` (build_year, capital cost) are extendable batteries beside ``bess``."""
    n = _hub(load=10.0)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], pd.date_range("2030-01-01", periods=2, freq="h")]))
    n.investment_periods = [2030, 2040]
    n.storage_units.loc["bess", ["build_year", "lifetime"]] = [2030, 50.0]
    for name, (year, cost) in units.items():
        n.add("StorageUnit", name, bus="site", p_nom_extendable=True, capital_cost=cost, max_hours=4.0,
              build_year=year, lifetime=50.0)
    return n, _units(extra={name: dict(_BESS) for name in units})


def test_a_cheaper_unit_not_yet_built_in_the_cuts_period_is_no_candidate():
    """Issue 07: "later" costs 1/MW but is built in 2040; the 2030 cut is met by the next one, the 2040 cut by it."""
    n, units = _staged(later=(2040, 1.0))
    for period, candidate, cost in ((2030, "bess", 200.0), (2040, "later", 2.0)):
        row = _estimate({**_cut("headroom_up", 12.0, period=period), "current": 10.0}, n=n, units=units)
        assert (row["candidate"], row["estimate"]) == (candidate, pytest.approx(cost)), period


def test_a_cut_with_every_candidate_built_later_has_no_estimate_and_says_why():
    n, units = _staged()
    n.storage_units.at["bess", "build_year"] = 2040
    row = _estimate({**_cut("headroom_up", 12.0, period=2030), "current": 10.0}, n=n, units=units)
    assert row["candidate"] is None and row["estimate"] is None and row["added_mw"] is None
    assert row["label"] == "No estimate: no unit that the solve can enlarge adds up headroom in 2030."


def test_the_cheapest_candidate_wins():
    """A spinning extendable genset at 120/MW gives H/cos φ = 1.5/0.8 =
    1.875 MW·s per MW: 12.5 MW·s of it is 6.667 MW = 800, below the BESS's
    1000."""
    n = _hub(load=10.0)
    n.add("Generator", "g", bus="site", p_nom_extendable=True, capital_cost=120.0, marginal_cost=1000.0)
    units = _units(gensets={"g": _genset(spinning=True, p_min_pu=_a(0.3))})
    row = _estimate({**_cut("inertia", 25.0), "current": 12.5}, n=n, units=units)
    assert row["candidate"] == "g"
    assert row["added_mw"] == pytest.approx(12.5 / 1.875)
    assert row["estimate"] == pytest.approx(800.0)


@pytest.mark.parametrize("p_min_pu, step_pct, coef", [(0.3, 20.0, 0.2), (0.7, 50.0, 0.3)])
def test_a_spinning_gensets_headroom_is_credited_at_its_load_step(p_min_pu, step_pct, coef):
    """Headroom up on a spinning extendable genset is credited per MW at
    η·min(load_step_max_pct, max p_max_pu − p_min_pu), as the E1 and event
    rows credit it (frequency.py:632). At a 20 % step, below 1 − 0.3, the
    step binds: one MW gives 0.2 MW, so the 2 MW shortfall is 10 MW of genset
    at 10/MW = 100 (at η per MW, 2 MW = 20). At p_min_pu 0.7 the room binds,
    1 − 0.7 = 0.3 below the 50 % step: 2/0.3 = 6.67 MW = 66.7 (without the
    minimum load, 0.5: 4 MW = 40). Both are below the BESS's 200."""
    n = _hub(load=10.0)
    n.add("Generator", "g", bus="site", p_nom_extendable=True, capital_cost=10.0, marginal_cost=1000.0)
    units = _units(gensets={"g": _genset(spinning=True, p_min_pu=_a(p_min_pu),
                                         load_step_max_pct=_a(step_pct))})
    coefs = island_cut_coefficients(n, _seamless(units))["headroom_up"]
    assert [c for c in coefs if c[0] == "g"] == [("g", "Generator", pytest.approx(coef))]
    row = _estimate({**_cut("headroom_up", 12.0), "current": 10.0}, n=n, units=units)
    assert row["candidate"] == "g"
    assert row["added_mw"] == pytest.approx(2.0 / coef)
    assert row["estimate"] == pytest.approx(10.0 * 2.0 / coef)


@pytest.mark.parametrize("kind, short, mw", [("inertia", 10.0, 10.0 / 1.875), ("headroom_up", 4.0, 20.0)])
def test_a_genset_priced_by_its_purchase_cost_is_not_free(kind, short, mw):
    """E1-12: a genset at 581,394.90 per MW, 7 % and 25 years pays
    581,394.90 x 0.0858105 = 49,889.8 per MW and year; its capital_cost
    column stays 0. 5.33 MW are 266,079 per year, 20 MW 997,796."""
    n = _hub(load=10.0)
    n.storage_units.at["bess", "p_nom_extendable"] = False
    n.add("Generator", "g", bus="site", p_nom_extendable=True, overnight_cost=581_394.90, discount_rate=0.07,
          lifetime=25.0, marginal_cost=1000.0)
    units = _units(gensets={"g": _genset(spinning=True, p_min_pu=_a(0.3), load_step_max_pct=_a(20.0))})
    row = _estimate({**_cut(kind, 12.5 + short), "current": 12.5}, n=n, units=units)
    assert (row["candidate"], row["added_mw"]) == ("g", pytest.approx(mw))
    assert row["estimate"] == pytest.approx(mw * 581_394.90 * 0.07 / (1 - 1.07**-25))


def test_the_cheapest_unit_is_the_cheapest_whatever_way_it_is_priced():
    """The genset's purchase cost makes it dearer than the battery at 100 per
    MW and year; its empty capital_cost column named it cheapest."""
    n = _hub(load=10.0)
    n.add("Generator", "g", bus="site", p_nom_extendable=True, overnight_cost=581_394.90, discount_rate=0.07,
          lifetime=25.0, marginal_cost=1000.0)
    units = _units(gensets={"g": _genset(spinning=True, p_min_pu=_a(0.3))})
    row = _estimate({**_cut("inertia", 25.0), "current": 12.5}, n=n, units=units)
    assert (row["candidate"], row["estimate"]) == ("bess", pytest.approx(1000.0))


def test_the_estimate_counts_the_fixed_yearly_costs():
    n = _hub(load=10.0)
    n.storage_units.at["bess", "fom_cost"] = 7.0
    row = _estimate({**_cut("inertia", 25.0), "current": 12.5}, n=n)
    assert row["estimate"] == pytest.approx(10.0 * 107.0)


def _two(first=None, second=None, **bess):
    """The battery at 100 per MW and year and the spinning gensets given; the
    inertia cut is 12.5 MW·s short: 10 MW of battery, 6.667 MW of genset."""
    n = _hub(load=10.0)
    for column, value in bess.items():
        n.storage_units.at["bess", column] = value
    gensets = {}
    for name, costs in (("g", first), ("h", second)):
        if costs is not None:
            n.add("Generator", name, bus="site", p_nom_extendable=True, marginal_cost=1000.0)
            for column, value in costs.items():  # n.add would read an empty cost as 0
                n.generators.at[name, column] = value
            gensets[name] = _genset(spinning=True, p_min_pu=_a(0.3))
    return _estimate({**_cut("inertia", 25.0), "current": 12.5}, n=n, units=_units(gensets=gensets))


def test_a_blank_rate_and_life_come_from_the_projects_settings():
    n = _hub(load=10.0)
    n.storage_units.at["bess", "overnight_cost"] = 1000.0
    row = _estimate({**_cut("inertia", 25.0), "current": 12.5}, n=n,
                    cfg=SolverConfig(discount_rate=0.0, default_lifetime=10))
    assert row["estimate"] == pytest.approx(10.0 * 1000.0 / 10)


def test_a_unit_without_a_cost_is_named_but_never_the_cheapest_while_another_has_one():
    row = _two({"capital_cost": 0.0})
    assert (row["candidate"], row["estimate"], row["added_mw"]) == ("bess", pytest.approx(1000.0), pytest.approx(10.0))
    free = "No cost is entered for “G”, so the solve counts it as free."
    assert row["estimate_note"] == free
    none = _two({"capital_cost": 0.0}, capital_cost=0.0)
    assert none["candidate"] in ("g", "bess") and none["estimate"] is None and none["added_mw"] > 0.0
    assert "“G”" in none["estimate_note"] and "“BESS”" in none["estimate_note"]
    assert none["estimate_note"].endswith("so the solve counts them as free.")
    assert _two({"capital_cost": 120.0})["estimate_note"] == ""


@pytest.mark.parametrize("unknown", [{"capital_cost": float("nan")}, {"overnight_cost": float("inf")}])
@pytest.mark.parametrize("g_first", [True, False])
def test_an_unknown_cost_never_wins(unknown, g_first):
    known = {"capital_cost": 120.0}
    row = _two(*((unknown, known) if g_first else (known, unknown)))
    assert (row["candidate"], row["estimate"]) == ("h" if g_first else "g", pytest.approx(800.0))
    assert row["estimate_note"] == (f"The cost of “{'G' if g_first else 'H'}” can't be worked out, so it is left out. "
                                    "Check its cost inputs.")


def test_when_no_unit_is_left_the_note_names_them_and_says_why():
    """A genset with its minimum output at its maximum has no upward room."""
    n = _hub(load=10.0)
    n.storage_units.at["bess", "capital_cost"] = float("nan")
    n.add("Generator", "g", bus="site", p_nom_extendable=True, capital_cost=1.0, marginal_cost=1000.0,
          p_max_pu=0.3)
    units = _units(gensets={"g": _genset(spinning=True, p_min_pu=_a(0.3))})
    row = _estimate({**_cut("headroom_up", 12.0), "current": 10.0}, n=n, units=units)
    assert (row["candidate"], row["added_mw"], row["estimate"]) == (None, None, None)
    assert row["estimate_note"] == ("The cost of “BESS” can't be worked out, so it is left out. Check its cost inputs. "
                                    "No estimate: “G” adds nothing to this cut.")
    n.storage_units.at["bess", "capital_cost"] = 100.0
    row = _estimate({**_cut("headroom_up", 12.0), "current": 10.0}, n=n, units=units)
    assert (row["candidate"], row["estimate_note"]) == ("bess", "")


def test_a_purchase_cost_of_zero_is_a_cost_of_zero_not_an_unknown_one():
    row = _two({"overnight_cost": 0.0})
    assert (row["candidate"], row["estimate"]) == ("g", 0.0)
    assert row["estimate_note"] == ""                             # typed, so it is no missing input


def test_several_units_are_named_in_the_plural_and_five_at_most():
    n = _hub(load=10.0)
    n.storage_units.at["bess", "p_nom_extendable"] = False
    names = [f"g{i}" for i in range(7)]
    for name in names:
        n.add("Generator", name, bus="site", p_nom_extendable=True, capital_cost=1.0, marginal_cost=1000.0, p_max_pu=0.3)
    units = _units(gensets={name: _genset(spinning=True, p_min_pu=_a(0.3)) for name in names})
    cut = {**_cut("headroom_up", 12.0), "current": 10.0}
    shown = "“G0”, “G1”, “G2”, “G3”, “G4” and 2 more"
    row = _estimate(cut, n=n, units=units)
    assert row["estimate_note"] == row["label"] == f"No estimate: {shown} add nothing to this cut."
    n.generators["p_max_pu"] = 1.0
    n.generators["capital_cost"] = float("nan")
    assert _estimate(cut, n=n, units=units)["estimate_note"] == (
        f"The cost of {shown} can't be worked out, so they are left out. Check their cost inputs.")


def test_a_class_whose_costs_cannot_be_read_leaves_its_units_out(monkeypatch):
    from services.solver import periodized_costs

    real = periodized_costs.periodized_capital_costs
    monkeypatch.setattr(periodized_costs, "periodized_capital_costs",
                        lambda n, cfg: {k: v for k, v in real(n, cfg).items() if k != "generators"})
    row = _two({"capital_cost": 1.0})
    assert (row["candidate"], row["estimate_note"]) == (
        "bess", "The cost of “G” can't be worked out, so it is left out. Check its cost inputs.")


def test_more_than_the_unit_may_still_grow_is_said():
    assert _two(p_nom_max=15.0, p_nom_opt=5.0)["estimate_note"] == ""
    assert _two(p_nom_max=14.0, p_nom_opt=5.0)["estimate_note"] == (
        "“BESS” can only grow by 9 MW more, so it can't meet this cut alone.")


def test_a_cold_genset_gives_no_inertia_at_the_instant_and_is_no_candidate():
    n = _hub(load=10.0)
    n.add("Generator", "g", bus="site", p_nom_extendable=True, capital_cost=1.0, marginal_cost=1000.0)
    units = _units(gensets={"g": _genset()})               # not spinning
    assert _estimate({**_cut("inertia", 25.0), "current": 12.5}, n=n, units=units)["candidate"] == "bess"


def test_a_met_cut_costs_nothing_and_one_without_a_candidate_says_so():
    met = _estimate({**_cut("inertia", 10.0), "current": 12.5})  # see also below
    assert (met["estimate"], met["added_mw"], met["estimate_note"]) == (0.0, 0.0, "")
    n = _hub(load=10.0)
    n.storage_units.at["bess", "p_nom_extendable"] = False
    row = _estimate({**_cut("inertia", 25.0), "current": 12.5}, n=n)
    assert row["candidate"] is None and row["estimate"] is None
    assert row["estimate_note"] == "No estimate: no unit that the solve can enlarge adds inertia."
    assert row["label"] == row["estimate_note"]


# ── the applied cuts ride on the sidecar the solve reads (owner QB) ─────────


import json  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from services.solver import island as island_mod  # noqa: E402
from tests.test_campus_island_service import _config  # noqa: E402


def _project_dir(tmp_path, monkeypatch, cuts=None):
    (tmp_path / "island_config.json").write_text(json.dumps(_config()))
    if cuts is not None:
        (tmp_path / "island_cuts.json").write_text(json.dumps({"cuts": cuts, "trials": []}))
    from services.pypsa_service import PyPSAService
    monkeypatch.setattr(PyPSAService, "solve_target_context",
                        staticmethod(lambda: SimpleNamespace(storage_dir=str(tmp_path))))


def test_the_projects_applied_cuts_reach_the_solve(tmp_path, monkeypatch):
    cuts = [_cut("inertia", 25.0, hour=2)]
    _project_dir(tmp_path, monkeypatch, cuts)
    assert island_mod.load_project_island()["cuts"] == cuts


def test_without_a_cuts_file_the_solve_has_no_cuts(tmp_path, monkeypatch):
    _project_dir(tmp_path, monkeypatch)
    assert island_mod.load_project_island()["cuts"] == []


def test_a_cuts_file_that_is_not_json_is_refused_by_name(tmp_path, monkeypatch):
    _project_dir(tmp_path, monkeypatch)
    (tmp_path / "island_cuts.json").write_text("{not json")
    with pytest.raises(IslandRefusal, match="applied frequency cuts of this project cannot be read"):
        island_mod.load_project_island()


def test_the_bundle_carries_the_applied_cuts_and_a_template_ships_none():
    """The cuts change what the project solves, so they travel with it as
    the sidecar does; a template starts without any."""
    from routers.projects import _BUNDLE_FILES, _TEMPLATE_SIDECARS
    assert island_mod.CUTS_FILE == "island_cuts.json"
    assert island_mod.CUTS_FILE in _BUNDLE_FILES
    assert island_mod.CUTS_FILE not in _TEMPLATE_SIDECARS


# ── closing the mutation survivors ──────────────────────────────────────────


def _spinning_genset_hub():
    """The hand hub with a fixed 5 MW spinning genset at 1000/MWh, minimum
    load 0.3 (1.5 MW), and a BESS that cannot charge. The genset cuts the
    10 MW import step to 8.5 and has 5 − 1.5 = 3.5 MW of upward headroom,
    credited at its 50 % load step, 2.5 MW (frequency.py:632; a constant: its
    p_nom is fixed), none downward. So the seamless step alone buys a 6 MW
    BESS."""
    n = _hub(load=10.0, gensets=[("g", 5.0)])
    n.storage_units.at["bess", "p_min_pu"] = 0.0
    island = _seamless(_units(gensets={"g": _genset(spinning=True, p_min_pu=_a(0.3))}))
    return n, island


@pytest.mark.parametrize("kind, p_nom, with_events", [
    (None, 6.0, 7.5), ("headroom_up", 9.5, 9.5), ("headroom_down", 12.0, 12.0)])
def test_upward_and_downward_headroom_are_told_apart(kind, p_nom, with_events):
    """A 12 MW cut: upward, the genset's 2.5 MW credit counts, so the BESS
    needs 9.5; downward only the BESS absorbs, so it needs 12. With no cut
    and the event rows, the 10 MW load is E2's step against the genset's
    50 % step credit, 2.5 MW: the BESS needs 7.5 (the cuts still bind above
    it)."""
    for event_rows, want in ((False, p_nom), (True, with_events)):
        n, island = _spinning_genset_hub()
        island["cuts"] = [] if kind is None else [_cut(kind, 12.0, hour=1)]
        _solve(n, island, event_rows=event_rows)
        assert _p_nom(n) == pytest.approx(want, abs=TOL)


def test_a_cut_with_dispatch_terms_is_taken_at_its_own_snapshot_only():
    n, island = _spinning_genset_hub()
    island["cuts"] = [_cut("headroom_up", 12.0, hour=1)]
    _solve(n, island)
    c = n.model.constraints["Island-cut-headroom_up-2030-1"]
    assert list(c.data.indexes["snapshot"]) == [n.snapshots[1]]


def test_of_two_cuts_at_one_hour_and_kind_the_tighter_holds():
    n = _solve(_hub(load=10.0), _with([_cut("inertia", 25.0, hour=1), _cut("inertia", 5.0, hour=1)]))
    assert _p_nom(n) == pytest.approx(20.0, abs=TOL)


def test_a_met_cut_names_no_candidate():
    row = _estimate({**_cut("inertia", 10.0), "current": 12.5})
    assert row["candidate"] is None and row["added_mw"] == 0.0


def test_the_cut_kinds_have_the_panels_names():
    import re
    from pathlib import Path

    from services.solver.island import CUT_KINDS, CUT_WORDS

    panel = (Path(__file__).resolve().parents[2] / "frontend/src/pages/CampusIslandCutsSection.tsx").read_text()
    block = re.search(r"KIND_WORDS: Record<string, string> = \{(.*?)\}", panel, re.S).group(1)
    assert dict(re.findall(r"(\w+): '([^']+)'", block)) == CUT_WORDS and set(CUT_WORDS) == set(CUT_KINDS)


@pytest.mark.parametrize("mw, words", [
    (0.0, "0.00 MW"), (0.004, "0.004 MW"), (0.0125, "0.0125 MW"), (0.1, "0.10 MW"), (0.75, "0.75 MW"), (1.0, "1.00 MW"), (1234.5, "1,234.50 MW")])
def test_a_small_site_reads_its_megawatts(mw, words):
    from services.solver.island import _mw_words

    assert _mw_words(mw) == words
