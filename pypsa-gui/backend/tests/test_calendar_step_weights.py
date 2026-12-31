"""A weekly or monthly step weighs its real hours, and an hourly series is
averaged over it (it weighed one hour, and took the value of its first hour)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import solve_rules
from services.snapshot_index import calendar_weights_default, snapshot_axis
from services.user_timeseries import (
    _average_onto,
    _ensure_snapshots_cover_user_ts,
    _reapply_user_ts_to_network,
)
from tests.conftest import build_network

COLS = ("objective", "generators", "stores")


def _plant(load=10.0):
    n = pypsa.Network()
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", carrier="gas", p_nom=1000.0, marginal_cost=50.0)
    n.add("Load", "d", bus="b", p_set=load)
    return n


def _set(client, start, end, freq, **extra):
    r = client.post(
        "/api/network/snapshots",
        json={"start": start, "end": end, "freq": freq, **extra},
    )
    assert r.status_code == 200, r.text


def _weights(n, hours):
    for col in COLS:
        assert list(n.snapshot_weightings[col]) == [float(h) for h in hours], col


@pytest.mark.parametrize(
    "start,end,freq,hours",
    [
        # a leap year: February weighs 696
        (
            "2028-01-01T00:00",
            "2028-12-31T23:00",
            "MS",
            [744, 696, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744],
        ),
        # the window ends inside March
        ("2025-01-01T00:00", "2025-03-15T23:00", "MS", [744, 672, 360]),
        ("2025-01-01", "2025-03-15", "MS", [744, 672, 360]),
        # it starts inside January
        ("2025-01-15T00:00", "2025-02-28T23:00", "MS", [408, 672]),
        ("2025-01-10T00:00", "2025-01-20T23:00", "MS", [264]),
        # 1 January 2025 is a Wednesday: 4 days, 51 whole weeks, 4 days
        ("2025-01-01T00:00", "2025-12-31T23:00", "W", [96] + [168] * 51 + [96]),
    ],
)
def test_a_calendar_step_weighs_the_hours_it_covers(
    client, install_network, start, end, freq, hours
):
    n = _plant()
    install_network(n)
    _set(client, start, end, freq)
    _weights(n, hours)


def test_solved_monthly_year_has_the_hand_figures(client, install_network):
    n = _plant()
    install_network(n)
    _set(client, "2025-01-01T00:00", "2025-12-31T23:00", "MS")
    n.optimize(solver_name="highs")
    energy = float((n.generators_t.p["g"] * n.snapshot_weightings.generators).sum())
    assert energy == pytest.approx(10 * 8760)
    assert n.objective == pytest.approx(10 * 8760 * 50)
    assert n.nyears == pytest.approx(1.0)


@pytest.mark.parametrize("freq,steps", [("MS", 12), ("W", 53)])
def test_an_hourly_load_keeps_its_energy(client, install_network, freq, steps):
    hours = pd.date_range("2025-01-01", "2025-12-31 23:00", freq="h")
    load = pd.Series(np.arange(len(hours)) % 97 + 1.0, index=hours)
    n = _plant()
    n.set_snapshots(hours)
    n.loads_t.p_set = load.to_frame("d")
    install_network(n)
    _set(client, "2025-01-01T00:00", "2025-12-31T23:00", freq)
    assert len(n.snapshots) == steps
    energy = float((n.loads_t.p_set["d"] * n.snapshot_weightings.generators).sum())
    assert energy == pytest.approx(load.sum())
    # and back to hourly: the uploaded values, untouched
    _set(client, "2025-01-01T00:00", "2025-12-31T23:00", "h")
    assert n.loads_t.p_set["d"].tolist() == load.tolist()


def test_a_step_cut_by_the_window_averages_only_its_hours(client, install_network):
    hours = pd.date_range("2025-01-01", "2025-12-31 23:00", freq="h")
    n = _plant()
    n.set_snapshots(hours)
    n.loads_t.p_set = pd.DataFrame(
        {"d": np.where(hours.day <= 15, 10.0, 90.0)}, index=hours
    )
    install_network(n)
    _set(client, "2025-01-01T00:00", "2025-03-15T23:00", "MS")
    assert n.loads_t.p_set["d"].iloc[-1] == pytest.approx(10.0)


def test_a_reload_keeps_the_monthly_axis(client, install_network):
    from services import user_timeseries as uts

    hours = pd.date_range("2025-01-01", "2025-12-31 23:00", freq="h")
    n = _plant()
    n.set_snapshots(hours)
    n.loads_t.p_set = pd.DataFrame({"d": 7.0}, index=hours)
    install_network(n)
    _set(client, "2025-01-01T00:00", "2025-12-31T23:00", "MS")
    uts._user_ts[("loads", "p_set", "d")] = pd.Series(7.0, index=hours)
    assert _ensure_snapshots_cover_user_ts(n) is False  # what a project load asks
    _reapply_user_ts_to_network(n)
    assert len(n.snapshots) == 12
    assert n.loads_t.p_set["d"].tolist() == [7.0] * 12


def test_multi_period_weighs_each_periods_own_months(client, install_network):
    n = _plant()
    install_network(n)
    r = client.post(
        "/api/network/snapshots/multi_period",
        json={
            "periods": [2025, 2028],
            "per_period": [
                {"start": f"{y}-01-01T00:00", "end": f"{y}-02-{d}T23:00", "freq": "MS"}
                for y, d in ((2025, 28), (2028, 29))
            ],
        },
    )
    assert r.status_code == 200, r.text
    _weights(n, [744, 672, 744, 696])


def test_multi_period_one_range_replicated(client, install_network):
    hours = pd.date_range("2025-01-01", "2025-02-28 23:00", freq="h")
    n = _plant()
    n.set_snapshots(hours)
    n.loads_t.p_set = pd.DataFrame(
        {"d": np.where(hours.hour == 0, 100.0, 4.0)}, index=hours
    )
    install_network(n)
    r = client.post(
        "/api/network/snapshots/multi_period",
        json={
            "periods": [2025, 2030],
            "start": "2025-01-01T00:00",
            "end": "2025-02-28T23:00",
            "freq": "MS",
        },
    )
    assert r.status_code == 200, r.text
    _weights(n, [744, 672] * 2)
    assert n.loads_t.p_set["d"].tolist() == pytest.approx(
        [8.0] * 4
    )  # (100 + 23 × 4) / 24


def test_storage_on_weekly_steps_moves_power_times_hours(client, install_network):
    n = _plant()
    n.add(
        "StorageUnit",
        "s",
        bus="b",
        p_nom=10.0,
        max_hours=168.0,
        cyclic_state_of_charge=True,
    )
    install_network(n)
    # two whole weeks, Sunday to Saturday; gas is cheap in the first only
    _set(client, "2025-01-05T00:00", "2025-01-18T23:00", "W")
    n.generators_t.marginal_cost = pd.DataFrame({"g": [10.0, 100.0]}, index=n.snapshots)
    n.optimize(solver_name="highs")
    assert n.storage_units_t.state_of_charge["s"].iloc[0] == pytest.approx(1680.0)
    assert n.objective == pytest.approx(20 * 168 * 10)


@pytest.mark.parametrize(
    "freq,start,end",
    [
        ("MS", "2025-01-01T00:00", "2025-12-31T23:00"),
        ("W-SUN", "2025-01-01T00:00", "2025-12-31T23:00"),
        ("MS", "2025-01-15T00:00", "2025-12-31T23:00"),
    ],
)
def test_the_page_reads_the_calendar_axis_as_default(
    client, install_network, freq, start, end
):
    install_network(_plant())
    _set(client, start, end, freq)
    info = client.get("/api/network/snapshots").json()
    assert (info["freq"], info["calendar_weights_default"]) == (freq, True)
    _set(client, start, end, freq, weightings=2.0)
    assert (
        client.get("/api/network/snapshots").json()["calendar_weights_default"] is False
    )


def test_a_hourly_axis_is_as_before(client, install_network):
    install_network(build_network())
    _set(client, "2030-01-01T00:00", "2030-01-01T23:00", "h")
    assert (
        client.get("/api/network/snapshots").json()["calendar_weights_default"] is None
    )
    idx, hours = snapshot_axis("2030-01-01T00:00", "2030-01-01T23:00", "3h")
    assert idx.equals(pd.date_range("2030-01-01T00:00", "2030-01-01T23:00", freq="3h"))
    assert hours.tolist() == [3.0] * 8


def test_an_uploaded_monthly_range_weighs_its_months(install_network):
    from services import user_timeseries as uts

    months = pd.date_range("2028-01-01", periods=12, freq="MS")
    n = _plant()
    install_network(n)
    uts._user_ts[("loads", "p_set", "d")] = pd.Series(3.0, index=months)
    assert _ensure_snapshots_cover_user_ts(n) is True
    assert n.snapshot_weightings.objective.sum() == 8784
    # and an hourly range elsewhere over it: one hour a step again
    hours = pd.date_range("2030-01-01", periods=48, freq="h")
    uts._user_ts[("loads", "p_set", "d")] = pd.Series(3.0, index=hours)
    assert _ensure_snapshots_cover_user_ts(n) is True
    assert set(n.snapshot_weightings.stores) == {1.0}


@pytest.mark.parametrize("freq", ["MS", "W"])
def test_a_result_solved_at_one_hour_a_step_is_out_of_date(freq):
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=12, freq=freq))
    assert "calendar_step_weights" in solve_rules.outdated(n, None)
    n.snapshot_weightings.loc[:, :] = 168.0
    assert "calendar_step_weights" not in solve_rules.outdated(n, None)


@pytest.mark.parametrize("freq", ["h", "D"])
def test_a_finer_axis_is_not_marked(freq):
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=12, freq=freq))
    n.snapshot_weightings.loc[:, :] = 24.0 if freq == "D" else 1.0
    assert "calendar_step_weights" not in solve_rules.outdated(n, None)


def _upload(series):
    from services import user_timeseries as uts

    uts._user_ts[("loads", "p_set", "d")] = series


def _counting(hours):
    return pd.Series(np.arange(len(hours)) % 97 + 1.0, index=hours)


def _multi(client, *blocks):
    r = client.post(
        "/api/network/snapshots/multi_period",
        json={
            "periods": [int(start[:4]) for start, _, _ in blocks],
            "per_period": [
                {"start": start, "end": end, "freq": freq}
                for start, end, freq in blocks
            ],
        },
    )
    assert r.status_code == 200, r.text


def test_a_monthly_period_averages_beside_an_hourly_one(client, install_network):
    hours = pd.date_range("2025-01-01", "2025-03-31 23:00", freq="h")
    load = _counting(hours)
    n = _plant()
    n.set_snapshots(hours)
    n.loads_t.p_set = load.to_frame("d")
    install_network(n)
    _multi(
        client,
        ("2025-01-01T00:00", "2025-03-31T23:00", "MS"),
        ("2030-01-01T00:00", "2030-01-02T23:00", "h"),
    )
    got = n.loads_t.p_set["d"]
    assert got.loc[2025].iloc[0] == pytest.approx(load.loc["2025-01"].mean())


@pytest.mark.parametrize(
    "start,hours",
    [("2025-01-01T00:00", [96, 168, 24]), ("2025-01-04T00:00", [24, 168, 48])],
)
def test_a_short_weekly_axis_is_not_grown_to_hourly(
    client, install_network, start, hours
):
    index = pd.date_range("2025-01-01", periods=480, freq="h")
    load = _counting(index)
    n = _plant()
    n.set_snapshots(index)
    n.loads_t.p_set = load.to_frame("d")
    install_network(n)
    end = "2025-01-12T23:00" if hours[0] == 96 else "2025-01-13T23:00"
    _set(client, start, end, "W")
    _upload(load)
    _weights(n, hours)
    assert _ensure_snapshots_cover_user_ts(n) is False
    _reapply_user_ts_to_network(n)
    first = load[start:].iloc[: hours[0]].mean()
    assert n.loads_t.p_set["d"].iloc[0] == pytest.approx(first)


def test_a_monthly_multi_period_axis_is_not_grown(client, install_network):
    n = _plant()
    install_network(n)
    _multi(
        client,
        ("2025-01-01T00:00", "2025-03-31T23:00", "MS"),
        ("2030-01-01T00:00", "2030-03-31T23:00", "MS"),
    )
    _upload(_counting(pd.date_range("2025-01-01", periods=2000, freq="h")))
    assert _ensure_snapshots_cover_user_ts(n) is False
    assert len(n.snapshots) == 6


def test_a_multi_period_adopts_a_monthly_upload_with_its_hours(install_network):
    n = _plant()
    n.set_snapshots(
        pd.MultiIndex.from_arrays(
            [[2028, 2029], pd.date_range("2040-01-01", periods=2, freq="h")]
        )
    )
    n.investment_periods = [2028, 2029]
    install_network(n)
    _upload(pd.Series(3.0, index=pd.date_range("2028-01-01", periods=12, freq="MS")))
    assert _ensure_snapshots_cover_user_ts(n) is True
    assert n.snapshot_weightings.objective.loc[2028].sum() == 8784


def test_a_value_at_a_step_is_not_averaged():
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=3, freq="MS"))
    n.snapshot_weightings.loc[:, :] = 720.0
    hourly = _counting(pd.date_range("2025-01-01", periods=2000, freq="h"))
    assert _average_onto(n, "p_set", hourly) is not None
    for attr in ("state_of_charge_set", "e_set"):
        assert _average_onto(n, attr, hourly) is None


def test_one_old_weight_in_a_later_period_marks_the_result():
    n = _plant()
    months = pd.date_range("2025-01-01", periods=3, freq="MS")
    n.set_snapshots(
        pd.MultiIndex.from_arrays([[2025] * 3 + [2030] * 3, months.append(months)])
    )
    n.snapshot_weightings.loc[:, :] = 720.0
    assert "calendar_step_weights" not in solve_rules.outdated(n, None)
    n.snapshot_weightings.iloc[-2] = 1.0
    assert "calendar_step_weights" in solve_rules.outdated(n, None)


def test_the_assistant_expects_the_partial_first_month():
    from harness import network_edit_readback as readback

    plan = readback._plan_set_multi_period(
        _plant(),
        {
            "periods": [2030],
            "operational_from": "2025-01-15T00:00",
            "operational_to": "2025-03-31T23:00",
            "freq": "MS",
        },
    )
    assert "('multi', ((2030, 3," in repr(plan)


def test_a_template_has_the_network_axis_labels():
    from services.profile_shapes import _template_snapshots

    sns, _ = _template_snapshots(_plant(), "2025-01-15T00:00", "2025-03-31T23:00", "MS")
    assert list(sns.strftime("%m-%d")) == ["01-15", "02-01", "03-01"]


@pytest.mark.parametrize("freq,steps", [("MS", 12), ("W", 52)])
def test_an_old_axis_at_one_hour_still_grows_to_hourly(install_network, freq, steps):
    hours = pd.date_range("2025-01-01", periods=8760, freq="h")
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=steps, freq=freq))
    install_network(n)
    _upload(pd.Series(10.0, index=hours))
    assert _ensure_snapshots_cover_user_ts(n) is True
    assert len(n.snapshots) == 8760
    assert n.snapshot_weightings.objective.sum() == 8760


def test_one_hour_month_grows_and_no_month_weight_survives(install_network):
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=3, freq="MS"))
    n.snapshot_weightings.loc[:, :] = 744.0
    n.snapshot_weightings.iloc[1] = 1.0
    install_network(n)
    _upload(pd.Series(3.0, index=pd.date_range("2025-01-01", periods=2000, freq="h")))
    assert _ensure_snapshots_cover_user_ts(n) is True
    assert set(n.snapshot_weightings.objective) == {1.0}


def test_a_gap_in_an_hourly_upload_weighs_nothing(install_network):
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=3, freq="MS"))
    n.snapshot_weightings.loc[:, :] = 720.0
    install_network(n)
    first = pd.date_range("2030-01-01", periods=48, freq="h")
    later = pd.date_range("2030-02-01", periods=48, freq="h")
    _upload(pd.Series(3.0, index=first.append(later)))
    assert _ensure_snapshots_cover_user_ts(n) is True
    assert set(n.snapshot_weightings.objective) == {1.0}


def test_a_month_at_one_hour_is_refused_before_a_solve():
    from services.solver_service import SolverConfig
    from services.validation_service import validate_for_run

    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=3, freq="MS"))

    def codes():
        return [i.code for i in validate_for_run(n, SolverConfig())]

    assert "calendar_step_unweighed" in codes()
    n.snapshot_weightings.loc[:, :] = 720.0
    assert "calendar_step_unweighed" not in codes()


def test_a_weekly_window_that_ends_earlier_in_the_day_loses_no_hours(
    client, install_network
):
    n = _plant()
    install_network(n)
    _set(client, "2023-12-31T20:00", "2024-03-25T00:00", "W")
    assert n.snapshot_weightings.objective.sum() == 2021


def test_a_last_month_heavier_than_itself_is_not_the_default(client, install_network):
    n = _plant()
    install_network(n)
    _set(client, "2025-01-01T00:00", "2025-03-31T23:00", "MS")
    assert calendar_weights_default(n, "MS") is True
    n.snapshot_weightings.iloc[-1] = 2000.0
    assert calendar_weights_default(n, "MS") is False


@pytest.mark.parametrize("weight", [1e300, np.inf, np.nan, 0.0, -5.0])
def test_a_weight_that_is_no_duration_does_not_break_the_axis(
    client, install_network, weight
):
    from services import user_timeseries as uts

    hours = pd.date_range("2025-01-01", "2025-03-31 23:00", freq="h")
    load = _counting(hours)
    n = _plant()
    n.set_snapshots(hours)
    n.loads_t.p_set = load.to_frame("d")
    install_network(n)
    _set(client, "2025-01-01T00:00", "2025-03-31T23:00", "MS")
    uts._user_ts[("loads", "p_set", "d")] = load
    n.snapshot_weightings.loc[:, :] = weight
    assert _ensure_snapshots_cover_user_ts(n) is not None  # what a project load asks
    n.set_snapshots(pd.date_range("2025-01-01", periods=3, freq="MS"))
    n.snapshot_weightings.loc[:, :] = weight
    _reapply_user_ts_to_network(n)
    assert n.loads_t.p_set["d"].iloc[-1] == pytest.approx(load.loc["2025-03"].mean())


def test_a_step_backwards_is_refused(client, install_network):
    n = _plant()
    install_network(n)
    for freq in ("-1W", "-1MS"):
        assert len(snapshot_axis("2025-01-01", "2025-03-31", freq)[0]) == 0
        with pytest.raises(ValueError, match="must not be empty"):  # as on master
            client.post(
                "/api/network/snapshots",
                json={"start": "2025-01-01", "end": "2025-03-31", "freq": freq},
            )


def test_an_hourly_axis_is_never_averaged(client, install_network, monkeypatch):
    from services import user_timeseries as uts

    hours = pd.date_range("2025-01-01", periods=48, freq="h")
    n = _plant()
    n.set_snapshots(hours)
    install_network(n)
    uts._user_ts[("loads", "p_set", "d")] = _counting(hours)

    def never(*args):
        raise AssertionError("averaged on an hourly axis")

    monkeypatch.setattr(uts, "_average_onto", never)
    _reapply_user_ts_to_network(n)
    assert n.loads_t.p_set["d"].tolist() == _counting(hours).tolist()


def test_a_monthly_result_with_weights_set_by_hand_is_out_of_date(install_network):
    hours = pd.date_range("2025-01-01", "2025-12-31 23:00", freq="h")
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=12, freq="MS"))
    n.snapshot_weightings.loc[:, :] = 730.0
    install_network(n)
    assert "calendar_step_weights" not in solve_rules.outdated(n, None)
    _upload(pd.Series(7.0, index=hours))
    assert "calendar_step_weights" in solve_rules.outdated(n, None)
    _upload(pd.Series(7.0, index=n.snapshots))  # no finer than the axis
    assert "calendar_step_weights" not in solve_rules.outdated(n, None)


def test_a_window_one_hour_into_its_last_month_is_not_an_old_axis(
    client, install_network
):
    from services import user_timeseries as uts
    from services.snapshot_index import has_unweighed_coarse_step

    hours = pd.date_range("2025-01-01", "2026-01-01 00:00", freq="h")
    load = _counting(hours)
    n = _plant()
    n.set_snapshots(hours)
    n.loads_t.p_set = load.to_frame("d")
    install_network(n)
    _set(client, "2025-01-01T00:00", "2026-01-01T00:00", "MS")
    assert n.snapshot_weightings.objective.iloc[-1] == 1.0
    assert not has_unweighed_coarse_step(n)
    uts._user_ts[("loads", "p_set", "d")] = load
    assert _ensure_snapshots_cover_user_ts(n) is False
    _reapply_user_ts_to_network(n)
    assert n.loads_t.p_set["d"].iloc[-1] == load.iloc[-1]  # its one hour only


@pytest.mark.parametrize(
    "end,weight,expected",
    [
        ("2025-12-31T23:00", None, "2025-12-31T23:00:00"),
        ("2025-12-15T23:00", None, "2025-12-15T23:00:00"),
        ("2026-01-01T00:00", None, "2026-01-01T00:00:00"),
        ("2025-12-31T23:00", 1.0, "2025-12-31T23:00:00"),  # an old project
    ],
)
def test_the_page_is_told_the_last_hour_the_axis_covers(
    client, install_network, end, weight, expected
):
    n = _plant()
    install_network(n)
    _set(client, "2025-01-01T00:00", end, "MS")
    if weight is not None:
        n.snapshot_weightings.loc[:, :] = weight
    r = client.get("/api/network/snapshots")
    assert r.status_code == 200, r.text
    assert r.json()["calendar_end"] == expected


def test_an_hourly_axis_has_no_calendar_end(client, install_network):
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=24, freq="h"))
    install_network(n)
    assert client.get("/api/network/snapshots").json()["calendar_end"] is None


@pytest.mark.parametrize("weight", [1e300, np.inf, np.nan, 0.0])
def test_one_step_with_a_weight_that_is_no_duration(install_network, weight):
    from services import user_timeseries as uts

    hours = pd.date_range("2025-01-01", "2025-01-31 23:00", freq="h")
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=1, freq="MS"))
    n.snapshot_weightings.loc[:, :] = weight
    install_network(n)
    uts._user_ts[("loads", "p_set", "d")] = _counting(hours)
    _reapply_user_ts_to_network(n)
    assert len(n.loads_t.p_set) == 1


def test_a_project_solved_in_the_queue_is_asked_about_its_own_series():
    from services.pypsa_service import ProjectContext, PyPSAService

    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=12, freq="MS"))
    n.snapshot_weightings.loc[:, :] = 730.0
    ctx = ProjectContext(network=n, loaded_project="queued")
    ctx.user_ts[("loads", "p_set", "d")] = pd.Series(
        7.0, index=pd.date_range("2025-01-01", periods=8760, freq="h")
    )
    with PyPSAService.solving_context(ctx):
        assert "calendar_step_weights" in solve_rules.outdated(n, None)


def test_the_end_with_several_periods_is_the_first_periods(client, install_network):
    install_network(_plant())
    r = client.post(
        "/api/network/snapshots/multi_period",
        json={
            "periods": [2030, 2040],
            "start": "2025-01-01T00:00",
            "end": "2025-12-31T23:00",
            "freq": "MS",
        },
    )
    assert r.status_code == 200, r.text
    got = client.get("/api/network/snapshots").json()
    assert (got["freq"], got["calendar_end"]) == ("MS", "2025-12-31T23:00:00")


def test_a_saved_network_without_objective_weights_still_opens(client, install_network):
    n = _plant()
    n.set_snapshots(pd.date_range("2025-01-01", periods=12, freq="MS"))
    del n.snapshot_weightings["objective"]
    install_network(n)
    from services import user_timeseries as uts

    hours = pd.date_range("2025-01-01", "2025-12-31 23:00", freq="h")
    uts._user_ts[("loads", "p_set", "d")] = _counting(hours)
    _reapply_user_ts_to_network(n)
    assert client.get("/api/network/snapshots").status_code == 200
    assert "calendar_step_weights" in solve_rules.outdated(n, None)


def test_an_axis_at_the_last_timestamps_is_still_read(client, install_network):
    n = _plant()
    n.set_snapshots(pd.date_range("2262-02-01", periods=3, freq="MS"))
    install_network(n)
    r = client.get("/api/network/snapshots")
    assert r.status_code == 200, r.text
    assert r.json()["calendar_end"] is None
