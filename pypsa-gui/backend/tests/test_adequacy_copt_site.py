# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
E7-02: the COPT screening reads the site, not the supply behind its grid link.

``/results/copt`` put every unit on one bus and ignored the link between them:
an open tie to a 100 MW supply read as no shortfall at all. Every expected
figure is counted here over all states of the units.
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import copt_endpoint, link_supply
from services.pypsa_service import PyPSAService
from tests.test_adequacy_mc_sampled_fleet import EH_TEMPLATES

LOAD = np.array([6.0, 14.0, 23.0, 31.0, 38.0, 44.0])
WEIGHT = 20.0


def _site(units, *, link=None, supply=None, grid_load=0.0):
    """Units ``(MW, rate)`` on a site; ``link``: ``p_nom``, ``p_max_pu``, rate;
    ``supply``: the grid's units ``(MW, rate or None)``."""
    n = pypsa.Network()
    n.set_snapshots(range(len(LOAD)))
    n.snapshot_weightings.loc[:, :] = WEIGHT
    n.add("Bus", "hub", carrier="AC")
    n.add("Load", "site", bus="hub", p_set=LOAD)

    def unit(name, bus, mw, rate):
        n.add("Generator", name, bus=bus, carrier="supply", p_nom=mw)
        if rate is not None:
            n.generators.loc[name, ["outage_rate_value", "mttr_hours"]] = [rate, 10.0]

    for i, (mw, rate) in enumerate(units):
        unit(f"engine_{i}", "hub", mw, rate)
    if link is not None:
        mw, p_max_pu, rate = link
        n.add("Bus", "grid", carrier="AC")
        if grid_load:
            n.add("Load", "town", bus="grid", p_set=grid_load)
        for i, (size, q) in enumerate(supply):
            unit(f"grid_{i}", "grid", size, q)
        n.add("Link", "tie", bus0="grid", bus1="hub", p_nom=mw, p_max_pu=p_max_pu)
        n.links.loc["tie", ["eh_role", "outage_rate_value", "mttr_hours"]] = [
            "grid_import", rate, 10.0]  # fmt: skip
    return n


def _counted(units, link=None, supply=(), grid_load=0.0):
    """LOLE, EUE and the highest hourly risk over every state."""
    mw, p_max_pu, rate = link or (0.0, 0.0, 0.0)
    rates = [q for _mw, q in units] + [rate or 0.0] + [q or 0.0 for _mw, q in supply]
    lolp, eue = np.zeros(len(LOAD)), np.zeros(len(LOAD))
    for state in itertools.product((0, 1), repeat=len(rates)):
        p = np.prod([1 - q if up else q for q, up in zip(rates, state)])
        own = sum(size * up for (size, _q), up in zip(units, state))
        tie, grid = state[len(units)], state[len(units) + 1 :]
        spare = max(sum(s * up for (s, _q), up in zip(supply, grid)) - grid_load, 0.0)
        short = np.maximum(LOAD - own - min(tie * mw * p_max_pu, spare), 0.0)
        lolp += p * (short > 1e-9)
        eue += p * short
    return lolp.sum() * WEIGHT, eue.sum() * WEIGHT, lolp.max()


def _totals(metrics):
    """``metrics`` as the engine gives them: a stage's years are the tab's own."""
    stages = metrics["by_period"].items()
    plain = {p: {k: v for k, v in s.items() if k != "years"} for p, s in stages}
    return {**metrics, "by_period": plain}


def _copt(n):
    return copt_endpoint.build_copt_payload(n, None, get_lock=PyPSAService.get_lock)


DIESELS = [(20.0, 0.05), (15.0, 0.05), (10.0, 0.1)]
BIG = [(500.0, None)]


@pytest.mark.parametrize(
    "link, supply, grid_load, model",
    [
        ((100.0, 0.0, None), [(100.0, 0.01)], 0.0, "islanded"),  # the tie is open
        ((12.0, 1.0, 0.02), BIG, 0.0, "sampled_unit"),
        ((12.0, 0.5, 0.02), BIG, 0.0, "sampled_unit"),
        ((12.0, 1.0, None), BIG, 0.0, "firm_block"),
        ((12.0, 1.0, 0.02), [(30.0, 0.04), (25.0, 0.1)], 35.0, "zonal"),
        ((12.0, 1.0, None), [(30.0, 0.04), (25.0, 0.1)], 35.0, "zonal"),
        # A grid without outage data gives what it has left, at most the link's size.
        ((12.0, 1.0, 0.02), [(40.0, None)], 35.0, "zonal"),
        ((12.0, 1.0, None), [(40.0, None)], 35.0, "zonal"),
        ((12.0, 1.0, None), [(40.0, None)], 28.0, "firm_block"),
    ],
)
def test_the_site_gets_what_the_link_can_bring(link, supply, grid_load, model):
    out = _copt(_site(DIESELS, link=link, supply=supply, grid_load=grid_load))
    m, want = out["metrics"], _counted(DIESELS, link, supply, grid_load)
    got = (m["lole_hours"], m["eue_mwh"], m["lolp_max"])
    assert got == pytest.approx(want, rel=1e-9)
    (period,) = m["by_period"].values()
    assert (period["lole_hours"], period["eue_mwh"]) == pytest.approx(want[:2])
    assert out["scope"]["mode"] == "hub_side"
    assert out["scope"]["import_model"] == model
    assert out["fleet"]["units"] == 3 + (link[2] is not None)
    assert out["fleet"]["must_take"] == 0  # the grid's own are not the site's
    assert not {r["name"] for r in out["per_mode"]} & {"grid_0", "grid_1"}


