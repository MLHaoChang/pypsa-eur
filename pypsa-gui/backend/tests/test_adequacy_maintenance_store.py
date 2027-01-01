"""DC study-chain 72 PR 2a: the maintenance windows sidecar, its routes, the
FMECA calendar block and the MC's read of it (GK A (55) M1–M7, GK B (99)
1–6)."""
# ruff: noqa: F811 -- imported pytest fixtures

from __future__ import annotations

import dataclasses
import errno
import hashlib
import json
import warnings
from dataclasses import dataclass, field
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from services.adequacy import maintenance as M
from services.adequacy import ram_inputs as R

VOLL = 10000.0
URL = "/api/results/fmeca/maintenance"


def _w(component="genset_1", start=100, end=148) -> dict:
    return {"component": component, "start_h": start, "end_h": end}


def _ok(_windows):
    return None


def _save(tmp_path, windows, expected=0, check=_ok, **kw):
    return R.save_windows(tmp_path, expected, windows, check, **kw)


def _kind(excinfo) -> str:
    return excinfo.value.kind


def test_saving_windows_ships_open():
    """DC chain 72 PR 2b: the MC models the windows and every view that does
    not discloses them, so the shipped gate is open (GK A (55) M1)."""
    assert R.MW_WRITES_OPEN is True


# ── The store ──────────────────────────────────────────────────────────────


def test_no_file_is_version_0_with_no_windows(tmp_path):
    assert R.load_windows(tmp_path) == R.StoredWindows(0, (), "")


def test_a_save_round_trips_sorted_and_bumps_the_version(tmp_path):
    s1 = _save(tmp_path, [_w("genset_2", 5, 9), _w("genset_1", 1, 2)])
    assert s1.version == 1
    assert s1.windows == (R.Window("genset_1", 1, 2), R.Window("genset_2", 5, 9))
    assert s1 == R.load_windows(tmp_path)
    assert len(s1.digest) == 64
    on_disk = json.loads((tmp_path / R.MW_FILE).read_text("utf-8"))
    assert on_disk == {
        "schema": 1,
        "version": 1,
        "windows": [_w("genset_1", 1, 2), _w("genset_2", 5, 9)],
    }
    s2 = _save(tmp_path, [], expected=1)
    assert (s2.version, s2.windows) == (2, ())


def test_the_same_windows_in_another_order_write_nothing(tmp_path):
    s1 = _save(tmp_path, [_w("genset_1", 1, 2), _w("genset_2", 5, 9)])
    mtime = (tmp_path / R.MW_FILE).stat().st_mtime_ns
    s2 = _save(tmp_path, [_w("genset_2", 5, 9), _w("genset_1", 1, 2)], expected=1)
    assert s2 == s1 and s2.version == 1
    assert (tmp_path / R.MW_FILE).stat().st_mtime_ns == mtime


@pytest.mark.parametrize("expected", [0, 2])
def test_a_stale_expected_version_is_409_and_writes_nothing(tmp_path, expected):
    _save(tmp_path, [_w()])
    raw = (tmp_path / R.MW_FILE).read_bytes()
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_w(start=0)], expected=expected)
    assert (_kind(e), e.value.status) == ("mw_version_changed", 409)
    assert e.value.detail()["current_version"] == 1
    assert (tmp_path / R.MW_FILE).read_bytes() == raw


@pytest.mark.parametrize(
    "body",
    [
        {"expected": -1},
        {"expected": True},
        {"expected": 1.0},
        {"replace_unreadable": "yes"},
    ],
)
def test_a_bad_version_or_flag_is_mw_body_invalid(tmp_path, body):
    with pytest.raises(R.RamInputError) as e:
        R.save_windows(
            tmp_path,
            body.get("expected", 0),
            [],
            _ok,
            replace_unreadable=body.get("replace_unreadable", False),
        )
    assert (_kind(e), e.value.status) == ("mw_body_invalid", 422)


@pytest.mark.parametrize(
    ("raw", "kind"),
    [
        ({"x": 1}, "mw_body_invalid"),
        ([["genset_1", 0, 1]], "mw_body_invalid"),
        ([{**_w(), "extra": 1}], "mw_body_invalid"),
        ([{"component": "genset_1", "start_h": 0}], "mw_body_invalid"),
        ([_w(component="")], "mw_component_invalid"),
        ([_w(component=" ")], "mw_component_invalid"),
        ([_w(component=3)], "mw_component_invalid"),
        ([_w(component="c" * (R.MAX_MEMBER + 1))], "mw_component_invalid"),
        ([_w(start=True, end=5)], "mw_window_invalid"),
        ([_w(start=1.0, end=5)], "mw_window_invalid"),
        ([_w(start=-1, end=5)], "mw_window_invalid"),
        ([_w(start=5, end=5)], "mw_window_invalid"),
        ([_w(start=6, end=5)], "mw_window_invalid"),
        ([_w(start=0, end=R.YEAR_H + 1)], "mw_window_invalid"),
        ([_w(start=0, end="9")], "mw_window_invalid"),
        ([_w(start=i, end=i + 1) for i in range(R.MAX_WINDOWS + 1)], "mw_too_many"),
        (
            [_w(start=i, end=i + 1) for i in range(R.MAX_PER_COMPONENT + 1)],
            "mw_too_many_for_component",
        ),
    ],
)
def test_each_shape_refusal_has_its_literal_kind(tmp_path, raw, kind):
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, raw)
    assert type(e.value) is R.RamInputError
    assert (_kind(e), e.value.status) == (kind, 422)
    assert not (tmp_path / R.MW_FILE).exists()


def test_the_limits_themselves_are_accepted(tmp_path):
    full_year = [_w(start=0, end=R.YEAR_H)]
    assert _save(tmp_path, full_year).windows == (R.Window("genset_1", 0, R.YEAR_H),)
    twelve = [_w(start=i, end=i + 1) for i in range(R.MAX_PER_COMPONENT)]
    assert len(_save(tmp_path, twelve, expected=1).windows) == R.MAX_PER_COMPONENT
    hundred = [
        _w(component=f"c{i // 10}", start=i, end=i + 1) for i in range(R.MAX_WINDOWS)
    ]
    assert len(_save(tmp_path, hundred, expected=2).windows) == R.MAX_WINDOWS


def test_the_check_runs_before_anything_is_written(tmp_path):
    def refuse(windows):
        assert windows == (R.Window("genset_1", 100, 148),)
        raise M.MaintenanceError("mw_window_overlap", "no")

    with pytest.raises(M.MaintenanceError):
        _save(tmp_path, [_w()], check=refuse)
    assert not (tmp_path / R.MW_FILE).exists()


def test_the_store_refuses_every_write_while_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "MW_WRITES_OPEN", False)
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_w()])
    assert (_kind(e), e.value.status) == ("mw_writes_closed", 409)
    assert not (tmp_path / R.MW_FILE).exists()


def test_the_gate_is_read_under_the_lock_at_write_time(tmp_path, monkeypatch):
    """GK A (55) M1: a gate closed after the check, before the write, still
    refuses: it is read in the locked section, never before it."""

    def close_then_ok(_windows):
        monkeypatch.setattr(R, "MW_WRITES_OPEN", False)

    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_w()], check=close_then_ok)
    assert _kind(e) == "mw_writes_closed"


def test_the_groups_are_never_closed_by_the_windows_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "MW_WRITES_OPEN", False)
    g = {"name": "gas", "kind": "gas_supply", "members": ["a", "b"], "beta": 0.1}
    assert R.save_groups(tmp_path, 0, [g], _ok).version == 1


