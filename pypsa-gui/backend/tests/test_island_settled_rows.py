# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""How far the frequency settles after a loss without the grid (integrated design issue 49): a unit gives at most its
room and at most its droop gain times the deviation the steady limits allow. Droop 2 % at 50 Hz: a gain of 1 MW per Hz
per MW of rating."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from gridspine.static.frequency import _settled_hz

from services.solver import island as isl
from services.solver.island import (
    IslandRefusal,
    binding_rows,
    island_extra_functionality,
)
from tests.test_island_rows import _BESS, _a, _genset, _hub, _seamless, _units

TOL = 1e-4
FORMER = {**_BESS, "droop_pct": _a(2.0)}


def _former(droop=2.0):
    return {**_BESS, "droop_pct": _a(droop)}


def _site(*, pv=20.0, load=20.0, charge=5.0, mw=10.0, gensets=(), more=()):
    """Two equal hours: a battery of ``mw`` that charges at ``charge`` (below 0: gives), PV worth more than the grid's power,
    and a load that takes it. ``more``: ``[(battery, MW, charge)]``."""
    n = _hub(load=load, hours=2, gensets=gensets)
    n.add("Generator", "pv", bus="site", p_nom=pv, marginal_cost=0.0)
    n.held = {}
    for name, size, at in [("bess", mw, charge), *more]:
        if name not in n.storage_units.index:
            n.add("StorageUnit", name, bus="site", p_nom_extendable=True, max_hours=4.0)
        n.storage_units.loc[name, ["p_nom_min", "p_nom_max"]] = size
        n.storage_units.loc[
            name, ["cyclic_state_of_charge", "state_of_charge_initial"]
        ] = [False, 2.0 * size]
        n.held[name] = at
    return n


def _rows(n, island, **kw):
    """The island rows, with each battery of ``_site`` at its given charge."""

    def held(net, _):
        for s, at in getattr(n, "held", {}).items():
            given, taken = (
                net.model.variables[f"StorageUnit-{x}"].sel(name=s)
                for x in ("p_dispatch", "p_store")
            )
            net.model.add_constraints(taken - given == at, name=f"held-{s}")

    return island_extra_functionality(island, user_fn=held, **kw)


def _settings(former=FORMER, *, qss=1.0, more=None, gensets=None, **kw):
    """The site's units; the load comes on in blocks of 1 MW, so that a loss is the larger step."""
    units = _units(
        bess=dict(former),
        gensets=gensets,
        pv={"kind": "pv", "control": "gfl_pq", "pf_rated": _a(0.95)},
        extra={s: dict(spec) for s, spec in (more or {}).items()},
    )
    return _seamless(units, qss=qss, blocks=[1.0], **kw)


def _solve(n, island, **kw):
    status, cond = n.optimize(
        solver_name="highs", extra_functionality=_rows(n, island, **kw)
    )
    assert (status, cond) == ("ok", "optimal")
    return n


def _pv(n) -> float:
    return float(n.generators_t.p["pv"].iloc[0])


def _limits(island, **steady):
    island["requirements"]["frequency_limits"]["steady_island"]["values"].update(steady)
    return island


# ── the loss of the PV ──────────────────────────────────────────────────────
#
# The import stands in for what the PV does not give, and its loss is a step too. The load of each case is set so that
# this step stays below what the units hold.


@pytest.mark.parametrize(
    "droop, band, most",
    [(2.0, 1.0, 10.0), (4.0, 1.0, 5.0), (2.0, 0.5, 5.0), (0.5, 1.0, 15.0)],
)
def test_the_pv_that_may_be_lost_is_what_the_battery_gives_within_the_band(
    droop, band, most
):
    """10 MW that charge at 5 have 15 MW of room, and gain 10 MW per Hz at 2 %."""
    n = _solve(
        _site(pv=20.0, load=most - 5.0 + 1.0), _settings(_former(droop), qss=band)
    )
    assert _pv(n) == pytest.approx(most, abs=TOL)


def test_the_sites_losses_come_off_what_may_be_lost():
    island = _settings()
    island["requirements"]["values"]["island_loss_mw"] = 0.4
    assert _pv(_solve(_site(load=6.0), island)) == pytest.approx(9.6, abs=TOL)


def test_each_battery_stops_at_its_own_limit():
    """One gives 8 of its 10 MW, one takes 8: 2 + 10 MW. The rooms alone make 20, and so do the gains."""
    n = _site(load=13.0, charge=-8.0, more=[("other", 10.0, 8.0)])
    island = _settings(more={"other": FORMER})
    assert _pv(_solve(n, island)) == pytest.approx(12.0, abs=TOL)