def test_without_a_link_to_the_grid_nothing_changes():
    n = _site(DIESELS)
    out = _copt(n)
    m = out["metrics"]
    assert (m["lole_hours"], m["eue_mwh"], m["lolp_max"]) == pytest.approx(
        _counted(DIESELS)
    )
    assert out["scope"]["mode"] == "whole_network" and out["scope"]["notes"] == []
    from services.adequacy import copt

    units, residual, w = copt.fleet_and_residual(n)
    old = copt.screening_analysis(units, residual, weights=w, voll=0.0, delta_mw=1.0)
    assert {k: _totals(m)[k] for k in old["metrics"]} == old["metrics"]
    assert [r["delta_eue_mwh"] for r in out["per_mode"]] == [
        r["delta_eue_mwh"] for r in old["rows"]
    ]


#: Warnings, how the grid counts, storage, rounding, Monte Carlo, ranking (UX).
ORDER = [
    "feeder_not_counted", "link_unmarked", "site_assumed", "link_bypassed", "link_counted", "link_never_fails",
    "link_open",
    "link_more", "no_limits", "storage", "import_rounded", "mc_differs", "grid_limited", "ranking",
    "ranking_events"]  # fmt: skip


def _said(*args, change=lambda n: None, **kw):
    """Every sentence but the one on storage, as ``(id, text, names)``."""
    n = _site(DIESELS, *args, **kw)
    change(n)
    out = _copt(n)
    modes = copt_endpoint.build_fmea_modes_payload(
        n, None, sweep_record=None, get_lock=PyPSAService.get_lock
    )
    assert modes["scope"] == {k: out["scope"][k] for k in ("mode", "statements")}
    said = out["scope"]["statements"]
    ids = [s["id"] for s in said]
    assert ids == sorted(ids, key=ORDER.index)
    assert said[ids.index("storage")] == {
        "id": "storage",
        "names": [],
        "text": "Batteries and other storage are not counted. The Monte Carlo run and "
        "the energy hub study count them.",
    }
    return [(s["id"], s["text"], s["names"]) for s in said if s["id"] != "storage"]


NO_LIMITS = (
    "no_limits",
    "The limits of lines and links are not counted, so the shortfall can be too low.",
    [],
)
THROUGH = "The grid counts only through “tie”, up to 12 MW"
IN_FULL = "so the supply behind it is counted in full."


def test_the_side_taken_as_the_site_is_said_first():
    """E4-14: nothing here tells the site from the grid but the way the link is drawn."""
    tie = dict(link=(12.0, 1.0, 0.02), supply=[(90.0, None)], grid_load=5.0)

    def both_ways(n):
        n.links.loc["tie", "p_min_pu"] = -1.0

    (sid, text, names), *_rest = _said(**tie, change=both_ways)
    assert (sid, names) == ("site_assumed", ["tie"])
    assert text.startswith(
        "This figure takes “hub” as the site and “grid” as the grid side, because"
    )
    assert text.endswith("To settle it, mark a critical bus on the site's side.")

    def marked(n):
        both_ways(n)
        n.buses["eh_critical"] = [b == "hub" for b in n.buses.index]

    assert "site_assumed" not in [s for s, _t, _n in _said(**tie, change=marked)]


def test_a_link_that_only_sends_away_is_said_so():
    def turned(n):
        n.buses["eh_critical"] = [b == "hub" for b in n.buses.index]
        n.links.loc["tie", ["bus0", "bus1"]] = ["hub", "grid"]

    assert _said(link=(12.0, 1.0, 0.02), supply=BIG, change=turned)[0] == (
        "link_open", "“tie” can only send power away from the site, so the grid behind it is not counted.",
        ["tie"])  # fmt: skip


def test_a_link_never_failing_is_said_and_one_that_is_open_too():
    counted = ("link_counted", f"{THROUGH} and with the link's own outages.", ["tie"])
    assert _said(link=(12.0, 1.0, 0.02), supply=BIG) == [counted]
    never = f"{THROUGH}. The link is taken as never failing, because "
    assert _said(link=(12.0, 1.0, None), supply=BIG) == [
        ("link_never_fails", never + "it has no outage data. Enter its outage data to "
         "count its failures.", ["tie"])]  # fmt: skip
    assert _said(link=(12.0, 0.0, None), supply=BIG) == [
        ("link_open", "“tie” has no capacity in any hour, so the grid behind it is not "
         "counted.", ["tie"])]  # fmt: skip
    assert _said(link=(12.0, 1.0, 0.02), supply=[(30.0, 0.04)]) == [
        counted,
        ("mc_differs", "The outages of the grid's own units are counted here, but not in "
         "the Monte Carlo run on this tab, so the two can differ.", []),
        ("ranking", "The failure modes are ranked with the grid's average surplus, so "
         "they need not add up to the total.", [])]  # fmt: skip
    assert _said() == [NO_LIMITS]