@pytest.mark.parametrize(
    ("data", "kind", "status"),
    [
        (b"\xff\xfe", "mw_sidecar_unreadable", 422),
        (b"{not json", "mw_sidecar_unreadable", 422),
        (b"[1]", "mw_sidecar_unreadable", 422),
        (b'{"schema": 1, "windows": []}', "mw_sidecar_unreadable", 422),
        (b'{"schema": 1, "version": 1, "windows": 3}', "mw_sidecar_unreadable", 422),
        (
            b'{"schema": 1, "version": 1, "windows": [{"component": "a"}]}',
            "mw_sidecar_unreadable",
            422,
        ),
        (
            b'{"schema": 2, "version": 1, "windows": []}',
            "mw_sidecar_schema_unknown",
            409,
        ),
        (
            b'{"schema": true, "version": 1, "windows": []}',
            "mw_sidecar_schema_unknown",
            409,
        ),
        (b'{"version": 1, "windows": []}', "mw_sidecar_schema_unknown", 409),
        (b"[" * 100000, "mw_sidecar_unreadable", 422),
    ],
)
def test_a_file_it_cannot_read_refuses_with_its_kind(tmp_path, data, kind, status):
    (tmp_path / R.MW_FILE).write_bytes(data)
    with pytest.raises(R.RamInputError) as e:
        R.load_windows(tmp_path)
    assert (_kind(e), e.value.status) == (kind, status)
    assert "windows" in e.value.message and "groups" not in e.value.message
    # A save over it is refused with the same kind, and writes nothing...
    with pytest.raises(R.RamInputError) as e2:
        _save(tmp_path, [_w()], expected=1)
    assert _kind(e2) == kind
    assert (tmp_path / R.MW_FILE).read_bytes() == data
    # ...unless it says so: then it is version 1.
    s = _save(tmp_path, [_w()], expected=1, replace_unreadable=True)
    assert (s.version, s.windows) == (1, (R.Window("genset_1", 100, 148),))


def test_replace_unreadable_over_a_readable_file_is_409(tmp_path):
    _save(tmp_path, [_w()])
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [], expected=1, replace_unreadable=True)
    assert (_kind(e), e.value.detail()["current_version"]) == ("mw_version_changed", 1)


def test_a_busy_lock_is_409_mw_busy(tmp_path, monkeypatch):
    import contextlib

    from harness import durable

    @contextlib.contextmanager
    def busy(*_a, **_k):
        raise TimeoutError("busy")
        yield

    monkeypatch.setattr(durable, "file_lock", busy)
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_w()])
    assert (_kind(e), e.value.status) == ("mw_busy", 409)
    assert "windows" in e.value.message


def test_a_lock_linked_outside_the_folder_is_409_mw_lock_unsafe(tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / R.LOCK_FILE).symlink_to(outside / "lock")
    with pytest.raises(R.RamInputError) as e:
        _save(proj, [_w()])
    assert (_kind(e), e.value.status) == ("mw_lock_unsafe", 409)
    assert "windows' lock file" in e.value.message
    assert not (proj / R.MW_FILE).exists()


@pytest.mark.parametrize(
    ("exc", "words"),
    [
        (PermissionError(errno.EACCES, "denied", "/secret/path"), "not writable"),
        (FileNotFoundError(errno.ENOENT, "gone", "/secret/path"), "missing"),
        (OSError(errno.ENOSPC, "full", "/secret/path"), "disk is full"),
        (OSError(errno.EIO, "io", "/secret/path"), "refused the write"),
    ],
)
def test_an_os_error_on_the_write_is_503_mw_write_failed(
    tmp_path, monkeypatch, exc, words
):
    def fail(*_a, **_k):
        raise exc

    monkeypatch.setattr(R, "atomic_write_text", fail)
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_w()])
    detail = e.value.detail()
    assert (detail["error_kind"], e.value.status) == ("mw_write_failed", 503)
    assert words in detail["message"] and "windows" in detail["message"]
    assert detail["cause"] == type(exc).__name__
    assert "/secret" not in json.dumps(detail)


def test_groups_and_windows_keep_their_own_versions(tmp_path):
    """GK B (99) 2: one lock, two files, two versions."""
    g = {"name": "gas", "kind": "gas_supply", "members": ["a", "b"], "beta": 0.1}
    assert R.save_groups(tmp_path, 0, [g], _ok).version == 1
    assert _save(tmp_path, [_w()]).version == 1
    assert R.save_groups(tmp_path, 1, [], _ok).version == 2
    assert _save(tmp_path, [], expected=1).version == 2
    assert _save(tmp_path, [_w()], expected=2).version == 3
    assert R.load_groups(tmp_path).version == 2
    assert R.load_windows(tmp_path).version == 3
    with pytest.raises(R.RamInputError) as e:
        R.save_groups(tmp_path, 3, [], _ok)
    assert _kind(e) == "cc_version_changed"


def test_the_groups_kinds_and_words_are_unchanged(tmp_path):
    (tmp_path / R.CC_FILE).write_bytes(b"{not json")
    with pytest.raises(R.RamInputError) as e:
        R.load_groups(tmp_path)
    assert e.value.detail() == {
        "error_kind": "cc_sidecar_unreadable",
        "message": "The saved common-cause groups cannot be read (not JSON). "
        "Replace them to go on.",
    }


# ── The engine's kinds (E1) ────────────────────────────────────────────────


@pytest.fixture(scope="module")
def dc_network():
    from project_templates import eh_templates as T

    n = T.BUILDERS["eh_datacenter"]()
    # The servers alone, as pinned; the template marks its cooling too (``test_critical_load``).
    n.loads["eh_critical"] = False
    return n


@pytest.fixture(scope="module")
def dc_model(dc_network):
    from services.adequacy import rbd

    return rbd.template_rbd(dc_network)


@pytest.mark.parametrize(
    ("windows", "kind"),
    [
        ({"nope": [(0, 1)]}, "mw_component_not_in_diagram"),
        ({"genset_1": [(0, 9000)]}, "mw_window_invalid"),
        ({"genset_1": [(0, 10), (5, 20)]}, "mw_window_overlap"),
    ],
)
def test_each_engine_refusal_has_its_literal_kind(dc_model, windows, kind):
    with pytest.raises(M.MaintenanceError) as e:
        M.calendar_availability(dc_model, windows, (), hours=R.YEAR_H, support={})
    assert _kind(e) == kind


def test_the_support_refusals_keep_their_kinds(dc_model):
    from services.adequacy import ram

    with pytest.raises(M.MaintenanceError) as e:
        M.calendar_availability(dc_model, {}, (), support=None)
    assert _kind(e) == "mw_support_invalid"
    both = {
        "genset_1": ram.Support(
            planned_hours_per_year=10.0, planned_events_per_year=1.0
        )
    }
    with pytest.raises(M.MaintenanceError) as e:
        M.calendar_availability(dc_model, {"genset_1": [(0, 5)]}, (), support=both)
    assert _kind(e) == "mw_support_both"
    with pytest.raises(M.MaintenanceError) as e:
        M.calendar_availability(dc_model, {}, (), hours=0, support={})
    assert _kind(e) == "mw_horizon_invalid"


# ── Currency (GK A (55) M4, GK B (99) 1) ──────────────────────────────────


def test_no_windows_file_leaves_the_basis_byte_identical(tmp_path):
    basis = R.inputs_basis(R.load_groups(tmp_path), R.load_windows(tmp_path))
    assert basis == {"adequacy_common_cause.json": ""}
    assert json.dumps(basis, sort_keys=True) == '{"adequacy_common_cause.json": ""}'


def test_a_windows_file_adds_its_digest(tmp_path):
    _save(tmp_path, [_w()])
    raw = (tmp_path / R.MW_FILE).read_bytes()
    basis = R.inputs_basis(R.load_groups(tmp_path), R.load_windows(tmp_path))
    assert basis == {
        R.CC_FILE: "",
        "adequacy_maintenance.json": hashlib.sha256(raw).hexdigest(),
    }
    assert R.inputs_changed(tmp_path, basis) is False


