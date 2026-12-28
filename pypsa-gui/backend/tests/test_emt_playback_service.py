"""DC 50 PR-2: the load playback and the study-chain record in the EMT packs, through the real `_psse_bundles`.

One campus run is made once and its project folder copied into every test's own project; a test changes the stored
runs, the marker or the metadata and writes the bundles again.
"""

# ruff: noqa: F811
from __future__ import annotations

import csv
import io
import json
import pathlib
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.handoff import emt_playback as PLAY
from models.dc_hires_spec import HiresLoadSettings
from models.load_smoothing import SmoothingSettings
from services import campus_electrical_service as ce
from services import dc_hires_load as H
from services import dc_hires_settings, project_registry, study_chain, study_solve
from services import dc_load_profile as P
from services import emt_playback as E
from services.adequacy import grid_readiness
from services.provenance_graph import runs
from services.pypsa_service import PyPSAService
from services.solver import bess_roles
from services.solver import load_smoothing as L
from services.solver import load_smoothing_store as S
from services.study_chain import record as R
from services.user_timeseries import (
    _backup_network_ts_to_user_ts,
    _serialize_user_ts,
)
from tests import test_campus_electrical_service as _ces
from tests.test_campus_island_hours_run import _island_campus, _run
from tests.test_campus_island_tables import _sidecar
from tests.test_load_smoothing_store import _spec

hub, user_and_db = _ces.hub, _ces.user_and_db

SETTINGS = HiresLoadSettings(seed=5, n_windows=2, resolution_s=1.0)
OTHER = HiresLoadSettings(seed=6, n_windows=2, resolution_s=1.0)
UNIT = "bess"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return {"at": tmp_path_factory.mktemp("built") / "project"}


@pytest.fixture
def site(hub, built):
    """The campus project after one Run, with a load-side battery: no marker and no study chain yet."""
    root = project_registry.project_dir(hub)
    if not built["at"].is_dir():
        n = pypsa.Network(str(root / "network.nc"))
        n.storage_units[bess_roles.COLUMN] = ["load_side"]
        n.generators_t.p_max_pu = n.generators_t.p[["pv"]] / 20.0
        n.export_to_netcdf(str(root / "network.nc"))
        _sidecar(hub)
        _island_campus(hub)
        _run(hub)
        shutil.copytree(root, built["at"])
    else:
        shutil.rmtree(root)
        shutil.copytree(built["at"], root)
        manifest = root / "campus_electrical" / "run" / "campus_manifest.json"
        made = json.loads(manifest.read_text())
        made["network_path"] = str(root / "network.nc")
        manifest.write_text(json.dumps(made))
    return SimpleNamespace(row=hub, root=root, run=ce.campus_dir(hub) / "run")


def _marker(site, settings=SETTINGS, smoothing=None, spec=None):
    """The template marker of a data-centre project: its load and the settings its runs are made with."""
    (site.root / "eh_template.json").write_text(
        json.dumps(
            {
                "template": "eh_datacenter",
                "ledger": [],
                P.META_KEY: {"spec": (spec or _spec()).model_dump(mode="json")},
                dc_hires_settings.KEY: dc_hires_settings._encode(
                    settings, smoothing or SmoothingSettings(), False
                ),
            }
        )
    )


def _generate(site, settings=SETTINGS, smoothing=None, smooth=True):
    """The project's 06 run and, with ``smooth``, its 07 run, stored as the Generate route stores them."""
    _marker(site, settings, smoothing)
    smoothing = smoothing or SmoothingSettings()
    hires = H.generate_windows(_spec(), settings)
    H.store_windows(site.root, hires)
    if not smooth:
        return hires, None
    ramp = grid_readiness.connection_ramp(site.row)
    unit = S._unit_params(pypsa.Network(str(site.root / "network.nc")), UNIT)
    env = P.dynamic_envelope(_spec())
    run = L.smooth_windows(
        hires.windows,
        smoothing,
        ramp_mw_per_min=ramp,
        envelope=env,
        unit_efficiency=(unit["efficiency_store"], unit["efficiency_dispatch"]),
    )
    rows = L.requirements(run, active_hours=4000)
    load = pd.Series({w.snapshot: w.hourly_mw for w in run.windows}).sort_index()
    digest = S.run_digest(
        hires.digest, smoothing, ramp, unit, [w.resolution_s for w in hires.windows]
    )
    S.store_run(
        site.root,
        run,
        rows,
        L.reconcile(rows, env, ramp),
        L.hourly_schedule(run, load),
        digest,
    )
    return hires, digest


def _bundles(site) -> dict:
    """The real step, then its status."""
    ce._psse_bundles(site.run, site.row)
    return json.loads((site.run / ce.PSSE_STATUS_FILE).read_text())


def _tree(site) -> dict:
    root = site.run / "psse"
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


def _packs(site) -> list:
    packs = sorted((site.run / "psse").glob("*/emt"))
    assert packs, "the island campus has island hours"
    return packs


def _rows(path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(path.read_text())))


def _supply(pack) -> list[dict]:
    return [r for r in _rows(pack / "to_be_supplied.csv") if r["sheet"] == PLAY.SHEET]


def _assert_no_playback(site, reason):
    """The bundles are written, every pack without playback files and with ``reason`` listed once."""
    status = _bundles(site)
    assert status["emt_playback"] == {"windows": 0, "reason": reason}
    assert status["bundles"] and "error" not in status
    for pack in _packs(site):
        assert not (pack / "playback").exists()
        assert [r["why"] for r in _supply(pack) if r["element"] == "load playback"] == [
            reason
        ]


