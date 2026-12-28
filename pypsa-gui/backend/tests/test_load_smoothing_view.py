"""DC chain 09: the read-only views of a stored smoothing run (GK B S1, S2, S5, S6)."""

from __future__ import annotations

import csv
import io
import json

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
    monkeypatch.setattr(
        V.dc_hires_settings,
        "project_settings",
        lambda project_dir: (HS, SmoothingSettings()),
    )
    return tmp_path, n


def test_no_run_reads_none_and_serves_nothing(tmp_path):
    n = _network()
    assert V.state_view(tmp_path, n, RAMP, timezone=None) == {
        "state": "none",
        "message": V.NONE_WORDS,
    }
    for call in (
        lambda: V.window_view(tmp_path, n, 0, RAMP, timezone=None),
        lambda: V.export_csv(tmp_path, n, RAMP, timezone=None),
    ):
        with pytest.raises(V.RunNotCurrent) as err:
            call()
        assert err.value.state == "none"


def test_a_current_run_lists_its_windows_and_requirements(stored):
    path, n = stored
    out = V.state_view(path, n, RAMP, timezone=None)
    assert out["state"] == "current"
    assert [w["index"] for w in out["windows"]] == [0, 1]
    assert all(
        w["resolution_s"] == 0.2 and w["snapshot"].startswith("20")
        for w in out["windows"]
    )
    assert out["ramp_as_run"] == RAMP and out["requirements"]
    assert out["soc_band"] == [0.1, 0.9] and out["schedule_note"].startswith("s = 0")


@pytest.mark.parametrize("change", ["ramp", "spec", "unit", "hires_file"])
def test_anything_moved_reads_stale_and_withholds_every_figure(
    stored, monkeypatch, change
):
    path, n = stored
    ramp = RAMP
    if change == "ramp":
        ramp = RAMP + 1.0
    elif change == "spec":
        monkeypatch.setattr(V, "project_spec", lambda project_dir: _spec(it_mw=41.0))
    elif change == "unit":
        n.storage_units.at["smooth", "efficiency_store"] = 0.9
    else:
        (path / "dc_hires" / "manifest.json").write_text("{}")
    out = V.state_view(path, n, ramp, timezone=None)
    assert out == {
        "state": "stale",
        "reason": "inputs_changed",
        "message": V.STALE_WORDS,
        "ramp_as_run": out["ramp_as_run"],
    }
    assert set(out) == {"state", "reason", "message", "ramp_as_run"}
    for call in (
        lambda: V.window_view(path, n, 0, ramp, timezone=None),
        lambda: V.export_csv(path, n, ramp, timezone=None),
    ):
        with pytest.raises(V.RunNotCurrent) as err:
            call()
        assert err.value.state == "stale"


def test_a_run_whose_unit_is_gone_reads_stale(stored):
    path, n = stored
    n.storage_units[S.bess_roles.COLUMN] = ["generation_side"]
    assert V.state_view(path, n, RAMP, timezone=None)["state"] == "stale"


@pytest.mark.parametrize("index", [-1, 2, 10**6])
def test_a_window_outside_the_run_is_refused(stored, index):
    path, n = stored
    with pytest.raises(V.WindowOutOfRange):
        V.window_view(path, n, index, RAMP, timezone=None)


def test_a_long_window_is_thinned_to_the_cap(stored):
    path, n = stored
    w = V.window_view(path, n, 0, RAMP, timezone=None)
    assert w["points_total"] == 18000 and w["points"] == V.MAX_POINTS == 2000
    assert set(w["series"]) == {"time_s", *V.SERIES} and w["series"]["time_s"][0] == 0.0
    assert w["units"]["bess_mw"] == "MW" and "discharges" in w["bess_sign"]
    # poc + bess = load at every kept point (the controller's own identity)
    s = w["series"]
    assert all(
        abs(p + b - load) < 1e-4
        for p, b, load in zip(s["poc_mw"], s["bess_mw"], s["load_mw"])
    )


def test_thinning_pins_the_cap_and_keeps_the_ends_and_the_peaks():
    n = 10_000
    load = [float(i % 7) for i in range(n)]
    load[4321] = 99.0
    poc = [0.0] * n
    poc[777] = 55.0
    bess = [0.0] * n
    bess[9001] = -33.0  # the largest BESS power is a charge: kept by size
    cols = {
        "time_s": list(range(n)),
        "load_mw": load,
        "poc_mw": poc,
        "bess_mw": bess,
        "energy_mwh": [0.0] * n,
        "soc_pu": [0.5] * n,
    }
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
        for f in root.glob(
            "window-*.csv"
        ):  # the store swaps a new run in between the two reads
            f.unlink()
        return real(project_dir, name)

    monkeypatch.setattr(V, "_read_window", swapped)
    with pytest.raises(V.RunChanged):
        V.window_view(path, n, 0, RAMP, timezone=None)