def test_a_legacy_basis_reads_stale_once_a_windows_file_exists(tmp_path):
    legacy = {R.CC_FILE: ""}
    assert R.inputs_changed(tmp_path, legacy) is False
    # Saving no windows over none writes no file: still current.
    _save(tmp_path, [])
    assert not (tmp_path / R.MW_FILE).exists()
    assert R.inputs_changed(tmp_path, legacy) is False
    _save(tmp_path, [_w()])
    assert R.inputs_changed(tmp_path, legacy) is True


def test_an_edit_a_delete_or_an_unreadable_file_reads_stale(tmp_path):
    _save(tmp_path, [_w()])
    basis = R.inputs_basis(R.load_groups(tmp_path), R.load_windows(tmp_path))
    # An identical save keeps it current.
    _save(tmp_path, [_w()], expected=1)
    assert R.inputs_changed(tmp_path, basis) is False
    _save(tmp_path, [_w(start=0)], expected=1)
    assert R.inputs_changed(tmp_path, basis) is True
    (tmp_path / R.MW_FILE).unlink()
    assert R.inputs_changed(tmp_path, basis) is True
    (tmp_path / R.MW_FILE).write_bytes(b"{not json")
    assert R.inputs_changed(tmp_path, basis) is True
    (tmp_path / R.MW_FILE).unlink()
    (tmp_path / R.MW_FILE).mkdir()
    assert R.inputs_changed(tmp_path, basis) is True
    assert R.inputs_changed(tmp_path, {R.CC_FILE: ""}) is True


def test_study_state_reads_a_run_stale_after_a_windows_edit(tmp_path, monkeypatch):
    from services import dirty_state, study_state

    monkeypatch.setattr(dirty_state, "revision", lambda: 7)
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda r: False)
    rec = {
        "status": "done",
        "network_revision": 7,
        "project_dir": str(tmp_path),
        study_state.FRESHNESS_KEY: study_state.FRESHNESS_STUDY_BASIS,
        "ram_inputs_basis": R.inputs_basis(R.load_groups(tmp_path)),
    }
    assert study_state.edited_since(rec) is False
    _save(tmp_path, [_w()])
    assert study_state.edited_since(rec) is True
    rec["ram_inputs_basis"] = R.inputs_basis(
        R.load_groups(tmp_path), R.load_windows(tmp_path)
    )
    assert study_state.edited_since(rec) is False
    _save(tmp_path, [_w()], expected=1)
    assert study_state.edited_since(rec) is False
    _save(tmp_path, [_w(end=149)], expected=1)
    assert study_state.edited_since(rec) is True


def test_a_windows_edit_leaves_every_study_basis_as_it_was(tmp_path):
    """GK A (55) M4 / GK B (99) 1: the windows are a RAM input, never a solve
    sidecar or part of a study's basis."""
    from services import solve_capture
    from services.adequacy import front_runner

    assert R.MW_FILE not in solve_capture.sidecars()
    before = front_runner.study_basis(tmp_path)
    _save(tmp_path, [_w()])
    assert front_runner.study_basis(tmp_path) == before


# ── Hours on the network's snapshots (GK A (55) M3) ───────────────────────


def _hoy(idx):
    return R._step_starts(idx, np.ones(len(idx)))[0]


def test_hour_of_year_counts_from_1_january():
    idx = pd.date_range("2030-01-01", periods=8760, freq="h")
    assert (_hoy(idx) == np.arange(8760)).all()


def test_a_mid_year_start_maps_by_timestamp_not_by_index():
    idx = pd.date_range("2030-07-01", periods=3, freq="h")
    assert _hoy(idx).tolist() == [4344, 4345, 4346]


def test_a_two_year_horizon_repeats_each_window():
    idx = pd.date_range("2030-01-01", periods=2 * 8760, freq="h")
    hoy = _hoy(idx)
    assert (hoy[:8760] == hoy[8760:]).all()


def test_29_february_reads_as_28_february():
    leap = pd.date_range("2028-02-28", periods=72, freq="h")
    hoy = _hoy(leap)
    feb28 = (31 + 27) * 24
    assert hoy[:24].tolist() == list(range(feb28, feb28 + 24))
    assert hoy[24:48].tolist() == list(range(feb28, feb28 + 24))  # Feb 29
    assert hoy[48] == feb28 + 24  # 1 March, as in a common year
    common = pd.date_range("2030-03-01", periods=1, freq="h")
    assert _hoy(common)[0] == hoy[48]


@pytest.mark.parametrize(
    "idx",
    [
        pd.DatetimeIndex(["2030-01-01 00:00", "2030-01-01 01:00", "2030-01-01 03:00"]),
        pd.RangeIndex(4),
        pd.DatetimeIndex([]),
    ],
)
def test_snapshots_with_a_gap_or_without_dates_refuse(idx):
    with pytest.raises(M.MaintenanceError) as e:
        _hoy(idx)
    assert _kind(e) == "mw_horizon_not_hourly"


def test_a_multi_period_index_reads_its_timesteps():
    ts = pd.date_range("2030-01-01", periods=3, freq="h")
    idx = pd.MultiIndex.from_arrays([[2030] * 3, ts])
    assert _hoy(idx).tolist() == [0, 1, 2]


# ── The fleet (GK A (55) E4/E6) ────────────────────────────────────────────


@dataclass(frozen=True)
class _Inputs:
    units: tuple
    residual: np.ndarray
    weights: np.ndarray
    planned_out: tuple = field(default=())


def _fleet(hours=48):
    units = tuple(SimpleNamespace(name=n) for n in ("genset_1", "genset_2"))
    return _Inputs(units, np.zeros(hours), np.ones(hours))


def _snaps(hours=48, start="2030-01-01"):
    return pd.date_range(start, periods=hours, freq="h")


def test_no_windows_leave_the_fleet_as_it_is():
    inputs = _fleet()
    out, block = R.apply_windows_to_fleet(inputs, (), _snaps(), {"genset_1"})
    assert out is inputs
    assert block == {"applied": [], "not_in_fleet": [], "summary": ""}


def test_a_window_on_a_fleet_unit_is_its_planned_outage():
    windows = R.parse_windows([_w("genset_2", 10, 13), _w("genset_2", 40, 41)])
    out, block = R.apply_windows_to_fleet(_fleet(), windows, _snaps())
    ((i, mask),) = out.planned_out
    assert i == 1
    assert np.flatnonzero(mask).tolist() == [10, 11, 12, 40]
    assert block == {
        "applied": ["genset_2"],
        "not_in_fleet": [],
        "summary": "2 of 2 maintenance windows modelled",
    }


def test_a_window_on_an_element_the_fleet_does_not_sample_is_not_applied():
    windows = R.parse_windows([_w("site_transformer", 0, 5), _w("genset_1", 0, 5)])
    out, block = R.apply_windows_to_fleet(
        _fleet(), windows, _snaps(), {"site_transformer"}
    )
    assert [i for i, _m in out.planned_out] == [0]
    assert block["not_in_fleet"] == ["site_transformer"]
    # GK A (56) G4: the clause only with an element the MC does not sample.
    assert block["summary"] == (
        "1 of 2 maintenance windows modelled. Windows on elements the MC does not "
        "sample as units (storage, feeders) are not modelled, and storage stays fully "
        "credited"
    )
    from services.adequacy.mc_loop_runner import _with_maintenance

    assert _with_maintenance({"verdict": "meets"}, block) == {
        "verdict": "meets",
        "maintenance_modelled": block["summary"],
    }
    _out, all_in = R.apply_windows_to_fleet(
        _fleet(),
        R.parse_windows([_w("genset_1", 0, 5)]),
        _snaps(),
        {"site_transformer"},
    )
    assert all_in["summary"] == "1 of 1 maintenance windows modelled"