def _assert_unsmoothed(site, reason, windows=(0, 1)):
    """Every pack holds the 06 load of ``windows`` alone, with ``reason`` in the window row and the to-do list."""
    status = _bundles(site)
    assert status["emt_playback"]["unsmoothed"] == {str(i): reason for i in windows}
    assert status["bundles"] and "error" not in status
    for pack in _packs(site):
        rows = _rows(pack / "playback" / "windows.csv")
        for i in windows:
            assert rows[i]["source"] == PLAY.UNSMOOTHED
            assert rows[i]["source_reason"] == reason
        why = {r["element"]: r["why"] for r in _supply(pack)}
        assert {f"window-{i}": reason for i in windows}.items() <= why.items()
    return status


# -- what a data-centre project's packs hold ----------------------------------------------------------------------


def test_the_packs_carry_the_smoothing_runs_own_cells_and_add_nothing_else(site):
    """W2, W10: the exact files, keys and rows added; every other byte as without the playback."""
    plain = _bundles(site)
    assert set(plain) == {"bundles", ce.FILTER_STATUS_KEY}
    before = _tree(site)
    hires, digest = _generate(site)
    status = _bundles(site)
    after = _tree(site)
    assert status == {
        **plain,
        "emt_playback": {
            "windows": 2,
            "hires_digest": hires.digest,
            "smoothing_digest": digest,
        },
    }
    names = [b.relative_to(site.run / "psse").as_posix() for b in _packs(site)]
    new = ("windows.csv", "window-0.csv", "window-1.csv")
    assert set(after) - set(before) == {f"{n}/playback/{f}" for n in names for f in new}
    assert not set(before) - set(after)
    changed = {k for k in before if before[k] != after[k]}
    pack_files = ("README.md", "manifest.json", "to_be_supplied.csv")
    assert {k for k in changed if "/emt/" in k} <= {
        f"{n}/{f}" for n in names for f in pack_files
    }
    assert {k for k in changed if "/emt/" not in k} <= {
        f"{n.removesuffix('/emt')}/manifest.json" for n in names
    }
    for k in changed:
        if k.endswith("/to_be_supplied.csv"):  # one row, of the load's split
            old, now = before[k].splitlines(), after[k].splitlines()
            assert [r for r in now if r not in old] == now[len(old) :]
            assert now[: len(old)] == old
            assert all(r.startswith(b"playback,") for r in now[len(old) :])
    for n in names:
        note = PLAY.README_NOTE.encode()
        assert after[f"{n}/README.md"].replace(note, b"") == before[f"{n}/README.md"]
        assert after[f"{n}/README.md"].count(note) == 1
        old, now = (json.loads(t[f"{n}/manifest.json"]) for t in (before, after))
        assert set(old) == set(now)
        for i in range(2):
            stored = _rows(_smoothing_file(site, i))
            packed = list(
                csv.reader(io.StringIO(after[f"{n}/playback/window-{i}.csv"].decode()))
            )
            assert [r[1:] for r in packed[1:]] == [
                [r["load_mw"], r["poc_mw"], r["bess_mw"]] for r in stored
            ]


@pytest.mark.parametrize("smooth", [True, False], ids=["07", "06"])
def test_an_hour_at_the_finest_resolution_reaches_the_pack_whole(site, smooth):
    """From the stored runs to the pack: 180,000 samples, none averaged or left out."""
    settings = HiresLoadSettings(seed=5, n_windows=1, resolution_s=0.02)
    hires, _ = _generate(site, settings, smooth=smooth)
    status = _bundles(site)["emt_playback"]
    assert status["windows"] == 1 and ("unsmoothed" in status) is not smooth
    load = hires.windows[0].facility_mw
    if smooth:
        want = [
            [r["load_mw"], r["poc_mw"], r["bess_mw"]]
            for r in _rows(_smoothing_file(site, 0))
        ]
    else:
        want = [[repr(float(v)), "", ""] for v in load]
    assert len(want) == len(load) == 180_000
    for pack in _packs(site):
        text = (pack / "playback" / "window-0.csv").read_text()
        _, *rows = csv.reader(io.StringIO(text))
        assert [row[1:] for row in rows] == want
        (row,) = _rows(pack / "playback" / "windows.csv")
        assert (row["resolution_s [s]"], row["samples [-]"]) == ("0.02", "180000")


def test_a_project_that_is_not_a_data_centre_gets_no_key_and_no_row(site, monkeypatch):
    """W9: nothing for a project without a data-centre load or a chain, a marker or not; its network is not read."""
    monkeypatch.setattr(E, "_campus_context", lambda *a: pytest.fail("network read"))
    first = _bundles(site)
    before = _tree(site)
    (site.root / "eh_template.json").write_text(
        json.dumps({"template": "eh_offshore", "ledger": []})
    )
    assert _bundles(site) == first and _tree(site) == before
    assert "emt_playback" not in first and "chain_record" not in first
    assert all(not _supply(p) for p in _packs(site))


def test_a_window_carries_the_smoothing_series_of_its_own_hour(site):
    """The smoothing run keeps its windows in time order, the load profile in the order of its events."""
    hires, _ = _generate(site)
    hours = [w.snapshot for w in hires.windows]
    assert hours != sorted(hours), "the two orders differ, or this test shows nothing"
    _bundles(site)
    for pack in _packs(site):
        for i, w in enumerate(hires.windows):
            rows = _rows(pack / "playback" / f"window-{i}.csv")
            load = [float(list(r.values())[1]) for r in rows]
            assert load == pytest.approx(list(w.facility_mw), abs=1e-6)


# -- one reason each (W7, W9) -------------------------------------------------------------------------------------


def test_the_reasons_are_apart():
    said = [
        E.NOT_GENERATED,
        E.OUT_OF_DATE,
        E.SPEC_UNREADABLE,
        E.COOLING_UNREADABLE,
        E.CHANGED,
        E.SMOOTHING_NOT_RUN,
        E.SMOOTHING_OUT_OF_DATE,
        E.RAMP_UNKNOWN,
        E.LOAD_DIFFERS,
        E.HOUR_MISSING,
        E.HOUR_TWICE,
        E.SERIES_UNREADABLE,
        E.NETWORK_CHANGED,
        E.NETWORK_UNREADABLE,
        E.BEING_SAVED,
        E.TIMEZONE_UNKNOWN,
    ]
    assert len(set(said)) == len(said)