def test_the_export_is_the_hourly_schedule_with_a_fixed_header(stored):
    path, n = stored
    rows = list(csv.reader(io.StringIO(V.export_csv(path, n, RAMP, timezone=None))))
    assert (
        tuple(rows[0])
        == V.EXPORT_HEADER
        == (
            "snapshot",
            "window",
            "load_mw",
            "bess_mw",
            "poc_mw",
            "ramp_as_run_mw_per_min",
        )
    )
    assert len(rows) == 3 and all(
        len(r) == 6 for r in rows
    )  # the header and one row per window hour
    assert [r[1] for r in rows[1:]] == ["job stop", "peak hour"]


@pytest.mark.parametrize("text", ["=1+1", "+cmd", "-2", "@SUM(A1)", "\tx"])
def test_a_label_a_spreadsheet_would_run_is_escaped(text):
    assert V.safe_cell(text) == "'" + text
    assert V.safe_cell("peak") == "peak" and V.safe_cell("") == ""


def test_the_export_escapes_a_window_label_that_starts_with_equals(stored, monkeypatch):
    path, n = stored
    rows = [
        {"snapshot": w["snapshot"], "event": "=HYPERLINK()"}
        for w in V.state_view(path, n, RAMP, timezone=None)["windows"]
    ]
    monkeypatch.setattr(V, "_hires_rows", lambda p: rows)
    labels = {
        r[1]
        for r in csv.reader(io.StringIO(V.export_csv(path, n, RAMP, timezone=None)))
        if r[1]
    }
    assert labels == {
        "'=HYPERLINK()",
        "window",
    }  # the header cell and the escaped label


def test_settings_default_is_what_the_run_stored(stored):
    path, n = stored
    assert V.state_view(path, n, RAMP, timezone=None)[
        "settings"
    ] == SmoothingSettings().model_dump(
        mode="json", exclude={"torsional_shaping"}
    )  # DC 08: stored only with bands


def test_a_ramp_that_still_matches_reads_current_and_echoes_the_ramp_as_run(stored):
    path, n = stored
    out = V.state_view(path, n, RAMP, timezone=None)
    assert out["state"] == "current" and out["ramp_as_run"] == RAMP
    assert V.stored_ramp(S.read_manifests(path)[0]) == RAMP


def test_a_changed_ramp_row_reads_stale_with_the_run_ramp_echoed(stored):
    path, n = stored
    out = V.state_view(path, n, RAMP * 2, timezone=None)
    assert (
        out["state"] == "stale"
        and out["reason"] == "inputs_changed"
        and out["ramp_as_run"] == RAMP
    )
    assert "requirements" not in out and "windows" not in out


def test_no_readable_ramp_is_never_current(stored):
    path, n = stored
    out = V.state_view(path, n, None, timezone=None)
    assert out == {
        "state": "stale",
        "reason": "ramp_unknown",
        "message": V.STALE_WORDS,
        "ramp_as_run": RAMP,
    }
    for call in (
        lambda: V.window_view(path, n, 0, None, timezone=None),
        lambda: V.export_csv(path, n, None, timezone=None),
    ):
        with pytest.raises(V.RunNotCurrent):
            call()


def test_the_export_header_carries_the_ramp_as_run(stored):
    path, n = stored
    rows = list(csv.reader(io.StringIO(V.export_csv(path, n, RAMP, timezone=None))))
    assert rows[0][-1] == "ramp_as_run_mw_per_min" and {r[-1] for r in rows[1:]} == {
        "2.0"
    }


@pytest.mark.parametrize(
    "limit, case, want", [(2.5, "grid", 2.5), (2.5, "islanded", None)]
)
def test_the_resolver_reads_the_ramp_rows_limit(monkeypatch, limit, case, want):
    from services.adequacy import grid_readiness as G

    monkeypatch.setattr(G, "_project_inputs", lambda *a: ("d", "n", "p", "c", False))
    monkeypatch.setattr(G, "_load_profile", lambda *a: ("prof", None))
    monkeypatch.setattr(G, "_Inputs", lambda *a: "inp")
    monkeypatch.setattr(G, "grid_case", lambda inp: case)
    monkeypatch.setattr(G, "_ramp_row", lambda inp: {"limit": limit, "source": "s"})
    assert G.connection_ramp("project") == want