@pytest.mark.parametrize(
    "name, tighter",
    [("f_min_hz", {"f_min_hz": 49.4}), ("qss_band_hz", {"qss_band_hz": 0.6})],
)
def test_the_tighter_of_the_band_and_the_lowest_frequency_counts(name, tighter):
    island = _limits(_settings(), **tighter)
    assert _pv(_solve(_site(load=2.0), island)) == pytest.approx(6.0, abs=TOL)
    # ... unless its two values leave nothing to judge it by.
    n = _solve(
        _site(load=6.0 if name == "f_min_hz" else 11.0),
        {**island, "two_values": {name: [1.0, 2.0]}},
    )
    assert n._island_facts["two_values"] == [name]
    assert _pv(n) == pytest.approx(
        {"f_min_hz": 10.0, "qss_band_hz": 15.0}[name], abs=TOL
    )


def test_without_one_limit_left_only_the_room_counts():
    n = _solve(
        _site(load=11.0),
        {**_settings(), "two_values": {"qss_band_hz": [1, 2], "f_min_hz": [1, 2]}},
    )
    assert _pv(n) == pytest.approx(15.0, abs=TOL)
    assert (
        "Island-droop-up-bess" not in n.model.constraints
        and "Island-droop-down-bess" in n.model.constraints
    )


# ── the loss of a battery, and of the grid ──────────────────────────────────


def _outcome(n, island, **kw) -> str:
    return n.optimize(solver_name="highs", extra_functionality=_rows(n, island, **kw))[
        1
    ]


@pytest.mark.parametrize(
    "charge, load, row",
    [(-6.0, 7.0, "Island-n1-up-bess"), (6.0, 1.0, "Island-n1-down-bess")],
)
def test_a_battery_that_trips_leaves_the_gain_of_the_others(charge, load, row):
    """``bess`` runs at 6 MW. ``other`` has room for 10 MW both ways, and gives 5 or 10 within the band."""
    for droop, outcome in ((4.0, "infeasible"), (2.0, "optimal")):
        n = _site(pv=0.0, load=load, charge=charge, more=[("other", 10.0, 0.0)])
        assert _outcome(n, _settings(more={"other": _former(droop)})) == outcome
        assert row in n.model.constraints


@pytest.mark.parametrize("load, outcome", [(11.9, "optimal"), (12.1, "infeasible")])
def test_the_loss_of_the_grid_settles_the_same_way(load, outcome):
    """The import equals the load: ``bess`` can give 2 MW more, ``other`` its 10 within the band."""
    n = _site(pv=0.0, load=load, charge=-8.0, more=[("other", 10.0, 8.0)])
    assert _outcome(n, _settings(more={"other": FORMER}), event_rows=False) == outcome


@pytest.mark.parametrize(
    "gensets, k", [((("g", 4.0),), 0), ((("g", 4.0), ("h", 4.0)), 1)]
)
def test_a_genset_that_joined_gives_at_most_its_rating(gensets, k):
    """The battery gives 5 of its 10 MW. A droop of 0.5 % would give 16 MW within the band, of a rating of 4 MW."""
    island = _settings(
        _former(4.0),
        k=k,
        gensets={name: _genset(droop_pct=_a(0.5)) for name, _ in gensets},
    )
    n = _solve(
        _site(pv=0.0, load=10.0, charge=0.0, gensets=gensets), island, event_rows=False
    )
    # 9 MW of the load may be imported; a genset, dearer, has to run for the rest.
    assert n.generators_t.p[[name for name, _ in gensets]].sum(
        axis=1
    ).to_numpy() == pytest.approx([1.0, 1.0], abs=TOL)


@pytest.mark.parametrize(
    "genset, gives",
    [
        ({"droop_pct": _a(8.0)}, 1.0),  # 4 / (8 % x 50) MW per Hz
        ({"droop_pct": _a(2.0)}, 2.0),  # its load step, 50 %
        ({"droop_pct": _a(8.0), "governor": "isochronous"}, 2.0),  # its load step
    ],
)
def test_a_running_genset_adds_its_step_or_its_gain(genset, gives):
    island = _settings(
        gensets={"g": _genset(p_min_pu=_a(0.3), spinning=True, **genset)}
    )
    n = _solve(_site(load=6.0 + gives + 1.2, gensets=[("g", 4.0)]), island)
    assert float(n.generators_t.p["g"].iloc[0]) == pytest.approx(1.2, abs=TOL)
    assert _pv(n) == pytest.approx(10.0 + gives, abs=TOL)


# ── against the frequency check ─────────────────────────────────────────────