def test_a_grid_link_that_does_not_split_the_site_is_named():
    def unmarked(n):
        n.links.loc["tie", ["eh_role", "carrier"]] = ["", "AC"]

    # Known by its carrier alone, or marked and bypassed by a line.
    tie = dict(link=(12.0, 1.0, 0.02), supply=BIG)
    assert _said(**tie, change=unmarked) == [
        ("link_unmarked", "“tie” looks like the grid connection but is not marked as one, "
         f"{IN_FULL} If it is the grid connection, set its role to “Grid import”.", ["tie"]),
        NO_LIMITS]  # fmt: skip
    assert _said(**tie, grid_load=5.0, change=unmarked) == [NO_LIMITS]

    def bypassed(n):
        n.add("Line", "cable", bus0="grid", bus1="hub", s_nom=5.0, x=0.1)

    assert _said(**tie, change=bypassed) == [
        ("link_bypassed", "“tie” is marked as the grid connection, but it is not the only "
         f"way from the grid to the site, {IN_FULL} Check the other lines and links "
         "between the two.", ["tie"]),
        NO_LIMITS]  # fmt: skip


def test_a_second_grid_link_nobody_marked_is_named_beside_the_marked_one():
    def second(kind):
        def add(n):
            n.add("Bus", "other")
            n.add("Link", "tie2", bus0="other", bus1="hub", p_nom=5.0, carrier="AC")
            if kind != "nothing":
                n.add("Generator", "plant", bus="other", p_nom=500.0, carrier="supply")
            if kind == "demand":
                n.add("Load", "town", bus="other", p_set=1.0)

        return add

    tie = dict(link=(12.0, 1.0, 0.02), supply=BIG)
    warned, counted = _said(**tie, change=second("supply"))
    assert (warned[0], warned[2]) == ("link_unmarked", ["tie2"])
    # Not "only through": the other link's supply counts too.
    assert counted == (
        "link_counted", "The grid counts through “tie”, up to 12 MW and with the link's "
        "own outages.", ["tie"])  # fmt: skip
    for kind in ("nothing", "demand"):
        assert [s for s, _t, _n in _said(**tie, change=second(kind))] == [
            "link_counted"
        ]

    # A second way into the grid's own side is not a grid of its own.
    def beside(n):
        n.add("Bus", "plant")
        n.add("Generator", "far", bus="plant", p_nom=500.0, carrier="supply")
        n.add("Link", "out", bus0="plant", bus1="grid", p_nom=5.0, carrier="AC")

    assert [s for s, _t, _n in _said(**tie, change=beside)] == ["link_counted"]

    # Nor is that side the grid of a town it also feeds.
    def a_town(n):
        n.add("Bus", "town")
        n.add("Load", "homes", bus="town", p_set=1.0)
        n.add("Link", "out", bus0="grid", bus1="town", p_nom=5.0, carrier="AC")

    assert [s for s, _t, _n in _said(**tie, change=a_town)] == ["link_counted"]


def test_a_site_without_a_unit_of_its_own_gets_the_grids_figure():
    grid = [(30.0, 0.04), (25.0, 0.1)]
    link = (40.0, 1.0, None)
    out = _copt(_site([], link=link, supply=grid, grid_load=5.0))
    m, want = out["metrics"], _counted([], link, grid, 5.0)
    assert (m["lole_hours"], m["eue_mwh"], m["lolp_max"]) == pytest.approx(want)
    assert want[0] > 0 and out["per_mode"] == []


@pytest.mark.parametrize(
    "link, grid, grid_load, step, efficiency",
    [
        (*case, 1.0)
        for case in [
            (12.0, 30.0, 5.0, None),
            (12.5, 30.0, 5.0, 1.0),
            (12.0, 30.5, 5.0, 1.0),
            (12.0, 30.0, 5.25, 1.0),
            (256.0, 300.0, 5.0, 2.0),
        ]
    ]
    + [(20.0, 30.0, 5.0, 1.0, 0.5)],
)
def test_a_rounded_import_is_said(link, grid, grid_load, step, efficiency):
    def change(n):
        n.links["efficiency"] = efficiency

    said = _said(
        link=(link, 1.0, 0.02),
        supply=[(grid, 0.04)],
        grid_load=grid_load,
        change=change,
    )
    rounded = [t for s, t, _n in said if s == "import_rounded"]
    assert rounded == ([] if step is None else [
        f"The power from the grid is counted in whole steps of {step:g} MW, rounded "
        "down, so the shortfall can be too high."])  # fmt: skip