@pytest.mark.parametrize(
    "limit, words",
    [
        (None, "The ramp limit could not be read: the stored study basis is invalid."),
        (
            0.0,
            "The ramp limit could not be read: a limit of 0 MW/min is not a finite number above 0.",
        ),
        (
            float("inf"),
            "The ramp limit could not be read: a limit of inf MW/min is not a finite number above 0.",
        ),
        (
            float("nan"),
            "The ramp limit could not be read: a limit of nan MW/min is not a finite number above 0.",
        ),
    ],
)
def test_a_ramp_that_cannot_be_read_is_named_never_none(monkeypatch, limit, words):
    """DC 40c R3: only an islanded project has no ramp; any other missing or unusable limit is named."""
    from services.adequacy import grid_readiness as G

    monkeypatch.setattr(G, "_project_inputs", lambda *a: ("d", "n", "p", "c", False))
    monkeypatch.setattr(G, "_load_profile", lambda *a: ("prof", None))
    monkeypatch.setattr(G, "_Inputs", lambda *a: "inp")
    monkeypatch.setattr(G, "grid_case", lambda inp: "grid")
    monkeypatch.setattr(
        G,
        "_ramp_row",
        lambda inp: {
            "limit": limit,
            "source": "The ramp limit could not be read: the stored study basis is invalid.",
        },
    )
    with pytest.raises(G.RampUnreadable) as err:
        G.connection_ramp("project")
    assert str(err.value) == words


def test_an_unreadable_project_names_its_ramp(monkeypatch):
    from services.adequacy import grid_readiness as G

    def boom(*a):
        raise ValueError("unreadable")

    monkeypatch.setattr(G, "_project_inputs", boom)
    with pytest.raises(G.RampUnreadable) as err:
        G.connection_ramp("project")
    assert (
        str(err.value)
        == "The ramp limit could not be read: the project's network cannot be read."
    )


def test_a_project_without_a_stored_spec_or_network_reads_stale(stored, monkeypatch):
    path, n = stored
    assert V.state_view(path, None, RAMP, timezone=None)["reason"] == "inputs_changed"
    monkeypatch.setattr(V, "project_spec", lambda project_dir: None)
    assert V.state_view(path, n, RAMP, timezone=None)["state"] == "stale"


def test_a_06_run_that_lost_its_windows_is_run_changed(stored, monkeypatch):
    path, n = stored
    monkeypatch.setattr(V, "_read", lambda p: {"windows": "gone"})
    with pytest.raises(V.RunChanged):
        V._hires_rows(path)


def test_06_and_07_disagreeing_on_their_windows_is_run_changed(stored, monkeypatch):
    path, n = stored
    seven, _ = S.read_manifests(path)
    six = {"windows": [{"snapshot": "x", "event": "e", "resolution_s": 1}]}
    monkeypatch.setattr(V, "_snapshot", lambda *a, **k: ("current", seven, six, None))
    with pytest.raises(V.RunChanged):
        V.state_view(path, n, RAMP, timezone=None)


def test_a_window_of_exactly_the_cap_is_served_whole():
    cols = {k: [0.0] * V.MAX_POINTS for k in ("time_s", *V.SERIES)}
    assert V.thin(cols) == list(range(V.MAX_POINTS))
    cols = {k: [0.0] * (V.MAX_POINTS + 1) for k in ("time_s", *V.SERIES)}
    assert len(V.thin(cols)) == V.MAX_POINTS


def test_a_current_run_echoes_the_06_settings(stored):
    path, n = stored
    out = V.state_view(path, n, RAMP, timezone=None)["load_settings"]
    assert out["seed"] == 5 and out["resolution_s"] == 0.2 and out["n_windows"] == 2


def test_a_window_of_3600_samples_with_the_peak_near_the_end_is_thinned_without_error():
    n = 3600
    load = [0.0] * n
    load[3598] = 9.0
    cols = {k: [0.0] * n for k in ("time_s", *V.SERIES)}
    cols["load_mw"] = load
    keep = V.thin(cols)
    assert len(keep) == V.MAX_POINTS and keep == sorted(set(keep))
    assert keep[0] == 0 and keep[-1] == n - 1 and 3598 in keep and max(keep) < n


def test_a_06_rerun_while_a_window_is_read_is_run_changed(stored, monkeypatch):
    path, n = stored
    real = V._read_window

    def rerun(project_dir, name):
        out = real(project_dir, name)
        (path / "dc_hires" / "manifest.json").write_text(
            "{}"
        )  # the 06 run is rewritten after the rows were read
        return out

    monkeypatch.setattr(V, "_read_window", rerun)
    with pytest.raises(V.RunChanged):
        V.window_view(path, n, 0, RAMP, timezone=None)