def _unit(mw, charge, droop=2.0):
    return SimpleNamespace(
        model="bess",
        isochronous=False,
        hi=mw,
        p0=-charge,
        k=lambda f0: mw / (droop / 100.0 * f0),
    )


@pytest.mark.parametrize(
    "batteries",
    [[(10.0, 5.0)], [(10.0, -8.0), (10.0, 8.0)]],
    ids=["free", "one_at_its_limit"],
)
def test_the_check_settles_where_the_row_says(batteries):
    more = [("other", *x) for x in batteries[1:]]
    n = _site(load=13.0 if more else 6.0, charge=batteries[0][1], more=more)
    _solve(n, _settings(more={name: FORMER for name, *_ in more}))
    assert _settled_hz([_unit(*x) for x in batteries], _pv(n), 50.0) == pytest.approx(
        -1.0, abs=0.01
    )


# ── where there are no such rows ────────────────────────────────────────────


def test_a_site_that_bridges_with_its_ups_only_has_none():
    island = _seamless(
        _units(gensets={"g": _genset()}),
        scenarios=("ups_bridged",),
        blocks=[1.0],
        qss=1.0,
    )
    n = _solve(_hub(load=5.0, gensets=[("g", 10.0)]), island)
    assert not [
        x
        for x in (*n.model.constraints, *n.model.variables)
        if x.startswith(("Island-settled", "Island-droop"))
    ]
    assert "settled_rule" not in n._island_facts


# ── what it says ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "steady, text",
    [
        (
            {"f_min_hz": 50.0},
            "the lowest frequency allowed in the steady island is 50 Hz, and the site runs at 50 Hz",
        ),
        (
            {"f_max_hz": 49.0},
            "the highest frequency allowed in the steady island is 49 Hz, and the site runs at 50 Hz",
        ),
    ],
)
def test_limits_for_another_frequency_are_refused(steady, text):
    with pytest.raises(IslandRefusal, match=text) as exc:
        _solve(_site(), _limits(_settings(), **steady))
    assert not isinstance(exc.value, isl.CannotHold)


def test_a_given_step_that_fixed_sizes_cannot_settle_is_refused_by_name():
    n = _hub(load=5.0, hours=2)
    n.storage_units.loc["bess", ["p_nom", "p_nom_extendable"]] = [10.0, False]
    with pytest.raises(isl.CannotHold, match="Island-qss-up: short by 2"):
        _solve(
            n, _settings(_former(4.0)), check=True, delta_p_plus=7.0, event_rows=False
        )


@pytest.mark.parametrize(
    "droop, load, by_droop", [(2.0, 6.0, True), (0.5, 11.0, False)]
)
def test_the_limits_that_bind_name_the_droop_and_never_the_helper_row(
    droop, load, by_droop
):
    """At 0.5 % the battery's room limits the PV instead: the row of the loss says that alone."""
    n = _site(load=load)
    n.optimize(
        solver_name="highs",
        extra_functionality=_rows(n, _settings(_former(droop))),
        assign_all_duals=True,
    )
    rows = {r["row"] for r in binding_rows(n)}
    assert "Island-e5-up" in rows and ("Island-droop-up-bess" in rows) is by_droop
    assert not [r for r in rows if r.startswith("Island-settled")]


def test_a_plan_short_of_droop_is_not_told_to_buy_power():
    """A 10 MW load on an idle battery of 10 MW that gives 5 within the band."""
    n = _hub(load=10.0, hours=2)
    n.storage_units.loc["bess", ["p_nom_max", "p_min_pu"]] = [10.0, 0.0]
    n.optimize(
        solver_name="highs",
        extra_functionality=island_extra_functionality(
            _seamless(_units(bess=_former(4.0)), qss=1.0)
        ),
    )
    (short,) = isl.island_shortfalls(n._island_facts)
    assert short["reach_mw"] == pytest.approx(5.0) and short["band_hz"] == 1.0
    text = isl.shortfall_line(short)
    assert (
        "pick up at most 5.00 MW while the frequency stays within 1 Hz of its nominal value"
        in text
    )
    assert (
        "Lower the “Frequency droop” of a grid-forming battery" in text
        and "commit or add a generator" not in text
    )


# ── what it was solved with, and what was stored before ─────────────────────