def test_the_study_says_the_same_beside_its_screening():
    """The rounding step too, which is known only after the exact total."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy import eh_stages

    n = _site(DIESELS, link=(12.5, 1.0, 0.02), supply=[(30.0, 0.04)], grid_load=5.0)
    study = eh_stages.freeze_fixed_plan(
        n, None, PyPSAService.get_lock(), overlay=ImportOverlaySpec()
    )
    said = study.copt_scope["statements"]
    assert "import_rounded" in [s["id"] for s in said]
    assert said == _copt(n)["scope"]["statements"]


@pytest.mark.parametrize("size, rounded", [(12.0, False), (12.5, True)])
def test_a_link_that_never_fails_is_rounded_too(size, rounded):
    said = _said(link=(size, 1.0, None), supply=[(30.0, 0.04)], grid_load=5.0)
    assert ("import_rounded" in [s for s, _t, _n in said]) is rounded


@pytest.mark.parametrize("more", [0, 1, 2])
@pytest.mark.parametrize("marked", [True, False])
def test_at_most_five_links_are_named(more, marked):
    def many(n):
        row = {k: n.links.at["tie", k] for k in ("bus0", "bus1", "p_nom")}
        for i in range(4 + more):
            n.add("Link", f"tie_{i}", eh_role="grid_import", **row)
        if not marked:
            n.links["eh_role"], n.links["carrier"] = "", "AC"

    kind = "link_never_fails" if marked else "link_unmarked"
    said = _said(link=(12.0, 1.0, None), supply=BIG, change=many)
    assert [s for s, _t, _n in said].count(kind) == 5
    rest = [t for s, t, _n in said if s == "link_more"]
    assert rest == {0: [], 1: ["And 1 more link."], 2: ["And 2 more links."]}[more]


@pytest.mark.parametrize("bus", ["hub", "grid"])
@pytest.mark.parametrize(
    "field, value", [("outage_rate_value", 1.5), ("outage_rate_basis", "nonsense")]
)
def test_a_bad_rate_on_either_side_of_the_link_is_a_422(bus, field, value):
    from fastapi import HTTPException

    import routers.results as R

    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=[(30.0, 0.04)])
    if field not in n.generators:
        n.generators[field] = ""
    n.generators.loc["engine_0" if bus == "hub" else "grid_0", field] = value
    PyPSAService.set_network(n)
    with pytest.raises(HTTPException) as err:
        R.get_copt()
    assert err.value.status_code == 422


def test_a_front_without_a_pack_reads_the_site_too(monkeypatch):
    import threading

    from services.adequacy import front, mc

    seen = []
    monkeypatch.setattr(
        mc, "mc_adequacy", lambda inputs, **kw: seen.append(inputs) or {}
    )
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=BIG)
    front._mc_point(n, None, threading.Lock(), None, 10, 1)
    assert [u.name for u in seen[0].units][-1] == "link:tie"


def test_the_link_has_its_own_row_and_is_ranked_once(monkeypatch):
    link = (12.0, 1.0, 0.02)
    n = _site(DIESELS, link=link, supply=BIG)
    row = next(r for r in _copt(n)["per_mode"] if r["name"] == "tie")
    assert (
        row["component_class"] == "Link" and row["mode_id"] == "link:tie:forced_outage"
    )
    never = _counted(DIESELS, (12.0, 1.0, 0.0), BIG)[1]
    assert row["delta_eue_mwh"] == pytest.approx(
        _counted(DIESELS, link, BIG)[1] - never
    )

    def rows(sweep, edited=False):
        monkeypatch.setattr(copt_endpoint, "_edited_since_sweep", lambda _s: edited)
        out = copt_endpoint.build_fmea_modes_payload(
            n, None, sweep_record=sweep, get_lock=PyPSAService.get_lock
        )
        return sorted((r["name"], r["failure_class"]) for r in out["per_mode"])

    engines = [(f"engine_{i}", "A") for i in range(3)]
    assert rows(None) == [*engines, ("tie", "A")]
    mode = {"name": "tie", "failure_class": "B", "mode_id": "link:tie:n-1"}
    sweep = {"status": "done", "rows": [{"failure_mode": mode, "delta_eue_mwh": 1.0}]}
    assert rows(sweep) == [*engines, ("tie", "B")]
    # An old or a stopped sweep does not take the row's place.
    both = [*engines, ("tie", "A"), ("tie", "B")]
    assert rows(sweep, edited=True) == rows(sweep, edited=None) == both
    assert rows({**sweep, "status": "aborted"}) == both
    # Only the link's own class A row goes: not a unit of the same name, nor a stress condition.
    mode["name"] = "engine_0"
    assert rows(sweep) == sorted([*engines, ("engine_0", "B"), ("tie", "A")])
    mode["name"] = "tie"
    other = {
        "name": "tie",
        "failure_class": "C",
        "component_class": "Link",
        "mode_id": "c",
    }
    sweep["rows"].append({"failure_mode": other, "delta_eue_mwh": 1.0})
    assert rows(sweep) == [*engines, ("tie", "B"), ("tie", "C")]
    sweep["rows"].pop()
    mode["name"] = "another"
    assert rows(sweep) == [("another", "B"), *engines, ("tie", "A")]


def test_nothing_on_the_site_can_fail():
    # Units with outage data only behind an open tie: no screening, where the
    # grid's units used to give one.
    supply = [(100.0, 0.05)]
    assert _copt(_site([(50.0, None)], link=(60.0, 0.0, None), supply=supply)) is None


def test_the_tab_reads_the_fleet_the_monte_carlo_draws():
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=BIG)
    scope, inputs, zonal = copt_endpoint.screened_scope(n, None)
    drawn = link_supply.sampled_fleet(n)
    assert inputs.units == drawn.units and zonal is None
    np.testing.assert_array_equal(inputs.residual, drawn.residual)


@pytest.mark.parametrize("tid", EH_TEMPLATES)
def test_the_tab_agrees_with_the_hub_study(tid):
    from models.energy_hub import ImportOverlaySpec
    from project_templates import eh_templates as T
    from services.adequacy import eh_stages

    n = T.BUILDERS[tid]()
    study = eh_stages.freeze_fixed_plan(
        n, None, PyPSAService.get_lock(), overlay=ImportOverlaySpec()
    )
    out = _copt(n)
    if not study.copt_rows:  # a plant that only sells has no load to lose
        assert out is None
        return
    for key in ("lole_hours", "eue_mwh", "lolp_max", "by_period"):
        assert _totals(out["metrics"])[key] == study.copt_metrics[key]
    assert [r["delta_eue_mwh"] for r in out["per_mode"]] == [
        r["delta_eue_mwh"] for r in study.copt_rows
    ]


def test_the_worksheet_says_what_a_studys_rows_count_too():
    counted = {
        "mode": "hub_side",
        "statements": [{"id": "storage", "text": "x", "names": []}],
    }
    mode = {"name": "tie", "mode_id": "link:tie:forced_outage", "failure_class": "A"}
    study = {"rows": [mode], "class_a": {"rows": [mode], "scope": counted}}

    def modes(payload):
        return copt_endpoint._study_fmea_modes(payload, 1.0, None)

    assert modes(study)["scope"] == counted
    # A study from before has no sentences to show.
    study["class_a"].pop("scope")
    assert modes(study)["per_mode"] and "scope" not in modes(study)
    study["class_a"] = None
    assert "scope" not in modes(study)


@pytest.mark.parametrize(
    "areas, listed, names",
    [
        (6, None, []),
        (7, "“tie6”", ["tie6"]),
        (8, "“tie6” and “tie7”", ["tie6", "tie7"]),
        (13, "“tie6”, “tie7”, “tie8”, “tie9”, “tie10” and 2 more",
         ["tie6", "tie7", "tie8", "tie9", "tie10"]),
    ],
)  # fmt: skip
def test_the_shared_outages_left_out_of_the_ranking_are_named(areas, listed, names):
    from types import SimpleNamespace as N

    from services.adequacy.eh_stages import MAX_SCREENED_CM_AREAS
    from services.adequacy.scope_statements import _left_out_events

    assert MAX_SCREENED_CM_AREAS == 6  # the sentence says "six"
    ties = [N(common_mode=(N(link=f"tie{i}", q=0.01),)) for i in range(areas)]
    quiet = [N(common_mode=())] * 3  # no shared outage: not one of the six
    said = _left_out_events(N(areas=[*quiet, *ties]))
    assert [(s["text"], s["names"]) for s in said] == ([] if listed is None else [(
        "The ranking covers the shared outages of six grid connections. Those of "
        f"{listed} are left out.", names)])  # fmt: skip


def test_the_sentence_on_the_tabs_monte_carlo_row_stays_on_the_tab():
    from services.adequacy.scope_statements import statement_texts

    said = [{"id": "storage", "text": "a"}, {"id": "mc_differs", "text": "b"}]
    assert statement_texts({"statements": said}) == ["a"]


def test_each_stage_says_how_many_years_it_stands_for():
    import pandas as pd

    n = _site(DIESELS)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots]))
    n.investment_periods = [2030, 2035]
    n.investment_period_weightings["years"] = [5.0, 10.0]
    n.loads_t.p_set["site"] = [*LOAD, *(1.2 * LOAD)]
    n.snapshot_weightings.loc[:, :] = 8760.0 / len(LOAD)
    m = _copt(n)["metrics"]
    stages = m["by_period"]
    assert [stages[p]["years"] for p in (2030, 2035)] == pytest.approx([5.0, 10.0])
    assert sum(s["years"] for s in stages.values()) == pytest.approx(m["horizon_years"])
    for key in ("lole_hours", "eue_mwh"):
        assert sum(s[key] for s in stages.values()) == pytest.approx(m[key])
    assert stages[2035]["lole_hours"] / 10 > stages[2030]["lole_hours"] / 5
    assert list(_copt(_site(DIESELS))["metrics"]["by_period"]) == ["ALL"]


def test_the_periods_keep_their_years_where_the_grids_units_can_fail():
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=[(30.0, 0.04)], grid_load=20.0)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots]))
    n.investment_periods = [2030, 2035]
    n.investment_period_weightings["years"] = [5.0, 10.0]
    n.loads_t.p_set["site"] = [*LOAD, *(1.2 * LOAD)]
    n.snapshot_weightings.loc[:, :] = 8760.0 / len(LOAD)
    out = _copt(n)
    assert out["scope"]["import_model"] == "zonal"
    stages = {str(k): v for k, v in out["metrics"]["by_period"].items()}
    assert [stages[p]["years"] for p in ("2030", "2035")] == pytest.approx([5.0, 10.0])
    assert stages["2035"]["lole_hours"] / 10 != stages["2030"]["lole_hours"] / 5


@pytest.mark.parametrize("town, hours, mwh", [(26.0, 175.2, 1051.2), (43.0, 8760.0, 132_801.6)])  # fmt: skip
def test_a_grid_without_outage_data_gives_no_more_than_it_has_left(town, hours, mwh):
    """The second pass's case. By hand: 24 MW of load, an engine of 8 MW out 2 % of the time, 44 MW behind the link.
    18 MW are left beside 26 MW: 6 MW short while the engine is out. 1 MW is left beside 43 MW: 15 MW short always,
    23 while it is out."""
    n = _site(
        [(8.0, 0.02)], link=(28.0, 1.0, None), supply=[(44.0, None)], grid_load=town
    )
    n.loads_t.p_set["site"] = 24.0
    n.snapshot_weightings.loc[:, :] = 8760.0 / len(LOAD)
    out = _copt(n)
    m = out["metrics"]
    assert (m["lole_hours"], m["eue_mwh"]) == pytest.approx((hours, mwh))
    said = {s["id"]: s["text"] for s in out["scope"]["statements"]}
    assert "no more than its generators have left" in said["grid_limited"]
    assert "counts the link at its full size" in said["mc_differs"]
    # With enough left it is the link's size that counts, and nothing is said.
    n.loads_t.p_set["town"] = 10.0
    n.loads["p_set"] = n.loads["p_set"].where(n.loads.index != "town", 10.0)
    out = _copt(n)
    assert out["metrics"]["lole_hours"] == 0.0
    assert "grid_limited" not in {s["id"] for s in out["scope"]["statements"]}


def test_what_the_grid_has_left_is_measured_behind_the_links_losses():
    # 11.5 MW left arrive as 10.35 MW, less than the 10.8 MW the link can bring.
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=[(40.0, None)], grid_load=28.5)
    n.links.loc["tie", "efficiency"] = 0.9
    out = _copt(n)
    assert "grid_limited" in {s["id"] for s in out["scope"]["statements"]}
    # Counted in steps of 1 MW: 10 MW, which are short in the same hours as 10.35.
    want = _counted(DIESELS, (10.0, 1.0, 0.02), BIG)[0]
    assert out["metrics"]["lole_hours"] == pytest.approx(want)


@pytest.mark.parametrize("supply", ["none", "slack"])
def test_a_grid_without_a_unit_to_count_brings_nothing(supply):
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=[(1.0, None)])
    if supply == "none":
        n.remove("Generator", "grid_0")
    else:
        n.generators.loc["grid_0", "carrier"] = "load_shedding"
    out = _copt(n)
    # E4-38 says why: nothing on the grid side can feed the Link.
    assert out["scope"]["import_model"] == "islanded"
    assert any(
        "no supply on the grid side" in r.get("shown", "") for r in out["assumptions"]
    )
    [said] = [s for s in out["scope"]["statements"] if s["id"] == "link_open"]
    assert said["text"].startswith("“tie” brings nothing: no supply on the grid side")
    assert out["metrics"]["lole_hours"] == pytest.approx(_counted(DIESELS)[0])


def test_left_out_feeders_are_named_with_their_hours():
    from services.adequacy.scope_statements import _feeders

    def pocket(*feeders, h=None, known="no"):
        return {
            "feeders": list(feeders),
            "buses": ["b"],
            "h_per_year": h,
            "known": known,
        }

    (said,) = _feeders(
        [
            pocket("t1", h=43.8, known="exact"),
            pocket("a", "b", h=0.25, known="at_most"),
            pocket("c"),
        ]
    )
    assert said["text"] == (
        "Outages of “t1” (43.8 h/yr), “a” and “b” at the same time (at most 0.25 h/yr) and “c” "
        "(hours not known here) are not counted here, although they feed loads that must "
        "stay on. The real shortfall is higher. The energy hub study cannot show the goal "
        "reached while some of these hours are not known."
    )
    assert said["names"] == ["t1", "a", "b", "c"]
    exact, limit = (
        pocket("e", h=2.0, known="exact"),
        pocket("l", h=2.0, known="at_most"),
    )
    for left_out, ends in [
        ([exact], "is higher. The energy hub study counts them."),
        ([limit], "can be higher. The energy hub study's verdict takes them into account."),
        ([exact, limit], "is higher. The energy hub study's verdict takes them into account."),
        ([pocket("c")], "can be higher. The energy hub study cannot show the goal reached while they are not known."),
        ([limit, pocket("c")], "can be higher. The energy hub study cannot show the goal reached while some of these hours are not known."),
    ]:  # fmt: skip
        assert _feeders(left_out)[0]["text"].endswith(f"The real shortfall {ends}")
    (many,) = _feeders([pocket(f"f{i}") for i in range(7)])
    assert "“f4” (hours not known here) and 2 more are not" in many["text"]
    (group,) = _feeders([pocket("a", "b")])
    assert group["text"].startswith(
        "Outages of “a” and “b” (hours not known here) are not counted here, although they"
    )
    assert _feeders([]) == []


def _fed_site(case="alone"):
    """A 50 MW unit at the hub and a load that must stay on behind feeder “f”."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8760, freq="h"))
    n.add("Bus", "hub", carrier="AC")
    n.add("Bus", "it", carrier="AC")
    n.add(
        "Generator",
        "g",
        bus="hub",
        p_nom=50.0,
        outage_rate_value=0.02,
        outage_rate_basis="FOR",
        mttr_hours=24.0,
    )
    n.add("Load", "it", bus="it", p_set=2.0)
    n.buses["eh_critical"] = [False, True]
    data = (
        {}
        if case == "no data"
        else dict(outage_rate_value=0.005, outage_rate_basis="FOR", mttr_hours=72.0)
    )
    far = "mid" if case == "chain" else "hub"
    if case == "chain":
        n.add("Bus", "mid", carrier="AC")
        n.add("Link", "f0", bus0="hub", bus1="mid", p_nom=9.0, carrier="AC", **data)
    n.add("Link", "f", bus0=far, bus1="it", p_nom=9.0, carrier="AC", **data)
    if case == "own units":
        n.add(
            "Generator",
            "backup",
            bus="it",
            p_nom=1.0,
            outage_rate_value=0.1,
            outage_rate_basis="FOR",
            mttr_hours=24.0,
        )
    n.buses["eh_critical"] = [b == "it" for b in n.buses.index]
    return n


