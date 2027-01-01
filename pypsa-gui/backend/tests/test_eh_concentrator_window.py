"""template-e2e 09 (b) / 12 (a): the staged concentrator's default horizon is one chronological window
per period (owner decision TE0912-HORIZON-1; GK A (40) W1–W5, B1–B5).

The window: 1,030 consecutive hours from cycle 12 (hour 6,048, day 252) of the template's year, two
vessels at the year's own rate (8,760 h / 17 vessels), weighted to the year. The full year stays a
builder option and builds exactly today's network."""

from __future__ import annotations

import filecmp
import hashlib
import re
import importlib.util
import pathlib

import numpy as np
import pandas as pd
import pytest

from project_templates import eh_templates as T
from services.solver import process_uc as PU
from services.validation_service import _check_inventory_cadence

TID = "eh_concentrator_staged"
TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "project_templates"
#: `_digests` of the year build on master cf9580c4, before the window (B2).
# Recomputed when the profiles were rounded right after exp/sin/cos (eh_concentrator._profiles): the
# 9-decimal round moves a few 1e-6 roundings of the price and PV series.
YEAR_DIGESTS = {
    "buses": "3d8f7f9c792ba281",
    "generators": "7f10456b17c682ef",
    "generators_t.marginal_cost": "331ae761530585d3",
    "generators_t.p_max_pu": "03f89151b1ad4672",
    "links": "422465a1702d78aa",
    "links_t.eh_energization_mw": "ca4f4baa4e630d8e",
    "links_t.p_max_pu": "357798eefd4133eb",
    "loads": "31250284156d177b",
    "loads_t.p_set": "e1a02d75ca27fe8e",
    "stores": "6ee02fcbd78c693c",
    "storage_units": "dc82ee8bda81efd7",
    "carriers": "e0a2f2fc30a01d97",
    "snapshot_weightings": "149dffc35cdcce44",
}


def _module():
    """The concentrator module ``eh_templates`` registered (loaded by file path)."""
    return T.BUILDERS[TID].__globals__["build_eh_concentrator_staged"].__globals__


def _hash(df: pd.DataFrame) -> str:
    """Floats rounded to 1e-6, so a last-bit difference between CPUs does not count as a change."""
    df = df.copy()
    num = df.select_dtypes("number").columns
    df[num] = df[num].round(6)
    return hashlib.sha256(
        ",".join(map(str, df.columns)).encode()
        + pd.util.hash_pandas_object(df.astype(str), index=True).values.tobytes()
    ).hexdigest()[:16]


def _ports(links: pd.DataFrame) -> pd.DataFrame:
    """Links with ports 2+ as the LP reads them. PyPSA keeps the Link defaults in one table per process and
    appends a port there once any network adds one, so a build after another test's multi-port Link
    carries extra ``busN`` / ``efficiencyN`` / ``pN`` columns, and ``efficiencyN`` of a Link with no
    ``busN`` reads NaN or 1.0 by that order. Columns of a port no Link uses are dropped, and
    ``efficiencyN`` is blanked where ``busN`` is empty."""
    links = links.copy()
    for c in list(links.columns):
        m = re.fullmatch(r"bus(\d+)", c)
        if not (m and int(m.group(1)) >= 2):
            continue
        k, empty = m.group(1), links[c].fillna("") == ""
        if empty.all():
            links = links.drop(
                columns=[
                    x for x in (c, f"efficiency{k}", f"p{k}") if x in links.columns
                ]
            )
        elif f"efficiency{k}" in links.columns:
            links.loc[empty, f"efficiency{k}"] = np.nan
    return links


def _digests(n) -> dict[str, str]:
    """One digest per table of the network's static and time-varying data, weightings included, so a
    mismatch names the table. Link ports 2+ as the LP reads them (``_ports``)."""
    out = {}
    for name in (
        "buses",
        "generators",
        "links",
        "loads",
        "stores",
        "storage_units",
        "carriers",
    ):
        df = getattr(n, name).sort_index(axis=1)
        if (
            name == "links"
        ):  # ports 2+ with no bus: not in the LP, and their columns are process-wide
            df = _ports(df)
        out[name] = _hash(df)
        for attr, ts in sorted(getattr(n, name + "_t").items()):
            if not ts.empty:
                out[f"{name}_t.{attr}"] = _hash(ts.sort_index(axis=1))
    out["snapshot_weightings"] = _hash(n.snapshot_weightings)
    return out