def test_no_load_profile_is_said(site):
    _marker(site)
    _assert_no_playback(site, E.NOT_GENERATED)


def test_a_load_profile_out_of_date_is_said(site):
    _generate(site)
    _marker(site, OTHER)
    _assert_no_playback(site, E.OUT_OF_DATE)


def test_settings_that_do_not_validate_are_said(site):
    _generate(site)
    marker = json.loads((site.root / "eh_template.json").read_text())
    marker[dc_hires_settings.KEY]["load"]["n_windows"] = "many"
    (site.root / "eh_template.json").write_text(json.dumps(marker))
    _assert_no_playback(site, E.SPEC_UNREADABLE)


@pytest.mark.parametrize("part", ["load", "spec"])
def test_an_unreadable_load_is_said_before_a_missing_run(site, part):
    """Generating a run would not help, so the reason is the load's or its settings', not that there is no run."""
    _marker(site)
    path = site.root / "eh_template.json"
    marker = json.loads(path.read_text())
    if part == "load":
        marker[dc_hires_settings.KEY]["load"]["n_windows"] = "many"
    else:
        marker[P.META_KEY]["spec"] = {"it_mw": "x"}
    path.write_text(json.dumps(marker))
    _assert_no_playback(site, E.SPEC_UNREADABLE)


def test_a_load_that_cannot_be_digested_is_said(site, monkeypatch):
    _generate(site)

    def broken(*a, **k):
        raise ValueError("not finite")

    monkeypatch.setattr(E, "inputs_digest", broken)
    _assert_no_playback(site, E.SPEC_UNREADABLE)


def test_a_load_profile_without_a_window_is_out_of_date(site):
    _generate(site)
    path = site.root / H.HIRES_DIR / H.MANIFEST
    stored = json.loads(path.read_text())
    path.write_text(json.dumps({**stored, "windows": []}))
    _assert_no_playback(site, E.OUT_OF_DATE)


def test_a_cooling_plant_that_cannot_be_read_is_said(site):
    """The plant's own refusal, from an ambient that is not finite."""
    from models.flex_archetypes import CoolingPlantSpec

    _generate(site)
    spec = _spec().model_copy(
        update={
            "cooling": CoolingPlantSpec(),
            "ambient_annual_mean_c": 1.7e308,
            "ambient_seasonal_amplitude_k": 1.7e308,
        }
    )
    _marker(site, spec=spec)
    _assert_no_playback(site, E.COOLING_UNREADABLE)


def test_a_marker_that_cannot_be_read_is_said(site):
    _generate(site)
    (site.root / "eh_template.json").write_text("{")
    _assert_no_playback(site, "the template marker cannot be read")


def test_no_smoothing_run_keeps_the_load_and_says_so(site):
    hires, _ = _generate(site, smooth=False)
    status = _assert_unsmoothed(site, E.SMOOTHING_NOT_RUN)
    assert status["emt_playback"]["smoothing_digest"] is None
    for pack in _packs(site):
        rows = list(csv.reader((pack / "playback" / "window-0.csv").open()))[1:]
        load = [repr(float(v)) for v in hires.windows[0].facility_mw]
        assert [r[1:] for r in rows] == [[v, "", ""] for v in load]


def test_a_smoothing_run_out_of_date_is_said(site):
    _generate(site)
    _marker(site, smoothing=SmoothingSettings(recovery_s=77.0))
    _assert_unsmoothed(site, E.SMOOTHING_OUT_OF_DATE)


def test_a_ramp_that_cannot_be_read_is_said_in_its_own_words(site):
    """A grid code that is gone: `connection_ramp` refuses, and its words are the reason."""
    _generate(site)
    settings = site.root / ce.SUBDIR / ce.SETTINGS_FILE
    saved = json.loads(settings.read_text()) if settings.is_file() else {}
    settings.write_text(json.dumps({**saved, "profile": "gone"}))
    with pytest.raises(grid_readiness.RampUnreadable) as exc:
        grid_readiness.connection_ramp(site.row)
    _assert_unsmoothed(site, E.RAMP_UNKNOWN.format(exc.value))


def test_an_islanded_project_has_no_ramp_to_check_a_smoothing_run_with(
    site, monkeypatch
):
    _generate(site)
    monkeypatch.setattr(grid_readiness, "connection_ramp", lambda project: None)
    _assert_unsmoothed(site, E.RAMP_UNKNOWN.format(E.RAMP_ISLANDED))


def _smoothing_file(site, i):
    """The stored smoothing series of the load profile's window ``i``: the one of its hour (the smoothing run
    keeps its windows in time order)."""
    hour = json.loads((site.root / H.HIRES_DIR / H.MANIFEST).read_text())["windows"][i]
    stored = S._read(S._root(site.root) / H.MANIFEST)
    hours = [h for h, _ in stored["schedule"]]
    return S._root(site.root) / stored["windows"][hours.index(hour["snapshot"])]


def _edit_window(site, i, change):
    """Rewrite the stored smoothing series of window ``i`` with ``change(rows)``."""
    path = _smoothing_file(site, i)
    rows = list(csv.reader(path.open()))
    change(rows)
    path.write_text("".join(",".join(r) + "\n" for r in rows))
    return path


@pytest.mark.parametrize("by, differs", [(3e-6, True), (0.0, False)])
def test_a_smoothing_run_on_another_load_is_not_used(site, by, differs):
    _generate(site)

    def shift(rows):
        k = rows[0].index("load_mw")
        rows[-1][k] = repr(float(rows[-1][k]) + by)

    _edit_window(site, 1, shift)
    if not differs:
        assert "unsmoothed" not in _bundles(site)["emt_playback"]
        return
    status = _assert_unsmoothed(site, E.LOAD_DIFFERS, windows=(1,))
    assert (
        status["emt_playback"]["smoothing_digest"]
        == (S._read(S._root(site.root) / H.MANIFEST)["digest"])
    )
    for pack in _packs(site):
        assert (
            _rows(pack / "playback" / "windows.csv")[0]["source_reason"],
            _rows(pack / "playback" / "windows.csv")[0]["source"],
        ) == ("", PLAY.SMOOTHED)


