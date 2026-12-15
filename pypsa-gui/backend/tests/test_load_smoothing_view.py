"""DC chain 09: the read-only views of a stored smoothing run (GK B S1, S2, S5, S6)."""

from __future__ import annotations

import csv
import io

import pytest

from models.load_smoothing import SmoothingSettings
from services.solver import load_smoothing_store as S
from services.solver import load_smoothing_view as V
from tests.test_load_smoothing_store import HS, RAMP, _network, _spec, _store, hires  # noqa: F401


@pytest.fixture
def stored(tmp_path, hires, monkeypatch):  # noqa: F811
    n = _network()
    _store(tmp_path, hires, n)
    monkeypatch.setattr(V, "project_spec", lambda project_dir: _spec())
    return tmp_path, n


def test_no_run_reads_none_and_serves_nothing(tmp_path):
    n = _network()
    assert V.state_view(tmp_path, n) == {"state": "none", "message": V.NONE_WORDS}
    for call in (lambda: V.window_view(tmp_path, n, 0), lambda: V.export_csv(tmp_path, n)):
        with pytest.raises(V.RunNotCurrent) as err:
            call()
        assert err.value.state == "none"


def test_a_current_run_lists_its_windows_and_requirements(stored):
    path, n = stored
    out = V.state_view(path, n)
    assert out["state"] == "current"
    assert [w["index"] for w in out["windows"]] == [0, 1]
    assert all(w["resolution_s"] == 0.2 and w["snapshot"].startswith("20") for w in out["windows"])
    assert out["ramp_mw_per_min"] == RAMP and out["requirements"]
    assert out["soc_band"] == [0.1, 0.9] and out["schedule_note"].startswith("s = 0")


@pytest.mark.parametrize("change", ["ramp", "spec", "unit", "hires_file"])
def test_anything_moved_reads_stale_and_withholds_every_figure(stored, monkeypatch, change):
    path, n = stored
    ramp = None
    if change == "ramp":
        ramp = RAMP + 1.0
    elif change == "spec":
        monkeypatch.setattr(V, "project_spec", lambda project_dir: _spec(it_mw=41.0))
    elif change == "unit":
        n.storage_units.at["smooth", "efficiency_store"] = 0.9
    else:
        (path / "dc_hires" / "manifest.json").write_text("{}")
    assert V.state_view(path, n, ramp) == {"state": "stale", "message": V.STALE_WORDS}
    for call in (lambda: V.window_view(path, n, 0, ramp), lambda: V.export_csv(path, n, ramp)):
        with pytest.raises(V.RunNotCurrent) as err:
            call()
        assert err.value.state == "stale"


def test_a_run_whose_unit_is_gone_reads_stale(stored):
    path, n = stored
    n.storage_units[S.bess_roles.COLUMN] = ["generation_side"]
    assert V.state_view(path, n)["state"] == "stale"


@pytest.mark.parametrize("index", [-1, 2, 10**6])
def test_a_window_outside_the_run_is_refused(stored, index):
    path, n = stored
    with pytest.raises(V.WindowOutOfRange):
        V.window_view(path, n, index)


def test_a_long_window_is_thinned_to_the_cap(stored):
    path, n = stored
    w = V.window_view(path, n, 0)
    assert w["points_total"] == 18000 and w["points"] == V.MAX_POINTS == 2000
    assert set(w["series"]) == {"time_s", *V.SERIES} and w["series"]["time_s"][0] == 0.0
    assert w["units"]["bess_mw"] == "MW" and "discharges" in w["bess_sign"]
    # poc + bess = load at every kept point (the controller's own identity)
    s = w["series"]
    assert all(abs(p + b - load) < 1e-4 for p, b, load in zip(s["poc_mw"], s["bess_mw"], s["load_mw"]))


def test_thinning_pins_the_cap_and_keeps_the_ends_and_the_peaks():
    n = 10_000
    load = [float(i % 7) for i in range(n)]
    load[4321] = 99.0
    poc = [0.0] * n
    poc[777] = 55.0
    bess = [0.0] * n
    bess[9001] = -33.0  # the largest BESS power is a charge: kept by size
    cols = {"time_s": list(range(n)), "load_mw": load, "poc_mw": poc, "bess_mw": bess,
            "energy_mwh": [0.0] * n, "soc_pu": [0.5] * n}
    keep = V.thin(cols)
    assert len(keep) == V.MAX_POINTS == 2000
    assert keep == sorted(set(keep)) and keep[0] == 0 and keep[-1] == n - 1
    assert {4321, 777, 9001} <= set(keep)
    short = {k: v[:1500] for k, v in cols.items()}
    assert V.thin(short) == list(range(1500))


def test_a_read_racing_a_new_run_gets_run_changed_never_mixed_data(stored, monkeypatch):
    path, n = stored
    root = path / "dc_hires" / "smoothing"
    real = V._read_window

    def swapped(project_dir, name):
        for f in root.glob("window-*.csv"):  # the store swaps a new run in between the two reads
            f.unlink()
        return real(project_dir, name)

    monkeypatch.setattr(V, "_read_window", swapped)
    with pytest.raises(V.RunChanged):
        V.window_view(path, n, 0)


def test_the_export_is_the_hourly_schedule_with_a_fixed_header(stored):
    path, n = stored
    rows = list(csv.reader(io.StringIO(V.export_csv(path, n))))
    assert tuple(rows[0]) == V.EXPORT_HEADER == ("snapshot", "window", "load_mw", "bess_mw", "poc_mw")
    assert len(rows) == 3 and all(len(r) == 5 for r in rows)  # the header and one row per window hour
    assert [r[1] for r in rows[1:]] == ["job stop", "peak hour"]


@pytest.mark.parametrize("text", ["=1+1", "+cmd", "-2", "@SUM(A1)", "\tx"])
def test_a_label_a_spreadsheet_would_run_is_escaped(text):
    assert V.safe_cell(text) == "'" + text
    assert V.safe_cell("peak") == "peak" and V.safe_cell("") == ""


def test_the_export_escapes_a_window_label_that_starts_with_equals(stored, monkeypatch):
    path, n = stored
    rows = [{"snapshot": w["snapshot"], "event": "=HYPERLINK()"} for w in V.state_view(path, n)["windows"]]
    monkeypatch.setattr(V, "_hires_rows", lambda p: rows)
    labels = {r[1] for r in csv.reader(io.StringIO(V.export_csv(path, n))) if r[1]}
    assert labels == {"'=HYPERLINK()", "window"}  # the header cell and the escaped label


def test_settings_default_is_what_the_run_stored(stored):
    path, n = stored
    assert V.state_view(path, n)["settings"] == SmoothingSettings().model_dump(mode="json")