@pytest.fixture(scope="module")
def window():
    return T.BUILDERS[TID]()


@pytest.fixture(scope="module")
def year():
    C = _module()
    return C["build_eh_concentrator_staged"](T, time_base="year")


def test_the_default_is_one_window_per_period(window):
    C = _module()
    assert (C["WINDOW_START_H"], C["WINDOW_HOURS"]) == (12 * C["SHIP_CYCLE_H"], 1030)
    sns = window.snapshots
    assert len(sns) == 3 * 1030
    for y in C["YEARS"]:
        ts = pd.DatetimeIndex(sns[sns.get_level_values(0) == y].get_level_values(1))
        assert ts[0] == C["year_index"]()[6048]  # the cycle boundary, day 252
        assert (
            ts[1:] - ts[:-1] == pd.Timedelta(hours=1)
        ).all()  # chronological, hourly


def test_the_window_is_weighted_to_the_year_and_stores_count_hours(window):
    w = window.snapshot_weightings
    per_period = w.groupby(level=0).sum()
    assert np.allclose(per_period["objective"], 8760.0)
    assert np.allclose(per_period["generators"], 8760.0)
    assert np.allclose(w["stores"], 1.0)


def test_the_window_carries_its_marker_and_passes_the_cadence_check(window):
    assert window.meta.get("time_base") == "window"
    assert PU.is_window_base(window) and not PU.is_year_base(window)
    assert _check_inventory_cadence(window) == []


def test_the_window_holds_two_vessels_at_the_years_rate(window):
    C = _module()
    ship = window.loads_t.p_set["shipments"]
    first = ship.xs(C["YEARS"][0], level=0).to_numpy() > 0
    starts = np.flatnonzero(first & ~np.r_[False, first[:-1]])
    assert len(starts) == 2
    # 8,760 / 1,030 × 2 = 17.0 vessels a year, as the year's 17.
    assert 8760 / len(first) * len(starts) == pytest.approx(C["VESSELS"], rel=0.01)


def test_the_year_option_builds_todays_network(year):
    assert "time_base" not in year.meta
    assert PU.is_year_base(year)
    from tests._outage_data_before import with_former_outage_data
    from tests.test_energy_hub_template_staged import (
        _without_technology,
        at_the_nominal_rate,
    )

    # DC 21 M1: without the `eh_technology` label, today's digests; REAL-RATE-1: with the batteries at 7 %.
    # OUTAGE-DATA-1: with the failure data it had then.
    # Integrated design, issue 28: the mills' start method is the only other value changed since, "dol" to "vfd".
    n = at_the_nominal_rate(_without_technology(with_former_outage_data(year)).copy())
    mills = list(_module()["MILLS"])
    assert set(n.links.loc[mills, "start_method"]) == {"vfd"}
    n.links.loc[mills, "start_method"] = "dol"
    assert _digests(n) == YEAR_DIGESTS


def test_the_window_has_no_weighted_start_cost(window):
    """W2: the process units start and stop at no cost, so the weighting cannot misstate one."""
    assert PU.weighted_start_cost_units(window) == []
    units = window.links.loc[window.links.committable.astype(bool)]
    assert len(units) and (units[["start_up_cost", "shut_down_cost"]] == 0).all().all()


def test_the_check_samples_two_weeks_inside_each_window(window):
    C = _module()
    for y in C["YEARS"]:
        wins = PU._windows(window, y)
        assert [h for h, _ in wins] == [173, 688]
        assert all(len(s) == PU.CHECK_WINDOW for _, s in wins)
    assert "2 sampled weeks per period" in PU.plain_note(window)


def test_the_template_recommends_six_calculation_steps():
    assert T.TEMPLATE_META[TID]["budget_solves"] == 6