@pytest.mark.parametrize(
    "case, known",
    [("alone", "exact"), ("own units", "at_most"), ("no data", "no"), ("chain", "no")],
)
def test_the_hours_of_a_left_out_feeder(case, known):
    (entry,) = _copt(_fed_site(case))["scope"]["left_out_feeders"]
    assert (entry["feeders"], entry["known"]) == (["f"], known)
    assert entry["h_per_year"] == (None if known == "no" else pytest.approx(43.8))


@pytest.mark.parametrize(
    "pocket, years, known, hours",
    [
        ({}, 2.0, "exact", 1.0),
        ({"sampled": True}, 2.0, "at_most", 1.0),
        ({"bound": True}, 2.0, "at_most", 1.0),
        ({"bound": True, "u": 0.0}, 2.0, "at_most", 0.0),
        ({"no_data": ["x"], "u": 0.0}, 2.0, "no", None),
        ({"no_data": ["x"], "load": [0.0, 0.0]}, 2.0, None, None),
        ({}, 0.0, "no", None),
        ({}, None, "no", None),
    ],
)
def test_what_is_known_of_a_left_out_feeder(pocket, years, known, hours):
    """20 h with load in two years, the feeder out for a tenth of them."""
    from types import SimpleNamespace

    from services.adequacy import critical_feeders as cf

    data = {"u": 0.1, "load": [3.0, 0.0], **pocket}
    p = cf.Pocket(["it"], ["f"], **{**data, "load": np.array(data["load"])})
    inputs = SimpleNamespace(nyears=years, weights=[20.0, 20.0])
    entries = cf.left_out_feeders([], [p], inputs)
    assert [(e["known"], e["h_per_year"]) for e in entries] == (
        []
        if known is None
        else [(known, hours if hours is None else pytest.approx(hours))]
    )