@pytest.mark.parametrize(
    "by, differs",
    [(2.5e-6, True), (-2.5e-6, True), (1.5e-6, False), (float("nan"), True)],
)
def test_a_window_whose_load_is_not_poc_plus_battery_keeps_the_generated_load(
    site, by, differs
):
    """One changed battery cell: the README's "load = POC + battery" would no longer hold for the window."""
    _generate(site)

    def change(rows):
        load, poc, bess = (rows[0].index(c) for c in ("load_mw", "poc_mw", "bess_mw"))
        rows[-1][bess] = f"{float(rows[-1][load]) - float(rows[-1][poc]) + by:.9f}"

    _edit_window(site, 1, change)
    if differs:
        _assert_unsmoothed(site, E.SUM_DIFFERS, windows=(1,))
    else:
        assert "unsmoothed" not in _bundles(site)["emt_playback"]


def test_refused_bundles_claim_no_playback_and_no_record(site, monkeypatch):
    _generate(site)
    assert _bundles(site)["emt_playback"]["windows"] > 0

    def refuse(*args, **kwargs):
        raise ce.ContractError("the pack was refused")

    monkeypatch.setattr(ce.cs, "psse_campus", refuse)
    assert _bundles(site) == {"error": "the pack was refused"}


def test_a_smoothing_series_with_fewer_samples_is_on_another_load(site):
    _generate(site)
    _edit_window(site, 0, lambda rows: rows.pop())
    _assert_unsmoothed(site, E.LOAD_DIFFERS, windows=(0,))


def _edit_schedule(site, change):
    """Rewrite the smoothing manifest with ``change(manifest, k)``, k the place of load window 0's hour; that hour."""
    path = S._root(site.root) / H.MANIFEST
    stored = json.loads(path.read_text())
    hires = json.loads((site.root / H.HIRES_DIR / H.MANIFEST).read_text())
    hour = hires["windows"][0]["snapshot"]
    change(stored, [h for h, _ in stored["schedule"]].index(hour))
    path.write_text(json.dumps(stored))
    return hour


def test_an_hour_the_smoothing_run_does_not_hold_is_said(site):
    """W5d: its own reason, never the file at the same place in the list."""
    _generate(site)

    def drop(stored, k):
        del stored["schedule"][k], stored["windows"][k]

    hour = _edit_schedule(site, drop)
    _assert_unsmoothed(site, E.HOUR_MISSING.format(hour), windows=(0,))


def test_an_hour_the_smoothing_run_holds_twice_is_refused_by_name(site):
    """W5d: neither file is taken, though the first is the right one."""
    _generate(site)

    def twice(stored, k):
        stored["schedule"].append(stored["schedule"][k])
        stored["windows"].append(stored["windows"][k])

    hour = _edit_schedule(site, twice)
    _assert_unsmoothed(site, E.HOUR_TWICE.format(hour), windows=(0,))


def test_an_hour_the_load_profile_holds_twice_is_refused_by_name(site):
    """W5d, the other side: two load windows of one hour share no smoothing series."""
    _generate(site)
    path = site.root / H.HIRES_DIR / H.MANIFEST
    stored = json.loads(path.read_text())
    hour = stored["windows"][0]["snapshot"]
    stored["windows"][1] = stored["windows"][0]
    path.write_text(json.dumps(stored))
    _assert_unsmoothed(site, E.HOUR_TWICE.format(hour))


@pytest.mark.parametrize(
    "change",
    [
        lambda m, k: m["schedule"].pop(),
        lambda m, k: m.pop("schedule"),
        lambda m, k: m.update(windows="x"),
        lambda m, k: m.update(windows=None),
        lambda m, k: m["schedule"].__setitem__(k, []),
        lambda m, k: m["schedule"].__setitem__(k, 5),
    ],
)
def test_a_schedule_that_does_not_name_each_file_is_unreadable(site, change):
    _generate(site)
    _edit_schedule(site, change)
    _assert_unsmoothed(site, E.SERIES_UNREADABLE)


def test_a_staged_network_pairs_each_window_on_its_full_time_stamp(site):
    """W5e: the staged network holds every hour once per period. Both runs' windows lie on the first phase's year and
    name no period, so the date with its year is the whole key and the pairing is the unstaged network's."""
    n = pypsa.Network(str(site.root / "network.nc"))
    n.set_investment_periods([2030, 2035])
    assert n.snapshots.nlevels == 2
    assert n.snapshots.get_level_values(-1).duplicated().any()
    n.export_to_netcdf(str(site.root / "network.nc"))
    path = site.run / "campus_manifest.json"
    manifest = json.loads(path.read_text())
    manifest["network_sha256"] = cs._sha256_file(site.root / "network.nc")
    path.write_text(json.dumps(manifest))
    hires, digest = _generate(site)
    status = _bundles(site)["emt_playback"]
    assert status == {
        "windows": 2,
        "hires_digest": hires.digest,
        "smoothing_digest": digest,
    }
    for pack in _packs(site):
        rows = _rows(pack / "playback" / "windows.csv")
        for i, w in enumerate(hires.windows):
            assert rows[i]["snapshot"] == w.snapshot.isoformat()
            stored = _rows(_smoothing_file(site, i))
            packed = list(csv.reader((pack / "playback" / f"window-{i}.csv").open()))
            assert [r[1:] for r in packed[1:]] == [
                [r["load_mw"], r["poc_mw"], r["bess_mw"]] for r in stored
            ]


