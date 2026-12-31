"""Steps of some hours or days, and axes replaced by an upload: each step weighs
its real hours and a finer series is averaged onto it."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import user_timeseries as uts
from services import validation_service
from services.pypsa_service import PyPSAService
from services.snapshot_index import has_miscounted_step
from services.solver import solve_rules
from services.solver_service import SolverConfig


@pytest.fixture
def reset_network():
    uts._user_ts.clear()
    yield
    uts._user_ts.clear()


def _axis(freq: str, periods: int) -> pypsa.Network:
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Load", "d", bus="b")
    n.set_snapshots(pd.date_range("2025-01-01", periods=periods, freq=freq))
    hours = pd.Timedelta(pd.tseries.frequencies.to_offset(freq)).total_seconds() / 3600
    n.snapshot_weightings.loc[:, :] = hours
    PyPSAService.set_network(n)
    return n


def _upload(n, hours: int, freq: str = "h", start: str = "2025-01-01") -> pd.Series:
    """100 and 150 MW in turn, then applied as an upload is."""
    idx = pd.date_range(start, periods=hours, freq=freq)
    series = pd.Series(100.0 + 50.0 * (np.arange(hours) % 2), index=idx)
    uts._user_ts[("loads", "p_set", "d")] = series
    uts._ensure_snapshots_cover_user_ts(n)
    uts._reapply_user_ts_to_network(n)
    return series


def _energy(n) -> float:
    return float((n.loads_t.p_set["d"] * n.snapshot_weightings.objective).sum())


@pytest.mark.parametrize("freq,steps", [("3h", 16), ("6h", 8), ("D", 2)])
def test_48_hourly_values_on_longer_steps_keep_48_hours(reset_network, freq, steps):
    n = _axis(freq, steps)
    _upload(n, 48)
    assert len(n.snapshots) == steps
    assert n.snapshot_weightings.sum().tolist() == [48.0] * 3
    assert _energy(n) == pytest.approx(6000.0)  # 24 h at 100 and 24 h at 150 MW


def test_a_year_of_daily_steps_weighs_8760_hours(reset_network):
    n = _axis("D", 365)
    _upload(n, 8760)
    assert n.snapshot_weightings.objective.sum() == 8760.0
    assert _energy(n) == pytest.approx(125.0 * 8760)


def test_a_series_beyond_the_axis_replaces_it_and_weighs_its_own_steps(reset_network):
    n = _axis("3h", 8)
    _upload(n, 48)
    assert len(n.snapshots) == 48
    assert n.snapshot_weightings.sum().tolist() == [48.0] * 3


def test_quarter_hours_adopted_by_an_hourly_day_weigh_a_quarter(reset_network):
    n = _axis("h", 24)
    _upload(n, 96, "15min")
    assert len(n.snapshots) == 96
    assert n.snapshot_weightings.sum().tolist() == [24.0] * 3


def test_an_upload_that_leaves_the_axis_keeps_weights_set_by_hand(reset_network):
    n = _axis("3h", 16)
    n.snapshot_weightings.loc[:, :] = 547.5  # two representative days of a year
    _upload(n, 48)
    assert n.snapshot_weightings.objective.tolist() == [547.5] * 16


def test_a_gap_between_days_is_not_averaged_into_the_day_before(reset_network):
    n = _axis("3h", 8)
    n.set_snapshots(n.snapshots.append(n.snapshots + pd.Timedelta(days=7)))
    idx = pd.date_range("2025-01-01", periods=8 * 24, freq="h")
    uts._user_ts[("loads", "p_set", "d")] = pd.Series(
        np.where((idx.day == 1) | (idx.day == 8), 100.0, 900.0), index=idx
    )
    uts._reapply_user_ts_to_network(n)
    assert n.loads_t.p_set["d"].tolist() == [100.0] * 16


def test_averaging_is_said_and_marks_older_results(reset_network):
    n = _axis("3h", 16)
    _upload(n, 48)
    codes = [i.code for i in validation_service.validate_for_run(n, SolverConfig())]
    assert "series_averaged_to_steps" in codes
    assert "calendar_step_weights" in solve_rules.outdated(n, None)


def test_a_result_from_a_daily_axis_left_at_one_hour_is_marked(reset_network):
    n = _axis("D", 30)
    assert "calendar_step_weights" not in solve_rules.outdated(n, None)
    n.snapshot_weightings.loc[:, :] = 1.0
    assert "calendar_step_weights" in solve_rules.outdated(n, None)


def test_an_hourly_axis_is_neither_averaged_nor_marked(reset_network):
    n = _axis("h", 48)
    series = _upload(n, 48)
    assert n.loads_t.p_set["d"].tolist() == series.tolist()
    assert "calendar_step_weights" not in solve_rules.outdated(n, None)


@pytest.mark.parametrize("freq,periods", [("D", 30), ("15min", 96), ("3h", 16)])
def test_a_longer_or_shorter_step_left_at_one_hour_is_miscounted(freq, periods):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-01", periods=periods, freq=freq))
    assert has_miscounted_step(n)


def test_three_hour_weights_kept_on_an_hourly_axis_are_miscounted():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-01", periods=48, freq="h"))
    assert not has_miscounted_step(n)
    n.snapshot_weightings.iloc[0:48:3] = 3.0
    n.snapshot_weightings.iloc[24:48:3] = 1.0  # the first 8 of 16 kept rows
    assert has_miscounted_step(n)
    n.snapshot_weightings.loc[:, :] = 52.0  # representative hours
    assert not has_miscounted_step(n)


@pytest.mark.parametrize("native", [False, True])
def test_an_import_without_weighting_columns_weighs_each_step(tmp_path, native):
    import openpyxl
    from gridspine.ingest import excel_import

    n = pypsa.Network()
    n.add("Bus", "b")
    n.set_snapshots(pd.date_range("2025-01-01", periods=365, freq="D"))
    path = tmp_path / "daily.xlsx"
    if native:
        n.export_to_excel(str(path))
        wb = openpyxl.load_workbook(path)
        ws = wb["snapshots"]
        for c in range(ws.max_column, 0, -1):
            if ws.cell(1, c).value in ("objective", "stores", "generators"):
                ws.delete_cols(c)
    else:
        from services import excel_workbook

        solver = {"multi_investment_periods": False, "investment_periods": []}
        path.write_bytes(
            excel_workbook._write(n, {"solver_config.json": solver}, template=False)
        )
        wb = openpyxl.load_workbook(path)
        ws = wb["Time series"]
        for c in range(ws.max_column, 0, -1):
            if str(ws.cell(3, c).value).endswith("weighting"):
                ws.delete_cols(c)
    wb.save(path)
    got = excel_import.read_excel(path).network
    assert got.snapshot_weightings.sum().tolist() == [8760.0] * 3


def test_going_back_to_hourly_returns_the_uploaded_series_exactly(reset_network):
    n = _axis("3h", 16)
    series = _upload(n, 48)
    assert n.loads_t.p_set["d"].tolist() == pytest.approx([350 / 3, 400 / 3] * 8)
    n.set_snapshots(series.index)
    n.snapshot_weightings.loc[:, :] = 1.0
    uts._reapply_user_ts_to_network(n)
    assert n.loads_t.p_set["d"].tolist() == series.tolist()
    assert uts._user_ts[("loads", "p_set", "d")].tolist() == series.tolist()


def test_quarter_hours_on_an_hourly_axis_are_averaged_not_sampled(reset_network):
    n = _axis("h", 200)
    _upload(n, 96, "15min")  # one day of quarter-hours on a longer hourly axis
    assert len(n.snapshots) == 200
    assert n.loads_t.p_set["d"].iloc[:24].tolist() == [125.0] * 24
    assert "calendar_step_weights" in solve_rules.outdated(n, None)


def test_the_reliability_note_names_both_highest_loads(reset_network):
    n = _axis("3h", 16)
    _upload(n, 48)
    note = uts.averaged_load_note(n)
    assert uts.averaged_load_peaks(n) == pytest.approx((400 / 3, 150.0))
    assert "133.3 MW" in note and "150.0 MW" in note
    assert uts.averaged_load_note(n.copy()) == note
    line = uts.averaged_peak_line(n)
    assert "is 133.3 MW, and 150.0 MW as uploaded" in line
    assert uts._two_loads(10.01, 10.04) == ("10.01 MW", "10.04 MW")
    assert uts._two_loads(0.03, 0.04) == ("30.0 kW", "40.0 kW")
    hourly = _axis("h", 48)
    _upload(hourly, 48)
    assert uts.averaged_load_note(hourly) is None


def test_a_step_is_the_mean_of_the_hours_that_have_a_value(reset_network):
    n = _axis("3h", 3)
    values = [10.0, np.nan, 20.0, np.nan, np.nan, np.nan, 30.0]
    uts._user_ts[("loads", "p_set", "d")] = pd.Series(
        values, index=pd.date_range("2025-01-01", periods=7, freq="h")
    )
    uts._reapply_user_ts_to_network(n)
    got = n.loads_t.p_set["d"]
    assert got.iloc[0] == 15.0 and np.isnan(got.iloc[1]) and got.iloc[2] == 30.0
    assert n.snapshot_weightings.objective.tolist() == [3.0] * 3


@pytest.mark.parametrize("dispatch, said", [("fresh", True), ("none", False)])
def test_the_status_carries_the_averaged_peak_line(
    reset_network, monkeypatch, dispatch, said
):
    from routers import simulation

    n = _axis("3h", 16)
    _upload(n, 48)
    monkeypatch.setattr(simulation.PyPSAService, "get_network", staticmethod(lambda: n))
    monkeypatch.setattr(simulation, "_dispatch_status", lambda _n: dispatch)
    assert (simulation.get_status()["loads_note"] is not None) is said


def _spoil_table(n):
    n.loads_t.p_set = n.loads_t.p_set.astype(object)
    n.loads_t.p_set.iloc[0, 0] = "x"


def _spoil_columns(n):
    n.loads_t.p_set = pd.concat([n.loads_t.p_set, n.loads_t.p_set], axis=1)


def _spoil_weights(n):
    n.snapshot_weightings = n.snapshot_weightings.astype(object)
    n.snapshot_weightings.iloc[0, 0] = "x"


def _spoil_axis(n):
    n.snapshots = pd.Index([f"s{i}" for i in range(len(n.snapshots))])


def _number_axis(n):
    n.snapshots = pd.RangeIndex(len(n.snapshots))


@pytest.mark.parametrize(
    "spoil",
    [_spoil_table, _spoil_columns, _spoil_weights, _spoil_axis, _number_axis],
)
def test_values_that_cannot_be_averaged_leave_status_and_run_check(
    reset_network, monkeypatch, spoil
):
    from routers import simulation

    n = _axis("3h", 16)
    _upload(n, 48)
    spoil(n)
    PyPSAService.set_network(n)
    monkeypatch.setattr(simulation.PyPSAService, "get_network", staticmethod(lambda: n))
    monkeypatch.setattr(simulation, "_dispatch_status", lambda _n: "fresh")
    assert "loads_note" in simulation.get_status()
    assert uts.averages_a_series(n) in (True, False)
    # The run check itself already stops at a text in a table or a weight.
    if spoil not in (_spoil_table, _spoil_weights):
        validation_service.validate_for_run(n, SolverConfig())


def test_the_peaks_are_worked_out_once_until_something_changes(
    reset_network, monkeypatch
):
    n = _axis("3h", 16)
    _upload(n, 48)
    calls = []
    real = uts._averaged_load_peaks
    monkeypatch.setattr(
        uts, "_averaged_load_peaks", lambda m: calls.append(1) or real(m)
    )
    assert uts.averaged_load_peaks(n) == uts.averaged_load_peaks(n)
    assert len(calls) == 1
    n.loads_t.p_set.iloc[0, 0] += 1.0
    uts.averaged_load_peaks(n)
    assert len(calls) == 2
    _upload(n, 48)
    uts.averaged_load_peaks(n)
    assert len(calls) == 3


def test_dates_centuries_apart_weigh_one_hour_each():
    from gridspine.ingest.excel_import import _step_hours

    far = pd.DatetimeIndex([pd.Timestamp("1700-01-01"), pd.Timestamp("2200-01-01")])
    far = far.as_unit("ns")
    assert _step_hours(far).tolist() == [1.0, 1.0]


def test_an_hour_the_axis_does_not_have_is_no_hidden_peak(reset_network):
    n = _axis("3h", 16)
    idx = pd.date_range("2025-01-01", periods=8760, freq="h")
    values = np.full(8760, 100.0)
    values[idx.get_loc("2025-07-15 12:00")] = 500.0
    uts._user_ts[("loads", "p_set", "d")] = pd.Series(values, index=idx)
    uts._reapply_user_ts_to_network(n)
    assert uts.averaged_load_peaks(n) is None


def test_a_slower_upload_counts_beside_a_finer_one(reset_network):
    n = _axis("3h", 2)
    n.add("Load", "e", bus="b")
    hours = pd.date_range("2025-01-01", periods=6, freq="h")
    quarters = pd.date_range("2025-01-01", periods=24, freq="15min")
    fine = np.full(24, 100.0)
    fine[6] = 180.0
    uts._user_ts[("loads", "p_set", "d")] = pd.Series(100.0, index=hours)
    uts._user_ts[("loads", "p_set", "e")] = pd.Series(fine, index=quarters)
    uts._reapply_user_ts_to_network(n)
    assert uts.averaged_load_peaks(n)[1] == 280.0


def test_the_run_check_names_weights_that_cover_other_hours(reset_network):
    n = _axis("h", 48)
    n.snapshot_weightings.iloc[::3] = 3.0
    codes = [i.code for i in validation_service.validate_for_run(n, SolverConfig())]
    assert "time_step_weights_miscounted" in codes
    plain = _axis("h", 48)
    codes = [i.code for i in validation_service.validate_for_run(plain, SolverConfig())]
    assert "time_step_weights_miscounted" not in codes


def test_a_stored_study_from_before_the_rule_reads_out_of_date_and_still_opens(
    client, install_network, monkeypatch
):
    from models.energy_hub import ReferenceDesignReport
    from services.adequacy import eh_report
    from services.pypsa_service import PyPSAService
    from services.solver import solve_rules
    from tests.test_energy_hub_study import _ens_bind_network

    n = install_network(_ens_bind_network())
    n.set_snapshots(pd.date_range("2025-01-01", periods=4, freq="3h"))
    n.snapshot_weightings.loc[:, :] = 3.0
    hours = pd.date_range("2025-01-01", periods=12, freq="h")
    uts._user_ts[("loads", "p_set", n.loads.index[0])] = pd.Series(50.0, index=hours)
    uts._reapply_user_ts_to_network(n)
    assert uts.averages_a_series(n)
    ctx = PyPSAService.get_active_context()

    # A report as stored before the app had the rule.
    with monkeypatch.context() as before:
        # A copy without it: deleting and restoring would move the rule to the end.
        rules = {
            k: v for k, v in solve_rules.RULES.items() if k != "calendar_step_weights"
        }
        before.setattr(solve_rules, "RULES", rules)
        stored = ReferenceDesignReport(
            archetype="strong_grid",
            pack_hash="a",
            assumptions_hash="b",
            input_stamp=eh_report.input_stamp(ctx),
        )
        eh_report.store_eh_report(ctx.solver_state, stored)

    answer = client.get("/api/results/eh_reference_design")
    assert answer.status_code == 200
    assert answer.json()["input_stamp"] == stored.input_stamp
    assert answer.json()["inputs_freshness"] == {
        "state": "stale",
        "reason": "solve_rules",
    }