@pytest.mark.parametrize(
    "case, change",
    [
        ("alone", lambda n: n.links.__setitem__("outage_rate_value", 0.0)),
        ("alone", lambda n: n.loads.__setitem__("p_set", 0.0)),
        ("chain", lambda n: n.loads.__setitem__("p_set", 0.0)),
        ("chain", lambda n: n.loads.__setitem__("active", False)),
    ],
    ids=["never fails", "no load", "chain, no load", "chain, load switched off"],
)
def test_a_feeder_that_cuts_nothing_off_is_not_named(case, change):
    n = _fed_site(case)
    n.add("Load", "hub", bus="hub", p_set=1.0)
    n.loads["active"] = True
    change(n)
    n.loads.loc["hub", ["p_set", "active"]] = [1.0, True]
    scope = _copt(n)["scope"]
    assert scope["left_out_feeders"] == []
    assert "feeder_not_counted" not in {s["id"] for s in scope["statements"]}


def test_a_feeder_is_not_also_taken_for_the_grid_connection():
    from services.adequacy.scope_statements import _unmarked_grid_links

    n = _fed_site()
    assert _unmarked_grid_links(n, set()) == ["f"]  # by its carrier alone
    said = [s["id"] for s in _copt(n)["scope"]["statements"]]
    assert "feeder_not_counted" in said and "link_unmarked" not in said