@pytest.mark.parametrize(
    "how", ["missing", "text", "link", "outside", "folder", "too_large", "number"]
)
def test_a_smoothing_series_that_cannot_be_read_is_said(
    site, how, tmp_path, monkeypatch
):
    """Only a plain file of the store's own name, in the run's own folder, is opened."""
    _generate(site)
    manifest = S._root(site.root) / H.MANIFEST
    path = _smoothing_file(site, 0)
    if how == "missing":
        path.unlink()
    elif how == "text":
        _edit_window(site, 0, lambda rows: rows[5].__setitem__(1, "x"))
    elif how == "link":
        away = tmp_path / "away.csv"
        shutil.move(path, away)
        path.symlink_to(away)
    elif how == "folder":
        path.unlink()
        path.mkdir()
    elif how == "too_large":
        other = _smoothing_file(site, 1)
        other.write_text(other.read_text().rstrip("\n") + "\n")
        path.write_text(path.read_text() + "\n" * 9)
        monkeypatch.setattr(E, "MAX_CSV_BYTES", path.stat().st_size - 1)
        assert other.stat().st_size <= E.MAX_CSV_BYTES
    else:
        shutil.copy(path, path.parent.parent / path.name)
        stored = json.loads(manifest.read_text())
        name = 3 if how == "number" else f"../{path.name}"
        stored["windows"][stored["windows"].index(path.name)] = name
        manifest.write_text(json.dumps(stored))
    _assert_unsmoothed(site, E.SERIES_UNREADABLE, windows=(0,))


def test_a_smoothing_folder_that_links_out_of_the_project_is_not_followed(
    site, tmp_path
):
    _generate(site)
    folder = S._root(site.root)
    shutil.move(folder, tmp_path / "smoothing")
    folder.symlink_to(tmp_path / "smoothing", target_is_directory=True)
    _assert_unsmoothed(site, E.SERIES_UNREADABLE)


def test_a_window_the_pack_refuses_stops_the_playback_not_the_bundles(site):
    """A stored battery power the pack cannot write as a number: the pack's own refusal is the reason."""
    _generate(site)

    def spoil(rows):
        k = rows[0].index("bess_mw")
        rows[3][k] = " " + rows[3][k]

    _edit_window(site, 0, spoil)
    _assert_no_playback(
        site,
        "EMT playback: window 0: bess_mw: holds a value that is not a finite number",
    )


def test_a_project_saved_since_the_run_gives_no_playback_and_no_record(site):
    _generate(site)
    _record(site, "planning", _saved_fingerprint(site))
    n = pypsa.Network(str(site.root / "network.nc"))
    n.loads["p_set"] = 41.0
    n.export_to_netcdf(str(site.root / "network.nc"))
    _assert_no_playback(site, E.NETWORK_CHANGED)
    assert _bundles(site)["chain_record"] == {"reason": E.NETWORK_CHANGED}


def _run_on(site, path):
    """The campus manifest naming ``path``, with its digest, as the network the run read."""
    manifest = site.run / "campus_manifest.json"
    made = json.loads(manifest.read_text())
    made.update(network_path=str(path), network_sha256=cs._sha256_file(path))
    manifest.write_text(json.dumps(made))


def test_the_network_read_again_is_the_one_the_run_names(site):
    """A Guided study's run is made on its own solve, not on the project's saved network."""
    n = pypsa.Network(str(site.root / "network.nc"))
    saved = n.loads["p_set"].tolist()
    n.loads["p_set"] = 41.0
    solve = site.root / study_solve.FILE
    n.export_to_netcdf(str(solve))
    read = E._campus_context(site.root, "x", site.run).network
    assert set(read.loads.p_set) == set(saved) != {41.0}
    _run_on(site, solve)
    read = E._campus_context(site.root, "x", site.run).network
    assert set(read.loads.p_set) == {41.0}


@pytest.mark.parametrize("what", ["gone", "not_a_network"])
def test_a_network_that_cannot_be_read_again_is_said(site, what):
    _generate(site)
    if what == "gone":
        (site.root / "network.nc").unlink()
    else:
        (site.root / "network.nc").write_text("not a network")
        _run_on(site, site.root / "network.nc")
    _assert_no_playback(site, E.NETWORK_UNREADABLE)


@pytest.mark.parametrize("how", ["outside", "link", "up"])
def test_a_network_outside_the_project_is_never_opened(
    site, tmp_path, monkeypatch, how
):
    """Its digest is right, so only its place refuses it."""
    _generate(site)
    away = tmp_path / "away.nc"
    shutil.copy(site.root / "network.nc", away)
    path = away
    if how == "link":
        path = site.root / "linked.nc"
        path.symlink_to(away)
    elif how == "up":
        away = site.root.parent / "away.nc"
        shutil.copy(site.root / "network.nc", away)
        path = site.root / ".." / "away.nc"
    _run_on(site, path)
    hashed = []
    real = cs._sha256_file
    monkeypatch.setattr(cs, "_sha256_file", lambda p: hashed.append(p) or real(p))
    with pytest.raises(E.EmtInputsUnreadable, match=E.NETWORK_UNREADABLE):
        E._campus_context(site.root, site.row.name, site.run)
    assert hashed == []


def _refuse_load(monkeypatch):
    from services import ic_sensitivity

    def loaded(*a):
        raise AssertionError("the project was loaded")

    monkeypatch.setattr(ic_sensitivity, "_load_saved", loaded)


def test_a_network_that_is_not_the_runs_is_refused_before_it_is_loaded(
    site, monkeypatch
):
    (site.root / "network.nc").write_text("not a network")
    _refuse_load(monkeypatch)
    with pytest.raises(E.EmtInputsUnreadable, match=E.NETWORK_CHANGED):
        E._campus_context(site.root, site.row.name, site.run)