def test_windows_follow_the_snapshots_hour_of_year():
    # Starting 2 January: hour 24 of the year is the first snapshot.
    windows = R.parse_windows([_w("genset_1", 24, 26)])
    out, _ = R.apply_windows_to_fleet(_fleet(), windows, _snaps(start="2030-01-02"))
    assert np.flatnonzero(out.planned_out[0][1]).tolist() == [0, 1]


def test_a_component_the_network_lost_refuses_naming_every_one():
    """GK A (55) E6: never a smaller calendar. Filtering to the components
    that still exist would run; this refuses."""
    windows = R.parse_windows([_w("gone_a"), _w("gone_b"), _w("genset_1")])
    with pytest.raises(M.MaintenanceError) as e:
        R.apply_windows_to_fleet(_fleet(), windows, _snaps(), {"site_transformer"})
    assert _kind(e) == "mw_component_not_in_diagram"
    assert "“gone_a”" in str(e.value) and "“gone_b”" in str(e.value)


def test_a_study_whose_hours_differ_from_the_snapshots_refuses():
    windows = R.parse_windows([_w("genset_1", 0, 5)])
    with pytest.raises(M.MaintenanceError) as e:
        R.apply_windows_to_fleet(_fleet(hours=47), windows, _snaps(48))
    assert _kind(e) == "mw_horizon_not_hourly"


# ── FMECA (GK A (55) E3, M5) ───────────────────────────────────────────────


def _payload(n, windows=(), groups=()):
    from services.adequacy.fmea_sweep_runner import build_fmeca_payload

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_fmeca_payload(
            n,
            SimpleNamespace(voll=VOLL),
            sweep_record=None,
            groups=groups,
            windows=windows,
        )


def test_fmeca_without_windows_is_unchanged(dc_network, monkeypatch):
    from tests import _fmeca_master_pin as pin
    from tests._outage_data_before import with_former_outage_data

    pin.former_gas_line(monkeypatch)
    body = _payload(with_former_outage_data(dc_network))
    assert "maintenance" not in body
    # The same recording as in test_adequacy_ram_inputs: no windows is master.
    assert pin.digest(body) == pin.MASTER_SHA256


def test_fmeca_adds_the_calendar_block_and_keeps_the_stationary_rows(
    dc_network, dc_model
):
    from services.adequacy.fmea_sweep_runner import MAINTENANCE_TEXT

    windows = R.parse_windows([_w("genset_1", 100, 148), _w("site_transformer", 0, 24)])
    plain = _payload(dc_network)
    body = _payload(dc_network, windows)
    cal = body.pop("maintenance")
    assert body == plain  # rows and system_availability are stationary
    a, overlap = M.calendar_availability(
        dc_model,
        {"genset_1": [(100, 148)], "site_transformer": [(0, 24)]},
        (),
        hours=R.YEAR_H,
        support={},
    )
    assert cal == {
        "availability": a,
        "overlap_h": overlap,
        "maintenance_h": 72,
        "windows": 2,
        "text": MAINTENANCE_TEXT,
    }
    assert a < plain["system_availability"]
    assert "stationary" in MAINTENANCE_TEXT


def test_fmeca_refuses_a_window_on_a_component_the_network_lost(dc_network):
    windows = R.parse_windows([_w("genset_9"), _w("genset_1")])
    with pytest.raises(M.MaintenanceError) as e:
        _payload(dc_network, windows)
    assert _kind(e) == "mw_component_not_in_diagram"
    assert "“genset_9”" in str(e.value)


def test_the_xlsx_carries_the_calendar_note(dc_network):
    import io

    from openpyxl import load_workbook

    from services.adequacy.fmea_sweep_runner import MAINTENANCE_TEXT, fmeca_workbook

    body = _payload(dc_network, R.parse_windows([_w()]))
    about = load_workbook(io.BytesIO(fmeca_workbook(body)))["About"]
    rows = {r[0]: r[1] for r in about.iter_rows(values_only=True)}
    assert rows["Calendar note"] == MAINTENANCE_TEXT
    assert rows["Calendar availability"] == body["maintenance"]["availability"]
    plain = load_workbook(io.BytesIO(fmeca_workbook(_payload(dc_network))))["About"]
    assert "Calendar note" not in {r[0] for r in plain.iter_rows(values_only=True)}


# ── Routes (GK B (99)) ─────────────────────────────────────────────────────


@pytest.fixture
def ram_dir(tmp_path, monkeypatch):
    import routers.results as rr

    monkeypatch.setattr(rr, "_ram_project_dir", lambda: tmp_path)
    return tmp_path


def _install(client, install_network, n):
    install_network(n.copy())
    cfg = client.get("/api/simulation/solver_config").json()
    cfg.update(voll=VOLL)
    assert client.put("/api/simulation/solver_config", json=cfg).status_code == 200


def _put(client, windows, expected=0, **kw):
    return client.put(
        URL, json={"expected_version": expected, "windows": windows, **kw}
    )


def test_routes_round_trip_and_feed_fmeca(client, install_network, dc_network, ram_dir):
    _install(client, install_network, dc_network)
    body = client.get(URL).json()
    assert {
        k: body[k] for k in ("version", "windows", "unknown_components", "saved")
    } == {
        "version": 0,
        "windows": [],
        "unknown_components": [],
        "saved": True,
    }
    assert (body["horizon_h"], body["max_windows"], body["max_per_component"]) == (
        8760,
        R.MAX_WINDOWS,
        R.MAX_PER_COMPONENT,
    )
    assert "365-day year" in body["hours_of"]
    assert {"name": "genset_1", "why": None} in body["candidates"]
    assert "maintenance" not in client.get("/api/results/fmeca").json()
    r = _put(client, [_w()])
    assert r.status_code == 200, r.text
    assert r.json() == {"version": 1, "windows": [_w()]}
    assert client.get(URL).json()["windows"] == [_w()]
    f = client.get("/api/results/fmeca")
    assert f.status_code == 200
    assert f.json()["maintenance"]["windows"] == 1


def test_the_put_refuses_while_the_gate_is_closed(
    client, install_network, dc_network, ram_dir, monkeypatch
):
    monkeypatch.setattr(R, "MW_WRITES_OPEN", False)
    _install(client, install_network, dc_network)
    r = _put(client, [_w()])
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "mw_writes_closed",
    )
    assert not (ram_dir / R.MW_FILE).exists()


def test_put_answers_each_kind(client, install_network, dc_network, ram_dir):
    _install(client, install_network, dc_network)
    cases = [
        ({"expected_version": 0, "windows": "x"}, 422, "mw_body_invalid"),
        ({"expected_version": "0", "windows": []}, 422, "mw_body_invalid"),
        ({"expected_version": 0, "windows": [_w(end=9000)]}, 422, "mw_window_invalid"),
        (
            {
                "expected_version": 0,
                "windows": [_w(start=0, end=10), _w(start=5, end=20)],
            },
            422,
            "mw_window_overlap",
        ),
        (
            {"expected_version": 0, "windows": [_w("nope")]},
            422,
            "mw_component_not_in_diagram",
        ),
        ({"expected_version": 3, "windows": []}, 409, "mw_version_changed"),
    ]
    for body, status, kind in cases:
        r = client.put(URL, json=body)
        assert (r.status_code, r.json()["detail"]["error_kind"]) == (status, kind), body
    assert client.put(URL, json={"windows": [], "x": 1}).status_code == 422
    assert not (ram_dir / R.MW_FILE).exists()