def test_two_grid_links_are_neither_the_only_one():
    from types import SimpleNamespace

    from services.adequacy.scope_statements import scope_statements

    def links(*models):
        rows = [
            SimpleNamespace(
                name=f"i{k}", cap_mw_max=5.0, model=m, source="asset", reason=None
            )
            for k, m in enumerate(models)
        ]
        scope = SimpleNamespace(mode="hub_side", import_links=[r.name for r in rows], link_models=rows, site_assumed=None)  # fmt: skip
        n = _site(DIESELS)
        said = scope_statements(n, scope, None)
        return [s["text"] for s in said if s["id"] == "link_counted"]

    both = links("sampled_unit", "sampled_unit")
    assert len(both) == 2 and not any("only" in t for t in both)
    (one,) = links("sampled_unit", "islanded")
    assert "counts only through “i0”" in one


def test_the_report_says_how_many_more_links_a_warning_is_about():
    from services.adequacy.scope_statements import warning_texts

    said = [
        {"id": "link_unmarked", "text": "a"},
        {"id": "link_more", "text": "And 2 more links."},
        {"id": "link_counted", "text": "b"},
        {"id": "link_more", "text": "And 1 more link."},
    ]
    assert warning_texts({"statements": said}) == ["a", "And 2 more links."]
    assert warning_texts(None) == []


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_microgrid"])
def test_a_feeder_that_only_the_study_counts_is_named(tid):
    """The data centre's transformer, without a spare, is out 0.0283 x 3,311 = 93.7 h a year in the bad case of its
    failure data; its UPS may carry some of them, which nothing simulates."""
    from project_templates import eh_templates as T

    n = T.BUILDERS[tid]()
    feeder = {"eh_datacenter": "site_transformer", "eh_microgrid": "hospital_feeder"}
    scope = _copt(n)["scope"]
    first, (left_out,) = scope["statements"][0], scope["left_out_feeders"]
    assert (first["id"], first["names"]) == ("feeder_not_counted", [feeder[tid]])
    known, at_most, is_, study = {
        "eh_datacenter": ("at_most", "at most ", "can be", "'s verdict takes them into account"),
        "eh_microgrid": ("exact", "", "is", " counts them"),
    }[tid]  # fmt: skip
    assert left_out["known"] == known
    assert first["text"] == (
        f"Outages of “{feeder[tid]}” ({at_most}{left_out['h_per_year']:.3g} h/yr) are not counted "
        f"here, although it feeds loads that must stay on. The real shortfall {is_} higher. "
        f"The energy hub study{study}."
    )
    if tid == "eh_datacenter":
        assert left_out["h_per_year"] == pytest.approx(0.0283 * 3311)
    assert _copt(T.BUILDERS["eh_h2_hub"]())["scope"]["left_out_feeders"] == []


def test_no_goal_is_called_met_beside_the_screening():
    """GK A2: 0.53 h/yr is under a goal of 1 h/yr, the transformer's hours are not."""
    from project_templates import eh_templates as T

    payload = _copt(T.BUILDERS["eh_datacenter"]())
    assert not [
        k for k in _keys(payload) if "goal" in k or "verdict" in k or "target" in k
    ]