def test_only_the_concentrators_sidecars_differ_from_a_fresh_write(tmp_path):
    """B1: every template's sidecars on disk equal a fresh `write_sidecars`."""
    spec = importlib.util.spec_from_file_location(
        "_eh_templates_b1", TEMPLATES / "eh_templates.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for tid in mod.TEMPLATE_META:
        out = tmp_path / tid
        out.mkdir()
        mod.write_sidecars(out, tid)
        for f in sorted(p for p in out.rglob("*") if p.is_file()):
            rel = f.relative_to(out)
            assert filecmp.cmp(f, TEMPLATES / tid / rel, shallow=False), f"{tid}/{rel}"


def test_the_window_pins_its_start_length_and_weightings(window):
    """GK A (41) A3: hour 6,048, 1,030 consecutive hourly snapshots a period, objective and generators
    weighted 8,760 / 1,030 each, stores 1, every period summing to 8,760; the marker names the same window."""
    assert window.meta["window"] == {"start_hour": 6048, "hours": 1030}
    w = window.snapshot_weightings
    assert np.allclose(w["objective"], 8760.0 / 1030) and np.allclose(
        w["generators"], 8760.0 / 1030
    )
    assert np.allclose(w["stores"], 1.0)
    for y, per in w.groupby(level=0):
        assert len(per) == 1030 and per["objective"].sum() == pytest.approx(8760.0), y


def test_the_check_weeks_lie_inside_the_window(window):
    """GK A (41) A4: both check weeks start and end inside the period's 1,030 hours."""
    for y in _module()["YEARS"]:
        for first, sns in PU._windows(window, y):
            assert 0 <= first and first + PU.CHECK_WINDOW <= 1030
            assert len(sns) == PU.CHECK_WINDOW


def test_a_binary_violation_in_the_second_week_alone_is_flagged(window):
    """GK A (40) W3, A (41) A4: a binary solve 5 % dearer only in the week at hour 688 flags that week and
    the check; the week at hour 173 stays within the threshold."""
    from services.solver_service import SolverConfig

    second = {
        int(window.snapshots.get_loc(s[0]))
        for y in _module()["YEARS"]
        for f, s in PU._windows(window, y)
        if f == 688
    }

    def solve(m, sns, multi, cfg, opts, kw):
        binary = bool(
            m.links.committable.astype(bool).any()
        )  # the LP reference relaxes the units
        dear = binary and int(window.snapshots.get_loc(sns[0])) in second
        return "ok", "optimal", 105.0 if dear else 100.0

    n = window.copy()
    n.links_t.p0 = pd.DataFrame(
        0.0, index=n.snapshots, columns=n.links.index
    )  # a plan: every unit off
    out = PU.binary_check(n, SolverConfig(process_uc="relaxed"), solve=solve)
    rows = [r for r in out["periods"] if r["status"] == "ok"]
    assert len(rows) == 6 and out["flagged"]
    assert [r["flagged"] for r in rows] == [False, True] * 3


def _second_week_solve(window, result):
    """A stub solve: the binary solve of each period's week at hour 688 returns ``result``; the rest 100."""
    second = {
        int(window.snapshots.get_loc(s[0]))
        for y in _module()["YEARS"]
        for f, s in PU._windows(window, y)
        if f == 688
    }

    def solve(m, sns, multi, cfg, opts, kw):
        binary = bool(m.links.committable.astype(bool).any())
        if binary and int(window.snapshots.get_loc(sns[0])) in second:
            return result
        return "ok", "optimal", 100.0

    n = window.copy()
    n.links_t.p0 = pd.DataFrame(0.0, index=n.snapshots, columns=n.links.index)
    return n, solve


def test_the_windows_check_text_says_two_sampled_weeks(window):
    """GK A (41) N1(b): on the window the message and the ledger's method each say 2 sampled weeks, not
    the year's 4."""
    from services.solver_service import SolverConfig

    n, solve = _second_week_solve(window, ("ok", "optimal", 100.0))
    out = PU.binary_check(n, SolverConfig(process_uc="relaxed"), solve=solve)
    assert out["status"] == "ok" and not out["flagged"]
    assert "2 sampled weeks per period" in out["message"]
    method = next(r["value"] for r in out["ledger"] if r["item"] == "method")
    assert "2 sampled weeks per period" in method
    assert "4 sampled weeks" not in out["message"] + method


def test_an_unverified_window_week_is_named_by_its_week(window):
    """GK A (41) N1(b): a week that cannot be verified is named by its week, not only its period."""
    from services.solver_service import SolverConfig

    n, solve = _second_week_solve(window, ("warning", "infeasible", None))
    out = PU.binary_check(n, SolverConfig(process_uc="relaxed"), solve=solve)
    assert out["status"] == "unverified"
    bad = [r for r in out["periods"] if r["status"] != "ok"]
    assert len(bad) == 3 and all(r["window"] for r in bad)
    for r in bad:
        assert f"{r['window']}: " in out["message"]
    assert "2 sampled weeks per period" in out["message"]


def test_the_windows_phase_line_says_two_sampled_weeks(window):
    """GK A (41) N1(b): the plan's phase line on the window, pinned in a fast test."""
    from services.solver_service import SolverConfig

    note = PU.planning_uc_note(window, SolverConfig(process_uc="relaxed"))
    assert note.startswith(
        "Process units: plan solved as LP; unit commitment checked in 2 sampled weeks"
    )


def test_the_default_window_notes_that_the_envelope_is_in_the_year_build():
    """GK A (41) A1, A2: the default window holds no envelope hour, so the note names the year build and
    cites the window from the network's marker."""
    C = _module()
    n = C["build_eh_concentrator_staged"](T, years=(C["NON_FIRM_YEAR"],))
    assert C["non_firm_envelope_hours"](n) == 0
    assert C["envelope_window_note"](n) == (
        "2027 non-firm envelope: no event in the default window (hours 6,048–7,077); modelled only in the "
        "year build."
    )
    meta = T.template_meta(TID)
    assert [
        r["value"]
        for r in meta["ledger"]
        if r["item"] == "non-firm envelope in the window"
    ] == [C["envelope_window_note"](n)]
    n.meta["window"] = {
        "start_hour": 100,
        "hours": 1030,
    }  # the marker, not the constants
    assert "(hours 100–1,129)" in C["envelope_window_note"](n)


def test_an_envelope_event_in_the_window_drops_the_note_and_reaches_the_lp(monkeypatch):
    """GK A (41) A1: with an event moved into the window, no note, and the LP caps the import at 15 MW in
    those 150 hours."""
    C = _module()
    monkeypatch.setitem(C, "ENVELOPE_EVENTS", ((6100, 150),))
    n = C["build_eh_concentrator_staged"](T, years=(C["NON_FIRM_YEAR"],))
    assert C["non_firm_envelope_hours"](n) == 150
    assert C["envelope_window_note"](n) is None
    meta = T.template_meta(TID)
    assert not [
        r for r in meta["ledger"] if r["item"] == "non-firm envelope in the window"
    ]
    m = n.optimize.create_model(
        multi_investment_periods=True, include_objective_constant=False
    )
    rhs = m.constraints["Link-fix-p-upper"].rhs.sel(name="grid_import").to_series()
    assert (rhs.round(6) == 15.0).sum() == 150 and (
        rhs.round(6) == 25.0
    ).sum() == 1030 - 150


def test_the_year_build_has_no_envelope_note(year):
    assert _module()["envelope_window_note"](year) is None


def test_a_year_build_with_no_envelope_hour_has_no_window_to_cite(year):
    """The note needs the window marker as well as a zero count: a year with no envelope hour writes none."""
    n = year.copy()
    n.links_t.p_max_pu["grid_import"] = 1.0
    C = _module()
    assert C["non_firm_envelope_hours"](n) == 0
    assert C["envelope_window_note"](n) is None


def test_a_window_shorter_than_two_check_weeks_checks_its_start(window):
    """Two weeks are sampled only when the window holds both; a shorter one is checked from its start."""
    assert PU._check_starts(window, 2 * PU.CHECK_WINDOW) == [0, PU.CHECK_WINDOW]
    assert PU._check_starts(window, 2 * PU.CHECK_WINDOW - 1) == [0]
    assert PU._check_starts(window, PU.CHECK_WINDOW) == [0]
