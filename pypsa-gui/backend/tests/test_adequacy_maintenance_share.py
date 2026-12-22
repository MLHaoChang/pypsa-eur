"""E4-10: a maintenance window on a week that stands for the year counts by its share of the year."""

import numpy as np
import pandas as pd
import pytest

from services.adequacy import maintenance as M
from services.adequacy import mc
from services.adequacy import ram_inputs as R
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, mc_adequacy, simulate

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


def test_each_set_of_units_out_has_its_share_of_the_year():
    got, block = _apply(
        _inputs(), _windows(("a", 0, 100), ("b", 60, 200), ("a", 8000, 8020))
    )
    assert got.planned_out == ()
    states = {
        tuple(i for i, m in out if m.all()): share * 8760
        for share, out in got.planned_states
    }
    assert states == pytest.approx({(): 8540, (0,): 80, (0, 1): 40, (1,): 100})
    assert all(m.all() for _, out in got.planned_states for _, m in out)
    assert block["runs"] == 4
    assert block["summary"].startswith("3 of 3 maintenance windows modelled")
    assert "share of the year" in block["summary"]


def test_the_states_are_mixed_draw_by_draw_on_the_same_outages():
    one = _inputs()
    got, _ = _apply(one, _windows(("a", 0, 876)))  # a tenth of the year
    allout = np.ones(168, bool)
    from dataclasses import replace

    seed = np.random.SeedSequence(5).spawn(1)[0]

    def run(i):
        # Fresh each time: a SeedSequence counts the streams it gave out.
        return simulate(i, draws=400, seed=np.random.SeedSequence(5).spawn(1)[0])

    none, out = run(one), run(replace(one, planned_out=((0, allout),)))
    mixed = simulate(got, draws=400, seed=seed)
    for m, a, b in zip(mixed, none, out):
        assert m == pytest.approx(0.9 * a + 0.1 * b)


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


def test_more_than_twelve_combinations_are_refused():
    units = [_unit(f"u{i:02d}") for i in range(12)]
    rows = [(u.name, i * 10, i * 10 + 10) for i, u in enumerate(units)]
    got, block = _apply(_inputs(units=units), _windows(*rows[:11]))
    assert block["runs"] == len(got.planned_states) == 12
    err = _refused(_inputs(units=units), _windows(*rows))
    assert err.kind == "mw_too_many_states"
    assert "13" in str(err) and "full year" in str(err)


# ── which axis is a calendar ────────────────────────────────────────────


def test_a_three_hour_year_is_placed_on_its_dates():
    """Each weight is the time to the next step, so nothing stands for more."""
    inputs = _inputs(2920, 3.0)
    got, block = _apply(inputs, _windows(("a", 99, 201)), _snaps(2920, freq="3h"))
    assert got.planned_states == ()
    ((i, mask),) = got.planned_out
    assert i == 0 and np.flatnonzero(mask).tolist() == list(range(33, 67))
    assert block["summary"] == "1 of 1 maintenance windows modelled"


def test_a_window_inside_a_long_step_takes_the_whole_step():
    got, _ = _apply(
        _inputs(2920, 3.0), _windows(("a", 100, 101)), _snaps(2920, freq="3h")
    )
    assert np.flatnonzero(got.planned_out[0][1]).tolist() == [33]


def test_a_window_outside_the_modelled_hours_is_not_called_modelled():
    """A week that stands for itself: a window in July is not in January."""
    got, block = _apply(_inputs(weight=1.0), _windows(("a", 4000, 4336), ("b", 0, 5)))
    assert [(i, int(m.sum())) for i, m in got.planned_out] == [(0, 0), (1, 5)]
    assert block["summary"].startswith("1 of 2 maintenance windows modelled")
    assert "outside the modelled hours" in block["summary"]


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
        assert [s * 8760 for s, _ in got.planned_states] == pytest.approx([8736, 24])


def test_a_stage_on_dates_beside_a_weighted_one_keeps_its_dates():
    periods = ((2030, 0, 168), (2035, 168, 336))
    inputs = _inputs(336, 1.0, periods=periods)
    inputs.weights[168:] = WEEK_W
    got, _ = _apply(inputs, _windows(("a", 0, 24)), _staged(168))
    for _, out in got.planned_states:
        masks = dict(out)
        assert np.flatnonzero(masks[0][:168]).tolist() == list(range(24))
        assert masks[0][168:].all() or not masks[0][168:].any()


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
        lambda n, i, _dir, basis: real(n, i, tmp_path, basis or {}),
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


def test_firm_credit_on_a_weighted_week_with_windows_is_refused(client, project):
    project(("genset_1", 0, 876))
    got = client.post("/api/results/mc", json={"draws": 20, "elcc_portfolio": True})
    assert got.status_code == 422, got.text
    detail = got.json()["detail"]
    assert detail["error_kind"] == "mw_firm_credit_needs_full_year"
    assert "Model a full year" in detail["message"]


def test_the_editor_says_how_often_the_simulation_runs_and_the_run_does(
    client, project
):
    import time

    assert "simulation_note" not in client.get("/api/results/fmeca/maintenance").json()
    project(("genset_1", 0, 876), ("genset_2", 1000, 1010))
    note = client.get("/api/results/fmeca/maintenance").json()["simulation_note"]
    assert "up to 3 times" in note
    got = client.post("/api/results/mc", json={"draws": 20})
    assert got.status_code in (200, 202), got.text
    assert got.json()["maintenance_runs"] == 3
    deadline = time.time() + 120.0
    while client.get("/api/results/mc").json().get("status") == "running":
        assert time.time() < deadline
        time.sleep(0.05)
    result = client.get("/api/results/mc").json()["result"]
    assert result["maintenance"]["runs"] == 3
    assert "share of the year" in result["maintenance"]["summary"]


@pytest.mark.parametrize(
    "windows, weight, freq, said",
    [
        ((), WEEK_W, "h", None),
        ((("a", 0, 5),), 1.0, "h", None),
        ((("a", 0, 5),), 3.0, "3h", None),
        (tuple(("a", i * 10, i * 10 + 5) for i in range(3)), WEEK_W, "h", "up to 2"),
        (
            tuple((f"u{i}", i * 10, i * 10 + 10) for i in range(12)),
            WEEK_W,
            "h",
            "make 13 different",
        ),
    ],
)
def test_the_note_before_the_run(windows, weight, freq, said):
    note = R.simulation_note(
        _windows(*windows), _snaps(freq=freq), np.full(168, float(weight))
    )
    assert note is None if said is None else said in note


def test_the_note_gives_the_refusal_of_several_weeks():
    snaps = _snaps(168).append(_snaps(168, "2030-07-01"))
    note = R.simulation_note(_windows(("a", 0, 5)), snaps, np.full(336, WEEK_W / 2))
    assert "several stretches" in note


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