def _keys(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield str(k)
            yield from _keys(v)
    elif isinstance(x, list):
        for v in x:
            yield from _keys(v)


def test_the_report_says_the_feeder_warning_beside_the_figure():
    from project_templates import eh_templates as T

    from services.adequacy.study_report import _sections

    payload = _copt(T.BUILDERS["eh_datacenter"]())
    rows = {r["id"]: r for r in _sections(lambda k: payload if k == "copt" else None)}
    assert rows["copt"]["caveat"].startswith(
        "Outages of “site_transformer” (at most 93.7 h/yr) are"
    )
    assert "screening only" in rows["copt"]["caveat"]
    hub = _copt(T.BUILDERS["eh_h2_hub"]())
    rows = {r["id"]: r for r in _sections(lambda k: hub if k == "copt" else None)}
    assert rows["copt"]["caveat"].startswith("screening only")


def test_five_feeders_are_all_named():
    from services.adequacy.scope_statements import _feeders

    pocket = {"buses": ["b"], "h_per_year": None, "known": "no"}
    said = str(_feeders([{**pocket, "feeders": [f"f{i}"]} for i in range(5)]))
    assert "“f4”" in said and " more" not in said


def test_the_report_says_once_what_the_screening_counts():
    from services.adequacy.study_report import _disclosures

    said = [
        {"id": i, "text": t} for i, t in [("link_counted", "A."), ("storage", "B.")]
    ]
    ok = {"id": "copt", "status": "ok", "payload": {"scope": {"statements": said}}}

    def lines(**row):
        out = _disclosures([{**ok, **row}])
        return [t for t in out if t.startswith("COPT screening: ")]

    assert lines() == ["COPT screening: A."]
    assert lines(status="no_data") == []
    assert lines(payload={}) == []


def test_only_an_import_link_between_supply_and_the_site_looks_like_the_grid():
    from services.adequacy.scope_statements import _unmarked_grid_links

    n = pypsa.Network()
    for bus in ("site", "grid", "farm", "spare", "yard"):
        n.add("Bus", bus)
    n.add("Load", "l", bus="site", p_set=1.0)
    for bus in ("grid", "farm", "yard"):
        n.add("Generator", f"g_{bus}", bus=bus, p_nom=5.0)
    n.add("Link", "in", bus0="grid", bus1="site", carrier="AC", p_nom=1.0)
    n.add("Link", "cable", bus0="farm", bus1="site", carrier="H2", p_nom=1.0)
    # From a side with supply to a side with neither supply nor demand.
    n.add("Link", "aside", bus0="yard", bus1="spare", carrier="AC", p_nom=1.0)
    n.add("Link", "aside2", bus0="spare", bus1="yard", carrier="AC", p_nom=1.0)
    assert _unmarked_grid_links(n, set()) == ["in"]
    n.links.loc["in", ["bus0", "bus1"]] = ["site", "grid"]
    assert _unmarked_grid_links(n, set()) == ["in"]
    assert _unmarked_grid_links(n, {"in"}) == []


def test_no_sentence_has_a_semicolon():
    """The assistant's card may not carry one (``test_aa36_card_text``)."""
    import ast
    import inspect

    from services.adequacy import scope_statements

    tree = ast.parse(inspect.getsource(scope_statements))
    docs = {ast.get_docstring(x, clean=False) for x in ast.walk(tree)
            if isinstance(x, (ast.Module, ast.FunctionDef))}  # fmt: skip
    texts = [x.value for x in ast.walk(tree)
             if isinstance(x, ast.Constant) and isinstance(x.value, str)]  # fmt: skip
    assert [t for t in texts if ";" in t and t not in docs] == []


def test_exactly_five_names_need_no_count():
    from services.adequacy.scope_statements import quoted

    assert quoted(list("abcde")) == "“a”, “b”, “c”, “d” and “e”"
    assert quoted(list("abcdef")).endswith("“e” and 1 more")
    assert quoted(["a"]) == "“a”"


@pytest.mark.parametrize("grid, said", [(None, False), ([], True), (["u"], True)])
def test_the_run_differs_where_the_grid_is_counted_on_its_own(grid, said):
    from types import SimpleNamespace as N

    from services.adequacy.link_supply import loop_scope
    from services.adequacy.scope_statements import scope_statements, statement_texts

    n = _site([(10.0, 0.1)])
    area = N(grid=None if grid is None else N(units=grid), common_mode=[])
    ids = [s["id"] for s in scope_statements(n, loop_scope(n), N(areas=[area]))]
    assert ("mc_differs" in ids) is said
    assert statement_texts(None) == []


@pytest.mark.parametrize("mw, rounded", [(12.0, None), (12.5, 1.0)])
def test_a_grid_without_limits_of_its_own_gives_the_links_figure(mw, rounded):
    import dataclasses

    from services.adequacy.mc_zonal import exact_import_metrics

    link = (mw, 1.0, 0.02)
    _, _, zonal = copt_endpoint.screened_scope(
        _site(DIESELS, link=link, supply=[(500.0, 0.01)]), None
    )
    firm = tuple(dataclasses.replace(a, grid=None) for a in zonal.areas)
    out = exact_import_metrics(dataclasses.replace(zonal, areas=firm))
    assert out["rounded_mw"] == rounded
    if rounded is None:
        want = _counted(DIESELS, link, BIG)[0]
        assert out["lole_hours"] == pytest.approx(want, rel=1e-6)