def test_a_network_replaced_while_it_is_loaded_is_refused(site, monkeypatch):
    from services import ic_sensitivity

    real = ic_sensitivity._load_saved

    def load(d, name):
        ctx = real(d, name)
        with (site.root / "network.nc").open("ab") as f:
            f.write(b"x")
        return ctx

    monkeypatch.setattr(ic_sensitivity, "_load_saved", load)
    with pytest.raises(E.EmtInputsUnreadable, match=E.NETWORK_CHANGED):
        E._campus_context(site.root, site.row.name, site.run)


@pytest.mark.parametrize("config", ["[1]", "{", "denied"])
def test_solver_settings_that_cannot_be_read_are_said(site, monkeypatch, config):
    """W7: the loader's own errors (AttributeError, ValueError, HTTPException) become the reason."""
    from routers import projects

    _generate(site)
    _record(site, "planning", _saved_fingerprint(site))
    if config == "denied":

        def denied(ctx, d, name):
            raise projects._access_denied(d / "solver_config.json")

        monkeypatch.setattr(projects, "_hydrate_context_from_disk", denied)
    else:
        (site.root / "solver_config.json").write_text(config)
    _assert_no_playback(site, E.NETWORK_UNREADABLE)
    assert _bundles(site)["chain_record"] == {"reason": E.NETWORK_UNREADABLE}


def test_a_project_saved_over_and_over_while_it_is_read_is_said(site, monkeypatch):
    from services import ic_sensitivity

    _generate(site)
    stamps = iter(range(100))
    monkeypatch.setattr(ic_sensitivity, "_saved_stamp", lambda d: next(stamps))
    _assert_no_playback(site, E.BEING_SAVED)


@pytest.mark.parametrize("zone", ["Mars/Base", "../x", "Z" * 5000])
def test_an_unknown_timezone_is_said(site, zone):
    _generate(site)
    (site.root / "solver_config.json").write_text(
        json.dumps({"commercial": {"timezone": zone}})
    )
    _assert_no_playback(site, E.TIMEZONE_UNKNOWN.format(repr(zone[:60])))


def test_a_file_error_while_the_runs_are_read_is_a_reason(site, monkeypatch):
    """The bundles do not depend on the stored runs, so a disk error there cannot stop them."""
    _generate(site)

    def broken(*a, **k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(E, "load_windows", broken)
    _assert_no_playback(site, E.RUNS_UNREADABLE)


DEEP = "[" * 200_000 + "]" * 200_000
ERRORS = [
    AttributeError("x"),
    IndexError("x"),
    OverflowError("x"),
    RecursionError("x"),
    RuntimeError("NetCDF: HDF error"),
    TypeError("x"),
]


def _broken(error):
    def broken(*a, **k):
        raise error

    return broken


@pytest.mark.parametrize("commercial", ["5", "[1]", '"x"'])
def test_commercial_settings_of_the_wrong_type_are_said(site, commercial):
    _generate(site)
    (site.root / "solver_config.json").write_text('{"commercial": ' + commercial + "}")
    _assert_no_playback(site, E.SETTINGS_UNREADABLE)


@pytest.mark.parametrize("config", [DEEP, '{"commercial": ' + DEEP + "}"])
def test_solver_settings_nested_too_deep_are_said(site, config):
    _generate(site)
    _record(site, "planning", _saved_fingerprint(site))
    (site.root / "solver_config.json").write_text(config)
    _assert_no_playback(site, E.NETWORK_UNREADABLE)
    assert _bundles(site)["chain_record"] == {"reason": E.NETWORK_UNREADABLE}


@pytest.mark.parametrize("name", ["eh_template.json", "metadata.json"])
def test_a_project_file_nested_too_deep_is_said(site, name):
    """The template marker or the chain store: the study goes on and the status names what cannot be read."""
    _generate(site)
    _record(site, "planning", _saved_fingerprint(site))
    (site.root / name).write_text(DEEP)
    status = _bundles(site)
    assert status["bundles"] and "error" not in status
    if name == "metadata.json":
        # as for any other file that cannot be read (#3436)
        assert status["chain_record"] == {"reason": "metadata.json cannot be read"}
        assert status["emt_playback"]["windows"]
        (site.root / name).write_text("{bad")
        broken = _bundles(site)
        assert {k: status[k] for k in ("chain_record", "emt_playback")} == {
            k: broken[k] for k in ("chain_record", "emt_playback")
        }
    else:
        assert status["chain_record"] == {"reason": E.MARKER_UNREADABLE}
        assert status["emt_playback"] == {"windows": 0, "reason": E.MARKER_UNREADABLE}
    # the projects folder is shared: a test that lists every project must not meet this file
    (site.root / name).unlink()


def test_an_error_without_words_still_gives_a_reason(site, monkeypatch):
    _generate(site)
    monkeypatch.setattr(E, "_current_runs", _broken(E.ContractError()))
    _assert_no_playback(site, E.RUNS_UNREADABLE)


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: type(e).__name__)
@pytest.mark.parametrize("where", ["network", "runs", "chain"])
def test_any_error_while_the_project_is_read_is_a_logged_reason(
    site, monkeypatch, caplog, where, error
):
    """W7: whatever a read raises, the bundles are written, the status names the reason and the log holds the error."""
    from services import ic_sensitivity

    _generate(site)
    _through_planning(site, _saved_fingerprint(site))
    owner, name = {
        "network": (ic_sensitivity, "_load_saved"),
        "runs": (E, "load_windows"),
        "chain": (study_chain, "chain_state"),
    }[where]
    monkeypatch.setattr(owner, name, _broken(error))
    status = _bundles(site)
    assert status["bundles"] and "error" not in status
    play, chain = status["emt_playback"], status["chain_record"]
    if where == "network":
        assert play == {"windows": 0, "reason": E.NETWORK_UNREADABLE}
        assert chain == {"reason": E.NETWORK_UNREADABLE}
    elif where == "runs":
        reason = E.SPEC_UNREADABLE if type(error) is TypeError else E.RUNS_UNREADABLE
        assert play == {"windows": 0, "reason": reason}
        assert chain["stage"] == "planning"
    else:
        assert play["windows"] == 2
        assert chain == {"reason": E.RECORD_UNREADABLE}
    if not (where == "runs" and type(error) is TypeError):  # named by the reader itself
        logged = [r.exc_info[1] for r in caplog.records if r.exc_info]
        assert error in logged