def test_put_runs_the_engine_with_the_stored_groups(
    client, install_network, dc_network, ram_dir
):
    """The check is the engine's calendar with the project's groups: a
    stored group the network no longer admits refuses the save by its kind,
    never a 500."""
    _install(client, install_network, dc_network)
    g = {
        "name": "gas",
        "kind": "gas_supply",
        "members": ["genset_1", "nope"],
        "beta": 0.1,
    }
    R.save_groups(ram_dir, 0, [g], _ok)
    r = _put(client, [_w()])
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        422,
        "cc_member_not_in_diagram",
    )


def test_an_unexpected_value_error_in_the_diagram_is_mw_diagram_invalid(
    client, install_network, dc_network, ram_dir, monkeypatch
):
    """GK B (99) 3: every other ValueError on the PUT path is a 4xx kind."""
    _install(client, install_network, dc_network)

    def bad(*_a, **_k):
        raise ValueError("q outside [0, 1]")

    monkeypatch.setattr(M, "calendar_availability", bad)
    r = _put(client, [_w()])
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        422,
        "mw_diagram_invalid",
    )


def test_without_a_diagram_both_routes_are_mw_no_diagram(
    client, install_network, ram_dir
):
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b")
    install_network(n)
    r = client.get(URL)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (422, "mw_no_diagram")
    r = _put(client, [_w()])
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (422, "mw_no_diagram")


def test_put_without_a_project_folder_is_409(
    client, install_network, dc_network, monkeypatch
):
    import routers.results as rr

    monkeypatch.setattr(rr, "_ram_project_dir", lambda: None)
    _install(client, install_network, dc_network)
    r = _put(client, [_w()])
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "mw_no_project_folder",
    )
    assert client.get(URL).json()["saved"] is False


def test_an_unreadable_file_reads_409_or_422_never_500(
    client, install_network, dc_network, ram_dir
):
    _install(client, install_network, dc_network)
    (ram_dir / R.MW_FILE).write_bytes(b"{not json")
    for r in (client.get(URL), client.get("/api/results/fmeca")):
        assert (r.status_code, r.json()["detail"]["error_kind"]) == (
            422,
            "mw_sidecar_unreadable",
        )
    assert (
        _put(client, [_w()]).json()["detail"]["error_kind"] == "mw_sidecar_unreadable"
    )
    r = _put(client, [_w()], replace_unreadable=True)
    assert r.status_code == 200 and r.json()["version"] == 1
    (ram_dir / R.MW_FILE).write_text(
        json.dumps({"schema": 9, "version": 1, "windows": []})
    )
    r = client.get(URL)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "mw_sidecar_schema_unknown",
    )


def test_get_names_components_the_network_lost_and_fmeca_refuses(
    client, install_network, dc_network, ram_dir
):
    """GK B (99) 4: a stored window naming a deleted component is flagged by
    the GET and refuses the FMECA by name; a PUT naming it is refused, and
    the same PUT without it saves the rest."""
    _install(client, install_network, dc_network)
    _save(ram_dir, [_w("genset_2"), _w("genset_1")])
    assert client.get(URL).json()["unknown_components"] == []
    n2 = dc_network.copy()
    n2.generators.rename(index={"genset_2": "genset_2b"}, inplace=True)
    _install(client, install_network, n2)
    assert client.get(URL).json()["unknown_components"] == ["genset_2"]
    r = client.get("/api/results/fmeca")
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        422,
        "mw_component_not_in_diagram",
    )
    assert "genset_2" in r.json()["detail"]["message"]
    r = _put(client, [_w("genset_2"), _w("genset_1", 0, 5)], expected=1)
    assert r.json()["detail"]["error_kind"] == "mw_component_not_in_diagram"
    r = _put(client, [_w("genset_1", 0, 5)], expected=1)
    assert r.status_code == 200 and r.json()["version"] == 2
    assert client.get("/api/results/fmeca").status_code == 200


def test_a_viewer_cannot_write_the_windows(world, as_user):
    from services.project_write_gate import KIND

    viewer = as_user(world["viewer"])
    assert viewer.post(f"/api/projects/{world['project']}/activate").status_code == 200
    r = viewer.put(URL, json={"expected_version": 0, "windows": [_w()]})
    assert r.status_code == 403 and r.json()["detail"]["error_kind"] == KIND, r.text
    assert not (world["path"] / R.MW_FILE).exists()


def test_a_non_holder_cannot_write_the_windows(
    _auth_db, seeded_identity, foreign_locked_project, tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient

    import main
    import routers.results as rr
    from tests.conftest import attach_session

    monkeypatch.setattr(rr, "_ram_project_dir", lambda: tmp_path)
    _engine, session_local = _auth_db
    with TestClient(main.app) as c:
        client = attach_session(c, session_local, seeded_identity["user_id"])
        r = client.put(URL, json={"expected_version": 0, "windows": []})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "project_locked"
    assert not (tmp_path / R.MW_FILE).exists()


from tests.test_results_study_foreign_lock import foreign_locked_project  # noqa: E402,F401
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: E402,F401

# ── Carried with the project ───────────────────────────────────────────────


def test_the_windows_survive_a_bundle_round_trip(
    client, api_project, project_storage_dir
):
    import io
    import zipfile

    name = api_project("mw-bundle")
    _save(project_storage_dir(name), [_w()])
    raw = (project_storage_dir(name) / R.MW_FILE).read_bytes()
    r = client.get(f"/api/projects/{name}/bundle")
    assert r.status_code == 200
    assert R.MW_FILE in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    r = client.post(
        "/api/projects/import_bundle?name=mw-bundle-in",
        files={"file": ("b.pypsaproj.zip", r.content, "application/zip")},
    )
    assert r.status_code in (200, 201), r.text
    dest = project_storage_dir("mw-bundle-in")
    assert (dest / R.MW_FILE).read_bytes() == raw


def test_the_windows_survive_a_save_as(client, api_project, project_storage_dir):
    name = api_project("mw-save")
    _save(project_storage_dir(name), [_w()])
    raw = (project_storage_dir(name) / R.MW_FILE).read_bytes()
    r = client.post(
        "/api/projects/mw-save-copy", params={"force": True, "rebind": True}
    )
    assert r.status_code == 200, r.text
    assert (project_storage_dir("mw-save-copy") / R.MW_FILE).read_bytes() == raw


def test_the_windows_survive_a_scenario_fork(client, api_project, project_storage_dir):
    name = api_project("mw-fork")
    _save(project_storage_dir(name), [_w()])
    raw = (project_storage_dir(name) / R.MW_FILE).read_bytes()
    r = client.post(f"/api/projects/{name}/scenarios", json={"name": "mw-fork-child"})
    assert r.status_code in (200, 201), r.text
    assert (project_storage_dir("mw-fork-child") / R.MW_FILE).read_bytes() == raw


def test_a_template_build_carries_no_windows(tmp_path):
    from project_templates import eh_templates as T

    for tid in T.TEMPLATE_META:
        out = tmp_path / tid
        out.mkdir()
        T.write_sidecars(out, tid)
        assert not (out / R.MW_FILE).exists(), tid


def test_the_standby_and_placement_refusals_carry_their_kinds():
    """GK A (55) E1/M7: every MaintenanceError branch answers with its own
    literal kind (the messages are pinned in test_adequacy_maintenance)."""
    from services.adequacy import rbd
    from tests.test_adequacy_maintenance import MTTR, Q, C

    def kind(fn):
        with pytest.raises(M.MaintenanceError) as e:
            fn()
        return e.value.kind

    sb = rbd.Series("s", (rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)),))
    beside = rbd.Parallel(
        "p", (C("X", Q, MTTR), rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)))
    )
    pair = rbd.Parallel("p", (C("A", Q, MTTR), C("B", Q, MTTR)))
    stress = np.ones(10)
    cases = {
        "mw_component_refused": lambda: M.calendar_availability(
            sb, {"A": [(0, 5)]}, support={}
        ),
        "mw_redundant_standby": lambda: M.calendar_availability(
            beside, {"X": [(0, 5)]}, support={}
        ),
        "mw_stress_invalid": lambda: M.place_maintenance(pair, {"A": 2}, np.array([])),
        "mw_step_invalid": lambda: M.place_maintenance(
            pair, {"A": 2}, stress, step_h=0
        ),
        "mw_duration_invalid": lambda: M.place_maintenance(pair, {"A": 11}, stress),
        "mw_placement_impossible": lambda: M.place_maintenance(
            pair, {"A": 6, "B": 6}, stress
        ),
    }
    assert {k: kind(fn) for k, fn in cases.items()} == {k: k for k in cases}
    assert (
        kind(lambda: M.place_maintenance(sb, {"A": 2}, stress))
        == "mw_component_refused"
    )
    assert (
        kind(lambda: M.place_maintenance(pair, {"Z": 2}, stress))
        == "mw_component_not_in_diagram"
    )


