"""E4-10: a maintenance window on a week that stands for the year falls on its dates in that week repeated over the year."""

import threading
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from services.adequacy import maintenance as M
from services.adequacy import mc, rare_groups, rare_outages
from services.adequacy import ram_inputs as R
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import (
    BatchStopped,
    MCInputs,
    StorageSpec,
    mc_adequacy,
    simulate,
)

WEEK_W = 8760.0 / 168.0


def _unit(name, mw=10.0, q=0.05, mttr=50.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def _inputs(hours=168, weight=WEEK_W, load=10.0, units=None, periods=None):
    return MCInputs(
        units=tuple(units or (_unit("a"), _unit("b"))),
        residual=np.full(hours, load),
        weights=np.full(hours, float(weight)),
        periods=periods or (("ALL", 0, hours),),
        nyears=hours * weight / 8760.0,
    )


def _snaps(hours=168, start="2030-01-01", freq="h"):
    return pd.date_range(start, periods=hours, freq=freq)


def _windows(*rows):
    return R.parse_windows(
        [{"component": c, "start_h": s, "end_h": e} for c, s, e in rows]
    )


def _apply(inputs, windows, snapshots=None):
    snapshots = _snaps(len(inputs.residual)) if snapshots is None else snapshots
    return R.apply_windows_to_fleet(inputs, windows, snapshots)


def _refused(inputs, windows, snapshots=None) -> M.MaintenanceError:
    with pytest.raises(M.MaintenanceError) as e:
        _apply(inputs, windows, snapshots)
    return e.value


# ── the table of the finding: 2 x 10 MW, 5 % outage, 10 MW load ─────────


@pytest.mark.parametrize("window, right", [((4000, 4336), 37.9), ((0, 168), 29.9)])
@pytest.mark.parametrize("axis", ["week", "year"])
def test_a_window_counts_the_same_on_the_week_and_on_the_year(axis, window, right):
    inputs = _inputs() if axis == "week" else _inputs(8760, 1.0)
    got, _ = _apply(inputs, _windows(("a", *window)))
    draws = 60000 if axis == "week" else 3000
    lole, eue = simulate(got, draws=draws, seed=3)
    half = 3.0 * lole.std(ddof=1) / np.sqrt(draws)
    assert half < 3.5
    assert lole.mean() == pytest.approx(right, abs=half + 0.05)
    # Every short hour lacks the whole 10 MW.
    assert eue == pytest.approx(10.0 * lole)


# ── the states and their shares ─────────────────────────────────────────


def _runs(got):
    """``{((unit, hours out), ...): share in hours of the year}``"""
    return {
        tuple((i, int(m.sum())) for i, m in out): share * 8760
        for share, out in got.planned_states
    }


def test_the_week_is_repeated_and_each_different_copy_is_a_run():
    # The year has 52 weeks and a day. "a" is out in hours 100 to 268: 68 h of
    # the first copy, 100 h of the second; "b" in 40 h of the second.
    got, block = _apply(_inputs(), _windows(("a", 100, 268), ("b", 200, 240)))
    assert got.planned_out == ()
    assert _runs(got) == pytest.approx(
        {(): 8760 - 2 * 168, ((0, 68),): 168, ((0, 100), (1, 40)): 168}
    )
    second = dict(got.planned_states[-1][1] or got.planned_states[1][1])
    assert np.flatnonzero(second[1]).tolist() == list(range(32, 72))
    assert block["runs"] == 3
    assert block["summary"].startswith("2 of 2 maintenance windows modelled")
    assert "repeated over the year" in block["summary"]


def test_equal_copies_are_one_run_and_the_last_one_ends_with_the_year():
    # Four whole weeks from a Tuesday; then the year's last 30 hours, of
    # which 6 are in copy 52 and 24 in the last one.
    got, _ = _apply(_inputs(), _windows(("a", 168, 168 * 5)))
    assert _runs(got) == pytest.approx({(): 8760 - 4 * 168, ((0, 168),): 4 * 168})
    got, _ = _apply(_inputs(), _windows(("a", 8730, 8760)))
    assert _runs(got) == pytest.approx(
        {(): 8760 - 2 * 168, ((0, 6),): 168, ((0, 24),): 168}
    )


def test_the_copies_keep_the_weeks_own_dates():
    # The week starts on 11 January, hour 240: a window in its third day hits
    # that day, and one in the hours before it hits the end of a copy.
    snaps = _snaps(start="2030-01-11")
    got, _ = _apply(_inputs(), _windows(("a", 290, 300)), snaps)
    out = dict(got.planned_states[1][1])[0]
    assert np.flatnonzero(out).tolist() == list(range(50, 60))
    got, _ = _apply(_inputs(), _windows(("a", 230, 240)), snaps)
    out = dict(got.planned_states[1][1])[0]
    assert np.flatnonzero(out).tolist() == list(range(158, 168))


def _exact(load, windows, *, storage=(), units=None, hours=168, weight=WEEK_W):
    inputs = replace(
        _inputs(hours, weight, units=units or [_unit("a", q=0.0)]),
        residual=np.resize(np.asarray(load, float), hours),
        storage=storage,
    )
    if windows:
        inputs, _ = _apply(inputs, _windows(*windows))
    lole, eue = simulate(inputs, draws=2, seed=0)
    assert np.ptp(lole) == 0.0
    return lole[0], eue[0]


DAY = [10.0 if 8 <= h < 20 else 0.0 for h in range(24)]
BESS = StorageSpec(
    name="bess", p_nom_mw=10.0, e_nom_mwh=100.0, eff_store=1.0, eff_dispatch=1.0
)


@pytest.mark.parametrize("axis", [(168, WEEK_W), (8760, 1.0)])
@pytest.mark.parametrize(
    "load, window, storage, hours",
    [
        # Load by day only: a window by day and one by night.
        (DAY, ("a", 176, 181), (), 5.0),
        (DAY, ("a", 188, 200), (), 0.0),
        # 100 MWh carry 5 MW for 20 hours.
        ([5.0], ("a", 200, 210), (BESS,), 0.0),
        ([5.0], ("a", 200, 230), (BESS,), 10.0),
        (DAY, ("a", 1008, 1344), (), 168.0),
    ],
)
def test_a_window_costs_what_it_costs_on_the_full_year(
    axis, load, window, storage, hours
):
    assert _exact(
        load, [window], storage=storage, hours=axis[0], weight=axis[1]
    ) == pytest.approx((hours, hours * max(load)))


@pytest.mark.parametrize("axis, hours", [((168, WEEK_W), 20.0), ((8760, 1.0), 20.0)])
def test_a_window_into_the_next_repeat_costs_what_it_costs_on_the_year(axis, hours):
    # E4-35: 8 h in one copy and 32 h in the next, on one filling of storage.
    got = _exact(
        [5.0], [("a", 160, 200)], storage=(BESS,), hours=axis[0], weight=axis[1]
    )
    assert got[0] == pytest.approx(hours)


@pytest.mark.parametrize("axis", [(168, WEEK_W), (8760, 1.0)])
@pytest.mark.parametrize(
    "windows, hours",
    [
        # 90 MWh used, 70 back by the next one in the next copy: 80 MWh
        # carry 8 of its 10 hours.
        ((("a", 100, 110), ("a", 180, 190)), 2.0),
        # Over three copies: 11 of the 344 hours on 100 MWh.
        ((("a", 1000, 1344),), 333.0),
    ],
)
def test_storage_enters_a_copy_as_the_windows_before_left_it(axis, windows, hours):
    got = _exact([9.0], windows, storage=(BESS,), hours=axis[0], weight=axis[1])
    assert got[0] == pytest.approx(hours)


def test_the_battery_runs_on_the_steps_of_each_copy():
    """5 MW, 100 MWh: 20 of the 30 h of the window, also in steps of 3 h."""
    inputs = replace(
        _inputs(56, 3 * WEEK_W, load=5.0, units=[_unit("a", q=0.0)]),
        storage=(BESS,),
        step_h=np.full(56, 3.0),
    )
    got, _ = _apply(inputs, _windows(("a", 99, 129)), _snaps(56, freq="3h"))
    lole, eue = simulate(got, draws=2, seed=0)
    assert len(got.planned_states) == 2 and lole == pytest.approx([10.0, 10.0])
    assert eue == pytest.approx([50.0, 50.0])


def test_a_rare_outage_during_the_window_is_on_the_upper_end(monkeypatch):
    """Unit "a" never fails but is out 336 h; "b" fails 1e-4 of the time, so 0.0336 h
    a year. 200 draws see none of it."""
    units = [_unit("a", q=1e-12), _unit("b", q=1e-4, mttr=100.0)]
    got, _ = _apply(_inputs(units=units), _windows(("a", 4000, 4336)))

    def run(inputs, _areas, draws):
        return mc_adequacy(inputs, draws=draws, max_draws=draws, seed=1)

    # With draws of its own the outage gives its 336 h x 1e-4.
    own = run(got, (), 2_000)
    assert own["lole_hours"] == pytest.approx(336 * 1e-4, rel=0.1)
    assert own["lole_ci"][0] <= 336 * 1e-4 <= own["lole_ci"][1]
    monkeypatch.setattr(rare_groups, "rare_chains", lambda *_a, **_k: ())
    base = run(got, (), 200)
    assert base["lole_ci"] == (0.0, 0.0)
    upper = rare_outages.with_rare_outages(base, got, run)["lole_ci"][1]
    assert 336 * 1e-4 < upper < 1.5 * 336 * 1e-4


def test_a_stop_ends_the_copies_too():
    got, _ = _apply(_inputs(), _windows(("a", 100, 268)))
    stop = threading.Event()
    stop.set()
    with pytest.raises(BatchStopped):
        mc._simulate_blocks(got, draws=2, seed=0, stop_event=stop)


def test_a_unit_out_all_year_is_the_study_without_it():
    units = [_unit("a", q=0.0), _unit("b", mw=4.0, q=0.0)]
    got = _exact([10.0], [("a", 0, 8760)], units=units)
    assert got == pytest.approx(_exact([10.0], [], units=units[1:]))
    assert got == pytest.approx((8760.0, 6.0 * 8760.0))


def test_a_run_without_windows_below_zero_takes_the_cut_off_copy_back():
    # 53 copies touch the year, 1.6 % more than it has: the run without
    # windows has that share below 0. 8 of 10 MW with the unit, 4 without.
    units = [_unit("a", mw=4.0, q=0.0), _unit("b", mw=4.0, q=0.0)]
    inputs, _ = _apply(_inputs(units=units), _windows(("a", 0, 8760)))
    share, out = inputs.planned_states[0]
    assert out == () and share == pytest.approx(1 - 53 * 168 / 8760)
    got = _exact([10.0], [("a", 0, 8760)], units=units)
    assert got == pytest.approx((8760.0, 6.0 * 8760.0))


def test_the_states_are_mixed_draw_by_draw_on_the_same_outages():
    one = _inputs()
    got, _ = _apply(one, _windows(("a", 0, 840)))  # five whole weeks
    allout = np.ones(168, bool)
    seed = np.random.SeedSequence(5).spawn(1)[0]

    def run(i):
        # Fresh each time: a SeedSequence counts the streams it gave out.
        return simulate(i, draws=400, seed=np.random.SeedSequence(5).spawn(1)[0])

    none, out = run(one), run(replace(one, planned_out=((0, allout),)))
    mixed = simulate(got, draws=400, seed=seed)
    for m, a, b in zip(mixed, none, out):
        assert m == pytest.approx(a + 840 / 8760 * (b - a))


def test_a_unit_under_maintenance_still_uses_its_random_numbers():
    """Its own chain and everyone else's are those of the run without windows."""
    units = [_unit("a"), _unit("b"), _unit("c", mw=7.0)]
    plain = mc.sample_capacity(units, 168, 50, 9)
    out = mc.sample_capacity(units, 168, 50, 9, planned_out=((0, np.ones(168, bool)),))
    alone = mc.sample_capacity(units, 168, 50, 9, exclude=frozenset({1, 2}))
    assert np.array_equal(plain - alone, out)


def test_the_interval_is_the_one_of_the_mixed_draws():
    got, _ = _apply(_inputs(), _windows(("a", 0, 876)))
    res = mc_adequacy(got, draws=300, max_draws=300, seed=1)
    lole, _ = simulate(got, draws=300, seed=np.random.SeedSequence(1).spawn(1)[0])
    sem = lole.std(ddof=1) / np.sqrt(300)
    assert res["lole_hours"] == pytest.approx(lole.mean())
    assert res["lole_ci"][1] - res["lole_ci"][0] == pytest.approx(
        2 * 1.96 * sem, rel=0.02
    )


def test_too_many_different_copies_are_refused():
    # Each window another hour of another week; a unit takes twelve.
    rows = [("abcd"[i // 12], i * 169, i * 169 + 1) for i in range(40)]
    units = [_unit(x) for x in "abcd"]
    got, block = _apply(_inputs(units=units), _windows(*rows[:39]))
    assert block["runs"] == len(got.planned_states) == 40
    err = _refused(_inputs(units=units), _windows(*rows))
    assert err.kind == "mw_too_many_states"
    assert str(err).startswith("The study can't run with these windows: they make 41 ")


# ── which axis is a calendar ────────────────────────────────────────────


def test_a_three_hour_year_is_placed_on_its_dates():
    """Each weight is the time to the next step, so nothing stands for more."""
    inputs = _inputs(2920, 3.0)
    got, block = _apply(inputs, _windows(("a", 99, 201)), _snaps(2920, freq="3h"))
    assert got.planned_states == ()
    ((i, mask),) = got.planned_out
    assert i == 0 and np.flatnonzero(mask).tolist() == list(range(33, 67))
    assert block["summary"] == f"1 of 1 maintenance windows modelled{R.WHOLE_STEPS}"


def test_a_window_inside_a_long_step_takes_the_whole_step():
    got, _ = _apply(
        _inputs(2920, 3.0), _windows(("a", 100, 101)), _snaps(2920, freq="3h")
    )
    assert np.flatnonzero(got.planned_out[0][1]).tolist() == [33]


@pytest.mark.parametrize("step", [1, 3])
def test_a_leap_year_without_29_february_is_on_its_dates(step):
    """The app's own data drops the leap day; the year is still a full one."""
    snaps = pd.date_range("2028-01-01", "2028-12-31 23:00", freq=f"{step}h")
    snaps = snaps[~((snaps.month == 2) & (snaps.day == 29))]
    n = 8760 // step
    got, _ = _apply(
        _inputs(n, step), _windows(("a", 1392, 1440), ("a", 1440, 1464)), snaps
    )
    ((_, mask),) = got.planned_out
    # Hours 1392 to 1464 of the 365-day year: 28 February, 1 and 2 March.
    assert sorted({t.strftime("%m-%d") for t in snaps[mask]}) == [
        "02-28",
        "03-01",
        "03-02",
    ]
    assert mask.sum() * step == 72


def test_a_year_whose_last_step_is_cut_short_is_on_its_dates():
    inputs = _inputs(1252, 7.0)
    inputs.weights[-1] = 3.0  # 1251 x 7 h + 3 h
    got, _ = _apply(inputs, _windows(("a", 0, 7)), _snaps(1252, freq="7h"))
    assert got.planned_states == ()
    assert np.flatnonzero(got.planned_out[0][1]).tolist() == [0]


def test_a_long_step_that_a_window_touches_is_out_on_the_week_too():
    got, block = _apply(
        _inputs(56, 3 * WEEK_W), _windows(("a", 100, 101)), _snaps(56, freq="3h")
    )
    out = dict(got.planned_states[1][1])[0]
    assert np.flatnonzero(out).tolist() == [33]
    # One of the year's weeks of 168 h, not of 56.
    assert [x for x, _ in got.planned_states] == pytest.approx(
        [1 - 168 / 8760, 168 / 8760]
    )
    assert block["summary"].endswith(R.WHOLE_STEPS)


@pytest.mark.parametrize("hours", [8736, 8784])
def test_a_full_year_with_scaled_weights_keeps_its_dates(hours):
    inputs = _inputs(hours, 8760.0 / hours)
    start = "2028-01-01" if hours == 8784 else "2030-01-01"
    got, _ = _apply(inputs, _windows(("a", 100, 120)), _snaps(hours, start))
    assert got.planned_states == ()
    assert np.flatnonzero(got.planned_out[0][1]).tolist() == list(range(100, 120))


def test_a_window_on_an_element_the_study_does_not_sample():
    # On the week: named, and no run of its own.
    windows = _windows(("a", 0, 20), ("bess", 0, 900))
    got, block = R.apply_windows_to_fleet(_inputs(), windows, _snaps(), {"bess"})
    assert block["runs"] == 2 and block["not_in_fleet"] == ["bess"]
    assert block["summary"].startswith("1 of 2 maintenance windows modelled. The")
    assert block["summary"].endswith(R.NOT_IN_FLEET_WINDOWS)
    # Alone it changes nothing, and nothing is said of shares.
    windows = _windows(("bess", 0, 900))
    got, block = R.apply_windows_to_fleet(_inputs(), windows, _snaps(), {"bess"})
    assert got.planned_states == () and "repeated" not in block["summary"]


def test_no_step_is_said_to_be_out_where_no_window_falls():
    _, block = _apply(
        _inputs(56, 3.0), _windows(("a", 4000, 4100)), _snaps(56, freq="3h")
    )
    assert block["summary"].startswith("0 of 1") and "in full" not in block["summary"]


def test_a_last_step_that_stands_for_more_than_a_step_is_not_dated():
    inputs = _inputs(168, 1.0)
    inputs.weights[-1] = 8760.0 - 167.0
    got, _ = _apply(inputs, _windows(("a", 0, 20)))
    assert got.planned_states


def test_a_study_of_other_hours_than_the_networks_is_refused():
    err = _refused(_inputs(168), _windows(("a", 0, 5)), _snaps(100))
    assert "do not match" in str(err)


def test_snapshots_without_dates_are_refused():
    err = _refused(_inputs(168), _windows(("a", 0, 5)), pd.RangeIndex(168))
    assert "no dates" in str(err)


def test_a_window_outside_the_modelled_hours_is_not_called_modelled():
    """A week that stands for itself: a window in July is not in January."""
    got, block = _apply(_inputs(weight=1.0), _windows(("a", 4000, 4336), ("b", 0, 5)))
    assert [(i, int(m.sum())) for i, m in got.planned_out] == [(0, 0), (1, 5)]
    assert block["summary"].startswith("1 of 2 maintenance windows modelled")
    assert block["summary"].endswith("modelled. 1 is outside the modelled hours")


def _staged(hours, freq="h", starts=("2030-01-01", "2035-01-01")):
    return pd.MultiIndex.from_arrays(
        [
            np.repeat([2030, 2035], hours),
            np.concatenate([_snaps(hours, s, freq) for s in starts]),
        ]
    )


@pytest.mark.parametrize("weight", [1.0, WEEK_W])
def test_each_stage_is_its_own_stretch(weight):
    periods = ((2030, 0, 168), (2035, 168, 336))
    inputs = _inputs(336, weight, periods=periods)
    got, _ = _apply(inputs, _windows(("a", 0, 24)), _staged(168))
    if weight == 1.0:
        hit = np.flatnonzero(got.planned_out[0][1]).tolist()
        assert hit == [*range(24), *range(168, 192)]
    else:
        assert _runs(got) == pytest.approx({(): 8592, ((0, 48),): 168})
        hit = np.flatnonzero(got.planned_states[1][1][0][1]).tolist()
        assert hit == [*range(24), *range(168, 192)]


def test_a_stage_on_dates_beside_a_weighted_one_keeps_its_dates():
    periods = ((2030, 0, 168), (2035, 168, 336))
    inputs = _inputs(336, 1.0, periods=periods)
    inputs.weights[168:] = WEEK_W
    got, _ = _apply(inputs, _windows(("a", 0, 24)), _staged(168))
    for _, out in got.planned_states:
        masks = dict(out)
        assert np.flatnonzero(masks[0][:168]).tolist() == list(range(24))
    late = [dict(out)[0][168:].sum() for _, out in got.planned_states]
    assert sorted(late) == [0, 24]


def test_several_weeks_in_one_stage_are_refused():
    snaps = _snaps(168).append(_snaps(168, "2030-07-01"))
    err = _refused(_inputs(336, WEEK_W / 2), _windows(("a", 0, 24)), snaps)
    assert err.kind == "mw_horizon_not_hourly"
    assert "several stretches" in str(err)


def test_a_single_snapshot_standing_for_the_year_is_weighted():
    got, _ = _apply(_inputs(1, 8760.0), _windows(("a", 0, 876)), _snaps(1))
    assert [s for s, _ in got.planned_states] == pytest.approx([0.9, 0.1])


# ── firm capacity ───────────────────────────────────────────────────────


@pytest.fixture
def project(client, install_network, tmp_path, monkeypatch):
    """The data centre template with one saved window, on its week or on its year."""
    import json

    import routers.results as rr
    from services.adequacy import mc_loop_runner as runner
    from project_templates import eh_templates as T
    from tests.test_adequacy_maintenance_store import VOLL

    install_network(T.BUILDERS["eh_datacenter"]())
    cfg = client.get("/api/simulation/solver_config").json()
    cfg.update(voll=VOLL)
    assert client.put("/api/simulation/solver_config", json=cfg).status_code == 200
    monkeypatch.setattr(rr, "_ram_project_dir", lambda: tmp_path)
    real = runner._maintenance
    monkeypatch.setattr(
        runner,
        "_maintenance",
        lambda n, i, _dir, basis, **kw: real(n, i, tmp_path, basis or {}, **kw),
    )

    def save(*rows):
        got = client.put(
            "/api/results/fmeca/maintenance",
            json={
                "expected_version": 0,
                "windows": [
                    {"component": c, "start_h": s, "end_h": e} for c, s, e in rows
                ],
            },
        )
        assert got.status_code == 200, json.dumps(got.json())

    return save


@pytest.mark.parametrize(
    "ask",
    [
        {"elcc_portfolio": True},
        {"elcc_assets": [{"kind": "generator", "name": "genset_1"}]},
    ],
)
def test_firm_credit_on_a_weighted_week_with_windows_is_refused(client, project, ask):
    project(("genset_1", 0, 876))
    got = client.post("/api/results/mc", json={"draws": 20, **ask})
    assert got.status_code == 422, got.text
    detail = got.json()["detail"]
    assert detail["error_kind"] == "mw_capacity_credit_needs_full_year"
    assert "Model a full year" in detail["message"]


def test_firm_credit_with_windows_on_dates_is_not_refused(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from services.adequacy import mc_loop_runner as runner

    stored = SimpleNamespace(windows=_windows(("a", 0, 20)), digest="d")
    monkeypatch.setattr(R, "load_windows", lambda _dir: stored)
    monkeypatch.setattr(runner, "_diagram_names", lambda n: set())
    n = SimpleNamespace(snapshots=_snaps(8760))
    got, *_ = runner._maintenance(
        n, _inputs(8760, 1.0), tmp_path, {}, capacity_credit=True
    )
    assert got.planned_out and not got.planned_states


def test_a_feeders_outages_are_counted_once_over_the_combinations():
    pocket = mc.PocketSpec(name="it", feeders=(("f", 0.1, 10.0),), load=np.ones(168))
    plain = replace(_inputs(), pockets=(pocket,))
    mixed, _ = _apply(plain, _windows(("a", 0, 840), ("b", 2050, 2100)))
    assert len(mixed.planned_states) == 3
    kw = dict(draws=100, max_draws=100, seed=0)
    want = mc_adequacy(plain, **kw)["pocket_cut_cells_drawn"]
    assert want["it"] > 0
    assert mc_adequacy(mixed, **kw)["pocket_cut_cells_drawn"] == want


def test_the_editor_says_how_often_the_simulation_runs_and_the_run_does(
    client, project
):
    import time

    assert "simulation_note" not in client.get("/api/results/fmeca/maintenance").json()
    project(("genset_1", 144, 312), ("genset_2", 1010, 1020))
    note = client.get("/api/results/fmeca/maintenance").json()["simulation_note"]
    assert "up to 3 times" in note
    assert "Storage can add runs" in note  # it has a battery
    got = client.post("/api/results/mc", json={"draws": 20})
    assert got.status_code in (200, 202), got.text
    deadline = time.time() + 120.0
    while client.get("/api/results/mc").json().get("status") == "running":
        assert time.time() < deadline
        time.sleep(0.05)
    result = client.get("/api/results/mc").json()["result"]
    assert result["maintenance"]["runs"] == 3
    assert "repeated over the year" in result["maintenance"]["summary"]


@pytest.mark.parametrize(
    "windows, weight, freq, said",
    [
        ((), WEEK_W, "h", None),
        ((("a", 0, 5),), 1.0, "h", None),
        ((("battery", 0, 5),), WEEK_W, "h", None),
        ((("a", 0, 8736),), WEEK_W, "h", "up to 2 times,"),
        ((("a", 0, 5),), 3.0, "3h", None),
        (tuple(("a", i * 168, i * 168 + 5) for i in range(3)), WEEK_W, "h", "up to 2"),
        (
            tuple(("abcd"[i // 12], i * 169, i * 169 + 1) for i in range(39)),
            WEEK_W,
            "h",
            "up to 40 times,",
        ),
        (
            tuple(("abcd"[i // 12], i * 169, i * 169 + 1) for i in range(40)),
            WEEK_W,
            "h",
            "make 41 different copies",
        ),
    ],
)
def test_the_note_before_the_run(windows, weight, freq, said):
    note = R.simulation_note(
        _windows(*windows), _snaps(freq=freq), np.full(168, float(weight)), set("abcd")
    )
    if said is None:
        assert note == {}
        return
    assert said in note["simulation_note"]
    assert note.get("simulation_refused", False) is ("41" in said)


@pytest.mark.parametrize("stores", [False, True])
def test_the_editor_says_that_storage_adds_runs(stores):
    windows = _windows(("a", 160, 200))
    before = R.simulation_note(
        windows, _snaps(), np.full(168, WEEK_W), {"a"}, stores=stores
    )
    fleet = replace(_inputs(), storage=(BESS,) if stores else ())
    after = _apply(fleet, windows)[1]["summary"]
    for said in (before["simulation_note"], after):
        assert "no season" in said
    assert ("Storage can add runs" in before["simulation_note"]) is stores


def test_the_note_gives_the_refusal_of_several_weeks():
    snaps = _snaps(168).append(_snaps(168, "2030-07-01"))
    note = R.simulation_note(
        _windows(("a", 0, 5)), snaps, np.full(336, WEEK_W / 2), {"a"}
    )
    assert "several stretches" in note["simulation_note"]
    assert note["simulation_refused"] is True


def test_stages_of_different_length_are_refused():
    from services.adequacy.maintenance import MaintenanceError

    hoy, step = np.arange(3), np.ones(3)
    snaps = pd.MultiIndex.from_tuples(
        [(2030, 0), (2030, 1), (2035, 2)], names=["period", "timestep"]
    )
    with pytest.raises(MaintenanceError) as e:
        R._repeated(snaps, hoy, step, np.ones(3, bool))
    assert e.value.kind == "mw_stages_differ"


def test_a_baseline_with_shares_has_a_key_of_its_own():
    from services.adequacy import elcc

    def key(i):
        return elcc.baseline_key(
            i, draws=10, seed=0, cov_target=0.05, max_draws=10, batch=10
        )

    plain = _inputs()
    short, _ = _apply(plain, _windows(("a", 0, 876)))
    longer, _ = _apply(plain, _windows(("a", 0, 1752)))
    assert len({key(plain), key(short), key(longer)}) == 3


def test_no_snapshots_are_refused_like_snapshots_without_dates():
    got = _refused(_inputs(), _windows(("a", 0, 24)), pd.DatetimeIndex([]))
    assert got.kind == "mw_horizon_not_hourly"