def _project(folder, **steady):
    """The settings of ``test_campus_island_service`` with a steady island of 1 Hz, and a campus file that holds the
    same limits, or ``steady`` instead."""
    import yaml

    from services.adequacy.island_config import SIDECAR_NAME
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR
    from tests.test_campus_island_service import _config

    settings = _config()
    limits = settings["requirements"]["frequency_limits"]
    limits["steady_island"].update(
        qss_band_hz=_a(1.0), f_min_hz=_a(47.5), f_max_hz=_a(51.5)
    )
    (folder / SIDECAR_NAME).write_text(json.dumps(settings))
    held = json.loads(json.dumps(settings["requirements"]))
    held["frequency_limits"]["steady_island"].update(
        {k: _a(v) for k, v in steady.items()}
    )
    (folder / SUBDIR).mkdir(exist_ok=True)
    (folder / SUBDIR / CAMPUS_FILE).write_text(
        yaml.safe_dump({"campus": {"f_hz": 50, "island": held}})
    )
    return folder


def _loaded(folder):
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    return isl.with_campus(load_island_config(folder / SIDECAR_NAME), folder)


def test_a_limit_the_campus_file_holds_differently_is_an_input_of_the_solve(tmp_path):
    from services.adequacy.front_runner import study_basis
    from services.results.baseline import _island_sidecar
    from services.solver_service import SolverConfig

    def inputs():
        return (
            isl.fingerprint_part(SolverConfig(island_constraints=True), tmp_path),
            study_basis(tmp_path),
            _island_sidecar(tmp_path),
        )

    assert _loaded(_project(tmp_path))["two_values"] == {}
    same = inputs()
    assert "two_values" not in str(same)
    assert _loaded(_project(tmp_path, qss_band_hz=0.2))["two_values"] == {
        "qss_band_hz": [1.0, 0.2]
    }
    other = inputs()
    assert all(a != b for a, b in zip(same, other, strict=True))
    _project(tmp_path)
    assert inputs() == same


#: Who may ask for the site's frequency alone: what records an input, or reads the frequency itself, not a limit.
F_HZ_ALONE = {
    ("services/adequacy/front_runner.py", "study_basis"),
    ("services/results/baseline.py", "_island_sidecar"),
    ("services/campus_electrical_service.py", "_read_stated_f_hz"),
    ("services/campus_electrical_service.py", "_write_campus"),
    ("services/campus_electrical_service.py", "_write_island_tables"),
    ("services/campus_island_cuts.py", "get_cuts"),
    ("services/run_gates.py", "_dc_gridcode_frequency"),
}


def test_every_solve_and_check_gets_the_limits_with_the_frequency():
    """Settings with the frequency alone would hold a plan to a limit that has two values: ``with_campus`` gives both."""
    import ast
    import pathlib

    root = pathlib.Path(isl.__file__).parents[2]
    found = set()
    for path in sorted((root / "services").rglob("*.py")):
        if path == pathlib.Path(isl.__file__):
            continue
        for fn in ast.parse(path.read_text()).body:
            if any(
                isinstance(x, ast.Call)
                and "campus_f_hz"
                in (getattr(x.func, "id", ""), getattr(x.func, "attr", ""))
                for x in ast.walk(fn)
            ):
                found.add(
                    (path.relative_to(root).as_posix(), getattr(fn, "name", None))
                )
    assert found == F_HZ_ALONE


def test_a_plan_from_before_is_out_of_date_where_the_limits_reach_it(monkeypatch):
    from services.solver.solve_rules import RULES
    from services.solver_service import SolverConfig

    _, touches = RULES["settled_frequency"]
    n = _site()
    for scenarios, on, reached in (
        (("seamless",), True, True),
        (("seamless",), False, False),
        (("ups_bridged",), True, False),
    ):
        island = _settings()
        island["requirements"]["scenarios"] = list(scenarios)
        monkeypatch.setattr(isl, "_settings_of", lambda _, island=island: island)
        assert touches(n, SolverConfig(island_constraints=on)) is reached


def test_a_stored_study_and_a_stored_check_from_before_are_not_read():
    from services import run_actions
    from tests.test_run_action_island_survival import _out

    n = _solve(_site(load=6.0), _settings())
    now = {
        "status": "ok",
        "condition": "optimal",
        "facts": {**n._island_facts, "missing": {}},
    }
    assert "before the island limits" not in (isl.not_checked_reason(now) or "")
    before = {
        **now,
        "facts": {k: v for k, v in now["facts"].items() if k != "settled_rule"},
    }
    assert (
        "stored before the island limits kept the frequency in range"
        in isl.not_checked_reason(before)
    )
    stored = {
        **{k: v for k, v in _out().items() if k in run_actions.MG_RESULT},
        "kind": run_actions.MG_KIND,
        "settings_digest": "0" * 64,
        "network_revision": 1,
        "skipped": [],
    }
    assert run_actions.mg_shape_ok(
        {**stored, "version": 3}
    ) and not run_actions.mg_shape_ok({**stored, "version": 2})