# ── The MC's planned outages (GK A (55) M2) ───────────────────────────────


def _units():
    from services.adequacy.copt import CoptUnit

    return (
        CoptUnit("a", 10.0, 0.05, mttr_hours=10.0),
        CoptUnit("b", 20.0, 0.1, mttr_hours=24.0),
        CoptUnit("c", 5.0, 0.0, mttr_hours=10.0),
    )


def test_draws_outside_the_windows_are_bit_identical():
    from services.adequacy import mc

    H = 200
    mask_b = np.zeros(H, dtype=bool)
    mask_b[50:80] = True
    mask_c = np.zeros(H, dtype=bool)
    mask_c[10:12] = True
    plain = mc.sample_capacity(_units(), H, 64, 7)
    out = mc.sample_capacity(_units(), H, 64, 7, planned_out=((1, mask_b), (2, mask_c)))
    keep = ~(mask_b | mask_c)
    assert np.array_equal(plain[:, keep], out[:, keep])
    # In the window the unit gives nothing, whatever its forced state.
    b_alone = mc.sample_capacity(_units(), H, 64, 7, exclude=frozenset({0, 2}))
    assert np.array_equal(out[:, mask_b], plain[:, mask_b] - b_alone[:, mask_b])
    # The q = 0 unit takes no draw, in or out of its window.
    assert np.array_equal(out[:, 10:12], plain[:, 10:12] - 5.0)


def test_an_empty_plan_is_the_plain_sampler():
    from services.adequacy import mc

    assert np.array_equal(
        mc.sample_capacity(_units(), 50, 16, 3),
        mc.sample_capacity(_units(), 50, 16, 3, planned_out=()),
    )


def test_a_mask_of_the_wrong_length_refuses():
    from services.adequacy import mc

    with pytest.raises(ValueError, match="mask has shape"):
        mc.sample_capacity(_units(), 50, 4, 3, planned_out=((0, np.zeros(49, bool)),))


def test_a_pocket_unit_in_a_window_leaves_its_pockets_part_too():
    from services.adequacy import mc

    H = 60
    mask = np.zeros(H, dtype=bool)
    mask[20:30] = True
    acc, (part,) = mc._sample_capacity(
        _units(), H, 32, 5, groups=(frozenset({1}),), planned_out=((1, mask),)
    )
    assert not part[mask].any()
    plain_acc, (plain_part,) = mc._sample_capacity(
        _units(), H, 32, 5, groups=(frozenset({1}),)
    )
    assert np.array_equal(part[~mask], plain_part[~mask])
    assert np.array_equal(acc[~mask], plain_acc[~mask])


def test_simulate_applies_the_plan_and_none_is_bit_identical():
    from services.adequacy import mc

    H = 300
    inputs = mc.MCInputs(
        units=_units(),
        residual=np.full(H, 20.0),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        nyears=H / 8760.0,
    )
    base = mc.mc_adequacy(inputs, draws=64, seed=1)
    same = mc.mc_adequacy(dataclasses.replace(inputs, planned_out=()), draws=64, seed=1)
    assert (
        base["lole_hours"] == same["lole_hours"] and base["eue_mwh"] == same["eue_mwh"]
    )
    mask = np.zeros(H, dtype=bool)
    mask[100:200] = True
    out = mc.mc_adequacy(
        dataclasses.replace(inputs, planned_out=((1, mask),)),
        draws=64,
        seed=1,
    )
    assert out["lole_hours"] > base["lole_hours"]


def test_a_zero_capacity_candidate_has_no_credit_with_windows_present():
    from services.adequacy import elcc
    from tests.test_adequacy_mc_pockets_gk import _elcc_inputs

    inputs = _elcc_inputs()
    mask = np.zeros(400, dtype=bool)
    mask[100:150] = True
    with_plan = dataclasses.replace(inputs, planned_out=((0, mask), (1, mask)))
    row = elcc.elcc_of_removal(
        with_plan, nameplate_mw=0.0, seed=1, draws=32, exclude=frozenset({1})
    )
    assert row["elcc_mw"] == 0.0


def test_the_elcc_key_hashes_the_plan_only_when_there_is_one():
    from services.adequacy import elcc as E
    from tests.test_adequacy_ram_inputs import BASELINE_KEY_NO_GROUPS, _fleet

    kw = dict(draws=8, seed=0, cov_target=1.0, max_draws=64, batch=8)
    inputs = _fleet(["a", "b", "c", "d"])
    assert E.baseline_key(inputs, **kw) == BASELINE_KEY_NO_GROUPS
    assert E.baseline_key(dataclasses.replace(inputs, planned_out=()), **kw) == (
        BASELINE_KEY_NO_GROUPS
    )
    m1 = np.zeros(8, dtype=bool)
    m1[2:4] = True
    m2 = np.zeros(8, dtype=bool)
    m2[2:5] = True
    keys = {
        E.baseline_key(dataclasses.replace(inputs, planned_out=p), **kw)
        for p in (((0, m1),), ((1, m1),), ((0, m2),), ((0, m1), (1, m1)))
    }
    assert len(keys) == 4 and BASELINE_KEY_NO_GROUPS not in keys


# ── The fleet MC run (GK A (55) E4/E5/E7) ──────────────────────────────────


def test_an_mc_run_reads_the_windows_and_reads_stale_after_an_edit(
    client, install_network, session_ctx
):
    import pathlib

    from tests.test_adequacy_mc_endpoint import COV, DRAWS, SEED, _network, _poll

    install_network(_network())
    r = client.post("/api/projects/mw-mc", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    d = pathlib.Path(session_ctx(client).storage_dir)

    def post():
        return client.post(
            "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
        )

    def run():
        r = post()
        assert r.status_code == 200, r.text
        body = _poll(client)
        assert body["status"] == "done", body
        return body

    base = run()
    # No windows file. By hand as in test_adequacy_ram_inputs: 0.19 x 24 h.
    res = base["result"]
    assert "maintenance" not in res
    alone = res["metrics"]["lole_hours"]
    assert alone == pytest.approx(4.56, rel=0.15)
    assert res["metrics"]["eue_mwh"] == pytest.approx(196.8, rel=0.15)
    assert "maintenance_modelled" not in (res["goal"] or {})
    assert base["edited_since_study"] is False
    _save(d, [_w("g1", 0, 12)])
    # A run made before the first save reads stale (no file → a file).
    assert client.get("/api/results/mc").json()["edited_since_study"] is True
    body = run()
    res = body["result"]
    assert res["maintenance"] == {
        "applied": ["g1"],
        "not_in_fleet": [],
        "summary": "1 of 1 maintenance windows modelled",
    }
    if res["goal"] is not None:
        assert (
            res["goal"]["maintenance_modelled"] == "1 of 1 maintenance windows modelled"
        )
    assert res["metrics"]["lole_hours"] > alone
    assert body["edited_since_study"] is False
    # An identical save writes nothing, so the run stays current.
    assert _save(d, [_w("g1", 0, 12)], expected=1).version == 1
    assert client.get("/api/results/mc").json()["edited_since_study"] is False
    _save(d, [_w("g1", 0, 13)], expected=1)
    assert client.get("/api/results/mc").json()["edited_since_study"] is True
    # A renamed component refuses the run by name (never a smaller calendar).
    _save(d, [_w("g9", 0, 5)], expected=2)
    r = post()
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "mw_component_not_in_diagram"
    assert "g9" in r.json()["detail"]["message"]
    # A file it cannot read refuses by its kind, never a run without it.
    (d / R.MW_FILE).write_bytes(b"{not json")
    r = post()
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        422,
        "mw_sidecar_unreadable",
    )