def test_the_service_loads_in_a_build_without_gridspine():
    code = (
        "import sys; sys.modules['gridspine'] = None; "
        "from services import emt_playback as E; assert E.Playback is None and E.EMPTY.kwargs == {}"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=pathlib.Path(E.__file__).parents[1],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr


# -- a run replaced while it is read (W8) --------------------------------------------------------------------------


def _swap_after_last_window(monkeypatch, *swaps):
    """After the last window of read ``k`` the stored run is replaced by ``swaps[k]()``, before the check."""
    real, left = E._window_parts, list(swaps)

    def parts(d, runs, w):
        out = real(d, runs, w)
        if w is runs.windows[-1] and left:
            left.pop(0)()
        return out

    monkeypatch.setattr(E, "_window_parts", parts)
    return left


def test_a_run_replaced_during_the_read_is_read_again(site, monkeypatch):
    _generate(site)
    new = {}
    left = _swap_after_last_window(
        monkeypatch,
        lambda: new.update(zip(("hires", "digest"), _generate(site, OTHER))),
    )
    status = _bundles(site)["emt_playback"]
    assert not left
    assert (status["hires_digest"], status["smoothing_digest"]) == (
        new["hires"].digest,
        new["digest"],
    )
    load = [w.facility_mw[0] for w in new["hires"].windows]
    for pack in _packs(site):
        for i, first in enumerate(load):
            row = list(csv.reader((pack / "playback" / f"window-{i}.csv").open()))[1]
            assert abs(float(row[1]) - first) <= E.LOAD_TOLERANCE_MW


def test_a_smoothing_run_alone_replaced_during_the_read_is_read_again(
    site, monkeypatch
):
    _, old = _generate(site)
    settings = SmoothingSettings(recovery_s=77.0)
    left = _swap_after_last_window(
        monkeypatch, lambda: _generate(site, smoothing=settings)
    )
    digest = _bundles(site)["emt_playback"]["smoothing_digest"]
    assert not left and digest != old
    assert digest == S._read(S._root(site.root) / H.MANIFEST)["digest"]


def test_a_run_replaced_during_both_reads_is_said(site, monkeypatch):
    _generate(site)
    left = _swap_after_last_window(
        monkeypatch, lambda: _generate(site, OTHER), lambda: _generate(site)
    )
    _assert_no_playback(site, E.CHANGED)
    assert not left


def test_a_run_gone_out_of_date_during_the_read_is_said(site, monkeypatch):
    _generate(site)
    _swap_after_last_window(monkeypatch, lambda: _marker(site, OTHER))
    _assert_no_playback(site, E.OUT_OF_DATE)


# -- the chain record (W4, W5) -------------------------------------------------------------------------------------


def _saved_fingerprint(site):
    from services.ic_sensitivity import _load_saved

    return runs.input_fingerprint(_load_saved(str(site.root), site.row.name))


def _record(site, stage, fingerprint, **kw):
    row = study_chain.record_stage(
        site.root, stage, network_fingerprint=fingerprint, **kw
    )
    return R.record_fingerprint(row)


def _through_planning(site, fp):
    """Every stage up to planning recorded on ``fp``; planning's own fingerprint."""
    study_chain.record_stage(site.root, "inputs")
    return [_record(site, s, fp) for s in ("load", "time_base", "ram", "planning")][-1]


def test_the_latest_fresh_stage_up_to_dispatch_is_cited_in_every_pack(site):
    """A later stage than dispatch, and one that never read the network, are not cited."""
    fp = _saved_fingerprint(site)
    study_chain.record_stage(site.root, "inputs")
    pins = {s: _record(site, s, fp) for s in R.STAGES[1:] if s in R.READS_NETWORK}
    status = _bundles(site)
    assert status["chain_record"] == {
        "stage": "dispatch",
        "fingerprint": pins["dispatch"],
    }
    assert "emt_playback" not in status  # a chain, and no data-centre load
    for pack in _packs(site):
        m = json.loads((pack / "manifest.json").read_text())
        assert m["chain_fingerprint"] == pins["dispatch"] != pins["planning"]
        assert m["chain_stage"] == "dispatch"
        assert "the project's dispatch record" in (pack / "README.md").read_text()
        beside = json.loads((pack.parent / "psse_v35" / "manifest.json").read_text())
        assert (beside["chain_fingerprint"], beside["chain_stage"]) == (
            m["chain_fingerprint"],
            "dispatch",
        )


@pytest.mark.parametrize("how", ["stale", "failed", "running"])
def test_a_later_stage_that_is_not_fresh_is_named_beside_the_one_cited(site, how):
    fp = _saved_fingerprint(site)
    planning = _through_planning(site, fp)
    if how == "stale":
        _record(site, "dispatch", "0" * 64)
    else:
        study_chain.mark_attempt(
            site.root,
            "dispatch",
            how,
            **({"reason": "no solution"} if how == "failed" else {}),
        )
    assert _bundles(site)["chain_record"] == {
        "stage": "planning",
        "fingerprint": planning,
        "later": {"dispatch": {"stale": "out_of_date"}.get(how, how)},
        **({"note": E.NETWORK_UNMATCHED} if how == "stale" else {}),
    }


def test_a_later_stage_out_of_date_for_another_input_blames_no_network(site):
    fp = _saved_fingerprint(site)
    _record(site, "dispatch", fp)  # its upstream planning was never run
    assert _bundles(site)["chain_record"] == {
        "reason": E.NO_RECORD,
        "later": {"dispatch": "out_of_date"},
    }


def test_an_earlier_stage_late_for_another_input_keeps_the_note(site):
    """Dispatch does not match the network, planning does and only lacks its upstream: the note stays."""
    _record(site, "planning", _saved_fingerprint(site))
    _record(site, "dispatch", "0" * 64)
    assert _bundles(site)["chain_record"] == {
        "reason": E.NO_RECORD,
        "later": {"dispatch": "out_of_date", "planning": "out_of_date"},
        "note": E.NETWORK_UNMATCHED,
    }


def test_a_stage_that_cannot_be_compared_is_unknown_and_not_cited(site, monkeypatch):
    _through_planning(site, _saved_fingerprint(site))
    monkeypatch.setattr(
        runs, "input_digest_set", lambda ctx, exact: (None, frozenset())
    )
    assert _bundles(site)["chain_record"] == {
        "reason": E.NO_RECORD,
        "later": dict.fromkeys(("planning", "ram", "time_base", "load"), R.UNKNOWN),
    }


def test_no_fresh_stage_cites_nothing_and_says_so(site):
    _record(site, "planning", "0" * 64)
    status = _bundles(site)
    assert status["chain_record"] == {
        "reason": E.NO_RECORD,
        "later": {"planning": "out_of_date"},
        "note": E.NETWORK_UNMATCHED,
    }
    for pack in _packs(site):
        m = json.loads((pack / "manifest.json").read_text())
        assert not {"chain_fingerprint", "chain_stage"} & set(m)


def test_a_chain_store_that_cannot_be_read_is_said(site):
    (site.root / "metadata.json").write_text(json.dumps({"study_chain": "x"}))
    status = _bundles(site)
    assert set(status["chain_record"]) == {"reason"} and status["bundles"]
    assert status["chain_record"]["reason"]


@pytest.mark.parametrize(
    "error", [PermissionError(13, "Permission denied"), ValueError("not a profile")]
)
def test_an_error_while_the_chain_is_read_is_a_reason(site, monkeypatch, error):
    """W7: the chain also reads the grid code and the template's defaults; an error there costs neither the bundles
    nor the playback."""
    hires, digest = _generate(site)
    _record(site, "planning", _saved_fingerprint(site))

    def broken(*a, **k):
        raise error

    monkeypatch.setattr(study_chain, "chain_state", broken)
    status = _bundles(site)
    assert status["bundles"] and "error" not in status
    assert status["chain_record"] == {"reason": E.RECORD_UNREADABLE}
    assert status["emt_playback"] == {
        "windows": 2,
        "hires_digest": hires.digest,
        "smoothing_digest": digest,
    }


def _live(site, change=None):
    """The saved network as a live context, with ``change`` made to it."""
    ctx = PyPSAService.build_context()
    ctx.network = pypsa.Network(str(site.root / "network.nc"))
    if change is not None:
        change(ctx.network)
    return ctx


def _save_and_run(site, ctx) -> dict:
    """The live network saved, then a real campus Run on the saved file; its status."""
    ctx.network.export_to_netcdf(str(site.root / "network.nc"))
    ce.run(site.row, {"k": 1, "invest": False})
    return json.loads((site.run / ce.PSSE_STATUS_FILE).read_text())


def test_a_record_pinned_on_the_live_network_reads_fresh_after_a_save(site):
    """W5: the save drops the idle battery's all-zero output; the record pinned before it is still cited."""

    def idle(n):
        n.storage_units_t.p[UNIT] = 0.0

    ctx = _live(site, idle)
    cited = _through_planning(site, runs.input_fingerprint(ctx))
    status = _save_and_run(site, ctx)
    assert UNIT not in pypsa.Network(str(site.root / "network.nc")).storage_units_t.p
    assert status["chain_record"] == {"stage": "planning", "fingerprint": cited}


def test_a_record_pinned_under_an_older_recipe_reads_fresh(site):
    """W5: the probe holds every vouching recipe's digest, so a record from before the newest one is cited."""
    n = pypsa.Network(str(site.root / "network.nc"))
    ctx = _live(site)
    _backup_network_ts_to_user_ts(n, store=ctx.user_ts)
    (site.root / "user_ts.json").write_text(
        json.dumps(_serialize_user_ts(store=ctx.user_ts))
    )
    newest, digests = runs.input_digest_set(ctx)
    (older, *_) = digests - {newest}
    cited = _through_planning(site, older)
    assert _bundles(site)["chain_record"] == {
        "stage": "planning",
        "fingerprint": cited,
    }


@pytest.mark.parametrize("earlier", [False, True])
def test_a_record_whose_input_series_the_save_drops_is_named_never_cited(site, earlier):
    """W5 (issue 85): PyPSA drops an input series that holds its default in every hour, which the shared input
    fingerprint reads as another network. The record is out of date everywhere in the app, so it is named here, not
    cited; an earlier stage that still matches is, and the text does not say the network changed."""

    def all_default(n):
        n.generators_t.marginal_cost = pd.DataFrame(
            {"pv": 0.0}, index=n.snapshots, columns=["pv"]
        )

    late, cited = ("load", "time_base", "ram", "planning"), {"reason": E.NO_RECORD}
    if earlier:  # recorded on the network as it is saved
        study_chain.record_stage(site.root, "inputs")
        fp = _saved_fingerprint(site)
        pin = [_record(site, s, fp) for s in ("load", "time_base", "ram")][-1]
        late, cited = ("planning",), {"stage": "ram", "fingerprint": pin}
    ctx = _live(site, all_default)
    live = runs.input_fingerprint(ctx)
    if earlier:
        _record(site, "planning", live)
    else:
        _through_planning(site, live)
    assert _save_and_run(site, ctx)["chain_record"] == {
        **cited,
        "later": dict.fromkeys(late, "out_of_date"),
        "note": E.NETWORK_UNMATCHED,
    }
    assert "changed" not in E.NETWORK_UNMATCHED and "edited" in E.NETWORK_UNMATCHED