def test_a_non_finite_or_empty_cell_reads_as_null_never_nan(stored):
    path, n = stored
    root = path / "dc_hires" / "smoothing"
    name = V.current_manifest(path, n, RAMP, timezone=None)[1]["windows"][0]
    lines = (root / name).read_text().splitlines()
    cells = lines[1].split(",")
    cells[1], cells[2] = "nan", ""
    lines[1] = ",".join(cells)
    (root / name).write_text("\n".join(lines) + "\n")
    cols = V._read_window(path, name)
    assert cols["load_mw"][0] is None and cols["poc_mw"][0] is None
    assert cols["load_mw"][1] is not None
    out = V.window_view(path, n, 0, RAMP, timezone=None)
    assert out["series"]["load_mw"][0] is None
    import json

    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize(
    "change",
    ["load_setting", "smoothing_setting", "no_settings", "timezone", "unit_picked"],
)
def test_currency_is_decided_from_the_projects_inputs_not_the_runs_copy(
    stored, monkeypatch, change
):
    """DC 06b (GK B (98) 4): each project input moved on its own reads the run stale."""
    path, n = stored
    assert V.state_view(path, n, RAMP, timezone=None)["state"] == "current"
    tz = None
    settings = (HS, SmoothingSettings())
    if change == "load_setting":
        settings = (HS.model_copy(update={"seed": HS.seed + 1}), SmoothingSettings())
    elif change == "smoothing_setting":
        settings = (HS, SmoothingSettings(recovery_s=60.0))
    elif change == "no_settings":
        settings = None
    elif change == "timezone":
        tz = "Europe/Berlin"
    else:  # a second load-side unit sorted first: the run is not the one this unit would get
        n.add(
            "StorageUnit",
            "a_first",
            bus="ac",
            carrier="battery",
            p_nom=60.0,
            max_hours=1.0,
            efficiency_store=0.9,
            efficiency_dispatch=0.9,
        )
        n.storage_units.loc["a_first", S.bess_roles.COLUMN] = "load_side"
        n.storage_units.sort_index(inplace=True)
    monkeypatch.setattr(V.dc_hires_settings, "project_settings", lambda d: settings)
    out = V.state_view(path, n, RAMP, timezone=tz)
    assert (out["state"], out["reason"]) == ("stale", "inputs_changed")


def test_the_run_unit_is_the_first_scheduled_one(stored):
    _, n = stored
    assert V.run_unit(n) == "smooth"
    n.storage_units[S.bess_roles.COLUMN] = ["generation_side"]
    assert V.run_unit(n) is None


def test_a_moved_cod_year_reads_stale(stored, monkeypatch):
    """GK B (98): the basis snapshots are the spec's COD year; moving it reads the run stale."""
    from datetime import date

    path, n = stored
    moved = _spec()
    moved.phases[0].cod = date(2029, 1, 1)
    monkeypatch.setattr(V, "project_spec", lambda project_dir: moved)
    out = V.state_view(path, n, RAMP, timezone=None)
    assert (out["state"], out["reason"]) == ("stale", "inputs_changed")


def test_a_07_run_whose_06_manifest_is_gone_reads_stale(stored):
    path, n = stored
    (path / "dc_hires" / "manifest.json").unlink()
    out = V.state_view(path, n, RAMP, timezone=None)
    assert (out["state"], out["reason"]) == ("stale", "inputs_changed")


def test_an_unreadable_cooling_plant_is_refused_by_name(stored, monkeypatch):
    """Review: as `current_run` does (GK A S2-4), never read as stale."""
    from services.dc_cooling_plant import CoolingPlantUnreadable

    path, n = stored

    def unreadable(*a, **k):
        raise CoolingPlantUnreadable("plant", "cooling")

    monkeypatch.setattr(V, "inputs_digest", unreadable)
    with pytest.raises(CoolingPlantUnreadable):
        V.state_view(path, n, RAMP, timezone=None)


def _answers_of_one_run(monkeypatch, path, at):
    """After the ``at``-th read of the 07 manifest another run is stored whole; every later read sees that one."""
    man = path / "dc_hires" / "smoothing" / "manifest.json"
    real, reads = S._read, []

    def read(p):
        out = real(p)
        if p == man:
            reads.append(p)
            if len(reads) == at:
                other = json.loads(man.read_text())
                other.update(digest="another run", ramp_mw_per_min=RAMP * 7)
                man.write_text(json.dumps(other))
        return out

    monkeypatch.setattr(S, "_read", read)
    monkeypatch.setattr(V, "_read", read)
    return reads


def test_a_stale_view_echoes_the_ramp_of_the_run_it_judged(stored, monkeypatch):
    path, n = stored
    reads = _answers_of_one_run(monkeypatch, path, at=1)
    out = V.state_view(path, n, RAMP * 2, timezone=None)
    assert out["state"] == "stale" and out["ramp_as_run"] == RAMP
    assert len(reads) == 1


def test_a_current_view_is_read_once_so_a_new_run_cannot_split_it(stored, monkeypatch):
    path, n = stored
    before = V.state_view(path, n, RAMP, timezone=None)
    reads = _answers_of_one_run(monkeypatch, path, at=1)
    assert V.state_view(path, n, RAMP, timezone=None) == before
    assert len(reads) == 1