def test_the_routes_are_409_while_a_gated_write_runs(
    client, install_network, dc_network, ram_dir, monkeypatch
):
    """GK B (98) 2, inherited: the network is read under the context's write
    epoch, so a gated write in flight is 409 ``network_busy``, never a read
    of a half-written network. (No other-org case: the routes act on the
    caller's own active project, never a named one.)"""
    from services import network_read

    _install(client, install_network, dc_network)

    def busy(ctx, fn):
        raise network_read.NetworkBusy()

    monkeypatch.setattr(network_read, "ctx_read", busy)
    r = client.get(URL)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (409, "network_busy")
    r = _put(client, [_w()])
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (409, "network_busy")
    assert not (ram_dir / R.MW_FILE).exists()


def test_a_window_holds_under_a_common_cause_shock():
    """GK A (55) M2: the window applies after the shock, so a unit in both
    is out in its window and follows the shock outside it."""
    from services.adequacy import common_cause as cc
    from services.adequacy import mc
    from services.adequacy.common_cause import CommonCauseGroup

    H = 120
    base = mc.MCInputs(
        units=_units()[:2],
        residual=np.zeros(H),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
    )
    shocked = cc.mc_inputs(
        base, [CommonCauseGroup("gas", "gas_supply", ("a", "b"), 0.3)]
    )
    mask = np.zeros(H, dtype=bool)
    mask[30:60] = True
    kw = dict(common_cause=shocked.common_cause)
    plain = mc.sample_capacity(shocked.units, H, 64, 9, **kw)
    out = mc.sample_capacity(shocked.units, H, 64, 9, planned_out=((1, mask),), **kw)
    assert np.array_equal(out[:, ~mask], plain[:, ~mask])
    a_alone = mc.sample_capacity(shocked.units, H, 64, 9, exclude=frozenset({1}), **kw)
    assert np.array_equal(out[:, mask], a_alone[:, mask])


def test_a_run_with_no_project_folder_reads_no_windows():
    """No project folder: the fleet, an empty block and the basis as given,
    without touching a file (mutant: ``if not project_dir`` → False)."""
    from services.adequacy.mc_loop_runner import _maintenance

    inputs, basis = object(), {"k": "v"}
    out, block, out_basis = _maintenance(None, inputs, None, basis)
    assert out is inputs and out_basis is basis
    assert block == {"applied": [], "not_in_fleet": [], "summary": ""}


def test_the_goal_reads_as_it_was_with_no_windows():
    """No windows: the goal block gains no ``maintenance_modelled`` line
    (mutant: ``not block["summary"]`` dropped)."""
    from services.adequacy.mc_loop_runner import _with_maintenance

    goal = {"met": True}
    assert _with_maintenance(goal, {"summary": ""}) is goal
    assert _with_maintenance(None, {"summary": "1 of 1"}) is None
    assert _with_maintenance(goal, {"summary": "1 of 1"}) == {
        "met": True,
        "maintenance_modelled": "1 of 1",
    }


# ── PR 2b: stored, not modelled here; review notes on 2a ─────────────────


def test_a_failed_write_leaves_the_stored_file_byte_identical(tmp_path, monkeypatch):
    """GK B (100) on 2a: after ``mw_write_failed`` the saved windows are
    exactly what they were."""
    _save(tmp_path, [_w()])
    before = (tmp_path / R.MW_FILE).read_bytes()

    def fail(*_a, **_k):
        raise OSError(errno.EIO, "io")

    monkeypatch.setattr(R, "atomic_write_text", fail)
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_w(), _w("genset_2")], expected=1)
    assert _kind(e) == "mw_write_failed"
    assert (tmp_path / R.MW_FILE).read_bytes() == before


def test_the_maintenance_note_counts_windows_and_is_none_without_them(tmp_path):
    assert R.maintenance_note(None) is None
    assert R.maintenance_note(tmp_path) is None
    (tmp_path / R.MW_FILE).write_text(
        json.dumps({"schema": R.SCHEMA, "version": 1, "windows": []})
    )
    assert R.maintenance_note(tmp_path) is None
    (tmp_path / R.MW_FILE).unlink()
    _save(tmp_path, [_w()])
    assert R.maintenance_note(tmp_path) == (
        "1 maintenance window stored, not modelled here"
    )
    _save(tmp_path, [_w(), _w("genset_2", 0, 5)], expected=1)
    note = R.maintenance_note(tmp_path)
    assert note == "2 maintenance windows stored, not modelled here"
    # Counts only: no component, no hours (GK A (55) C7).
    assert "genset" not in note and "100" not in note
    assert R.mw_note_field(note) == {"maintenance_note": note}
    assert R.mw_note_field(None) == {}


@pytest.mark.parametrize("body", [b"{", json.dumps({"schema": 99}).encode()])
def test_an_unreadable_windows_file_is_disclosed_never_dropped(tmp_path, body):
    (tmp_path / R.MW_FILE).write_bytes(body)
    assert R.maintenance_note(tmp_path) == (
        "maintenance windows stored, not modelled here "
        "(the saved windows cannot be read)"
    )


def test_window_components_match_exactly_never_casefolded():
    """GK A (55) 1b C5: a window names an element by its exact name (PyPSA
    names are case-sensitive), so "Genset_1" is its own component and the
    group casefold rule does not reach the windows."""
    windows = R.parse_windows([_w("genset_1", 0, 5), _w("Genset_1", 10, 15)])
    assert [w.component for w in windows] == ["Genset_1", "genset_1"]
    with pytest.raises(M.MaintenanceError) as e:
        R.missing_components(windows, {"genset_1"})
    assert e.value.kind == "mw_component_not_in_diagram"
    assert "“Genset_1”" in str(e.value)


def test_copt_names_stored_windows_in_its_assumptions(
    client, install_network, dc_network, ram_dir
):
    from services.adequacy.run_assumptions import maintenance_row

    _install(client, install_network, dc_network)
    before = client.get("/api/results/copt")
    assert before.status_code == 200, before.text
    assert before.json()["assumptions"] == []
    assert _put(client, [_w()]).status_code == 200
    after = client.get("/api/results/copt")
    assert after.status_code == 200, after.text
    a, b = after.json(), before.json()
    assert a.pop("assumptions") == [
        maintenance_row("1 maintenance window stored, not modelled here")
    ]
    b.pop("assumptions")
    assert a == b


def test_the_workbook_fmea_sheet_says_the_windows_are_not_modelled(
    dc_network, tmp_path
):
    import contextlib

    from services.results_workbook import views_adequacy as V

    run = SimpleNamespace(
        network=dc_network,
        cfg=SimpleNamespace(voll=VOLL),
        context=SimpleNamespace(storage_dir=tmp_path),
    )
    lock = contextlib.nullcontext
    table, plain = V._fmeca(run, {}, lock)
    assert "maintenance" not in plain
    _save(tmp_path, [_w()])
    table2, noted = V._fmeca(run, {}, lock)
    assert noted == plain + " FMECA: 1 maintenance window stored, not modelled here."
    assert table2.frame.equals(table.frame)


def test_a_put_saves_on_the_shipped_gate_and_the_mc_applies_it(
    client, install_network, dc_network, session_ctx
):
    """GK A (56) G5: with the gate as shipped, a PUT saves and the next
    fleet MC applies the window and records the file in its basis."""
    import pathlib

    from tests.test_adequacy_mc_endpoint import _poll

    _install(client, install_network, dc_network)
    r = client.post("/api/projects/mw-put-mc", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    d = pathlib.Path(session_ctx(client).storage_dir)
    r = _put(client, [_w("genset_1", 0, 24)])
    assert r.status_code == 200, r.text
    r = client.post("/api/results/mc", json={"draws": 64, "seed": 1, "cov_target": 1.0})
    assert r.status_code == 200, r.text
    body = _poll(client)
    assert body["status"] == "done", body
    assert body["result"]["maintenance"]["applied"] == ["genset_1"]
    assert body["ram_inputs_basis"][R.MW_FILE] == R.load_windows(d).digest


def test_window_candidates_speak_of_windows_and_group_words_stay(dc_network):
    """GK B (100) 5: the windows' candidate reasons are their own words; the
    groups' are exactly as before (pinned literally)."""
    from services.adequacy import common_cause, rbd

    model = rbd.template_rbd(dc_network)
    groups = R.member_candidates(model)
    windows = R.member_candidates(model, for_windows=True)
    assert [c["name"] for c in windows] == [c["name"] for c in groups]
    standby = common_cause.standby_members(model.root)
    for g, w in zip(groups, windows):
        if g["why"] is None:
            assert w["why"] is None
        elif g["name"] in standby:
            assert g["why"] == (
                "is in a standby block, which cannot model a shared failure "
                "or a planned outage yet"
            )
            assert w["why"] == R.WINDOW_STANDBY
        else:
            assert g["why"] == "has no failure data, so its reliability is unknown"
            assert w["why"] == R.WINDOW_NO_DATA
        assert "group" not in (w["why"] or "")


def test_window_candidates_cover_each_reason():
    from services.adequacy import rbd

    def comp(name, q=0.01):
        return rbd.Component(name, q=q, mttr_hours=8.0)

    sb = rbd.Standby("sb", comp("run"), comp("spare"))
    model = SimpleNamespace(
        root=rbd.Series("site", (comp("a"), comp("nodata", 1.0), sb))
    )
    assert R.member_candidates(model, for_windows=True) == [
        {"name": "a", "why": None},
        {"name": "nodata", "why": R.WINDOW_NO_DATA},
        {"name": "run", "why": R.WINDOW_STANDBY},
        {"name": "spare", "why": R.WINDOW_STANDBY},
    ]
    standby = (
        "is in a standby block, which cannot model a shared failure "
        "or a planned outage yet"
    )
    assert R.member_candidates(model) == [
        {"name": "a", "why": None},
        {"name": "nodata", "why": "has no failure data, so its reliability is unknown"},
        {"name": "run", "why": standby},
        {"name": "spare", "why": standby},
    ]


def _wb_run(network, tmp_path):
    return SimpleNamespace(
        network=network,
        cfg=SimpleNamespace(voll=VOLL),
        context=SimpleNamespace(storage_dir=tmp_path),
    )


def test_the_workbook_names_windows_on_a_refused_diagram_and_an_unreadable_file(
    dc_network, tmp_path
):
    """Both refusal branches keep the windows' note; an unreadable file (its
    real bytes, no patched reader) is a named note, never a 500 (GK B (100) 3)."""
    import contextlib

    import pypsa

    from services.results_workbook import views_adequacy as V

    lock = contextlib.nullcontext
    _save(tmp_path, [_w()])
    tail = " FMECA: 1 maintenance window stored, not modelled here."
    table, note = V._fmeca(_wb_run(pypsa.Network(), tmp_path), {}, lock)
    assert table is None and note.startswith("FMECA: no reliability-block diagram")
    assert note.endswith(tail)
    (tmp_path / R.CC_FILE).write_text(
        json.dumps(
            {
                "schema": R.SCHEMA,
                "version": 1,
                "groups": [
                    {
                        "name": "x",
                        "kind": "gas_supply",
                        "members": ["genset_1", "gone"],
                        "beta": 0.1,
                    }
                ],
            }
        )
    )
    table, note = V._fmeca(_wb_run(dc_network, tmp_path), {}, lock)
    assert table is None and note.startswith("FMECA: not shown")
    assert note.endswith(tail)
    (tmp_path / R.CC_FILE).unlink()
    (tmp_path / R.MW_FILE).write_bytes(b"{")
    table, note = V._fmeca(_wb_run(dc_network, tmp_path), {}, lock)
    assert table is not None
    assert note.endswith(
        " FMECA: maintenance windows stored, not modelled here "
        "(the saved windows cannot be read)."
    )


#: Every module that reads or writes the windows' "not modelled here" note
#: (GK A (56) G1): a new caller fails the guard below until it is listed
#: here with its disclosure and its tests.
NOTE_CALLERS = {
    ("services/adequacy/copt_endpoint.py", "maintenance_note"),
    # DC chain 72 PR 2d: /fmea_modes (live file for live rows), describe_front
    # and review_eh_study (the record's own note), each a disclosure only.
    ("services/adequacy/copt_endpoint.py", "mw_note_field"),
    ("services/adequacy/front_words.py", "mw_note_field"),
    ("services/adequacy/eh_review.py", "mw_note_field"),
    # E4-13: only whether windows are stored, for a "met" kept from before the loops counted them. No disclosure.
    ("services/adequacy/engine_revision.py", "maintenance_note"),
    ("services/adequacy/private_study.py", "maintenance_note"),
    ("services/adequacy/private_study.py", "mw_note_field"),
    ("services/adequacy/eh_study.py", "mw_note_field"),
    ("services/adequacy/front_runner.py", "maintenance_note"),
    ("services/adequacy/front_runner.py", "mw_note_field"),
    ("services/study_chain/ram_stage.py", "maintenance_note"),
    ("services/study_chain/ram_stage.py", "mw_note_field"),
    ("services/results_workbook/views_adequacy.py", "maintenance_note"),
    # The integrated design: the note keeps every figure undecided.
    ("services/integrated_design/engine.py", "maintenance_note"),
}


def test_every_maintenance_note_caller_is_listed():
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    found = set()
    for top in ("services", "routers", "harness"):
        for path in (root / top).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    f = node.func
                    name = getattr(f, "id", None) or getattr(f, "attr", None)
                    if name in ("maintenance_note", "mw_note_field"):
                        found.add((path.relative_to(root).as_posix(), name))
    assert found == NOTE_CALLERS


def test_chat_study_report_carries_a_loop_records_maintenance_note():
    """GK B (100) 6: the chat study report forwards each loop record whole
    (``study_report._sections``), so the record's counts-only note reaches
    chat as it is, and a record without one gains no key."""
    from services.adequacy import study_report

    note = "1 maintenance window stored, not modelled here"
    records = {
        "coupling_loop": {"status": "done", "maintenance_note": note},
        "margin_loop": {"status": "done"},
    }
    rows = {r["id"]: r for r in study_report._sections(lambda s: records.get(s))}
    assert rows["coupling_loop"]["payload"]["maintenance_note"] == note
    assert "maintenance_note" not in rows["margin_loop"]["payload"]
