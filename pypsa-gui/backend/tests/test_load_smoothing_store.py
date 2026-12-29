"""DC chain 07 (PR2): the stored smoothing run, its staleness, the schedule write and the floor hook."""

from __future__ import annotations

import json
import threading
from datetime import date

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import AiWorkloadSpec, DataCentreLoadSpec, DcPhase
from models.load_smoothing import SmoothingSettings
from services import dc_hires_load as H
from services import dc_load_profile as P
from services.solver import bess_roles as R
from services.solver import load_smoothing as L
from services.solver import load_smoothing_store as S

RAMP = 2.0  # MW/min
HS = HiresLoadSettings(seed=5, n_windows=2, resolution_s=0.2)
CUR = {
    "load": HS,
    "smoothing": SmoothingSettings(),
    "timezone": None,
}  # the inputs `_store` runs with


def _spec(it_mw=40.0) -> DataCentreLoadSpec:
    return DataCentreLoadSpec(
        phases=[DcPhase(cod=date(2028, 1, 1), it_mw=it_mw)],
        utilisation="ai_training",
        pue_at_design=1.25,
        pue_temperature_slope_per_k=0.03,
        pue_design_temp_c=12.0,
        redundancy="N+1",
        critical_share=0.8,
        curtailable_share=0.1,
        ai_workload=AiWorkloadSpec(),
    )


def _network(
    role="load_side", p_nom=60.0, max_hours=1.0, extendable=False, snapshots=None
) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(
        snapshots
        if snapshots is not None
        else pd.date_range("2028-01-01", periods=8784, freq="h")
    )
    n.add("Bus", "ac", carrier="AC")
    n.add(
        "StorageUnit",
        "smooth",
        bus="ac",
        carrier="battery",
        p_nom=p_nom,
        max_hours=max_hours,
        p_nom_extendable=extendable,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
    )
    n.storage_units[R.COLUMN] = [role]
    return n


@pytest.fixture(scope="module")
def hires():
    return H.generate_windows(_spec(), HS)


def _store(tmp_path, hires, n, *, settings=None, ramp=RAMP):
    """06 run stored, then the 07 run made from it and stored, as the route will do."""
    H.store_windows(tmp_path, hires)
    settings = settings or SmoothingSettings()
    unit = S._unit_params(n, "smooth")
    run = L.smooth_windows(
        hires.windows,
        settings,
        ramp_mw_per_min=ramp,
        envelope=P.dynamic_envelope(_spec()),
        unit_efficiency=(unit["efficiency_store"], unit["efficiency_dispatch"]),
    )
    rows = L.requirements(run, active_hours=4000)
    rec = L.reconcile(rows, P.dynamic_envelope(_spec()), ramp)
    load = pd.Series({w.snapshot: w.hourly_mw for w in run.windows}).sort_index()
    digest = S.run_digest(
        hires.digest, settings, ramp, unit, [w.resolution_s for w in hires.windows]
    )
    S.store_run(tmp_path, run, rows, rec, L.hourly_schedule(run, load), digest)
    return run, rows


# -- digest and staleness ---------------------------------------------------------------------------------------


def test_the_digest_moves_with_every_input():
    unit = {
        "unit": "smooth",
        "efficiency_store": 0.95,
        "efficiency_dispatch": 0.95,
        "soc_band": None,
    }
    base = S.run_digest("h", SmoothingSettings(), 2.0, unit, [0.1])
    assert (
        len(
            {
                base,
                S.run_digest("h2", SmoothingSettings(), 2.0, unit, [0.1]),
                S.run_digest("h", SmoothingSettings(recovery_s=60.0), 2.0, unit, [0.1]),
                S.run_digest("h", SmoothingSettings(), 2.5, unit, [0.1]),
                S.run_digest(
                    "h",
                    SmoothingSettings(),
                    2.0,
                    {**unit, "efficiency_store": 0.9},
                    [0.1],
                ),
                S.run_digest(
                    "h", SmoothingSettings(), 2.0, {**unit, "unit": "other"}, [0.1]
                ),
                S.run_digest("h", SmoothingSettings(), 2.0, unit, [0.2]),
                S.run_digest(
                    "h",
                    SmoothingSettings(soc_min_pu=0.1, soc_max_pu=0.9),
                    2.0,
                    unit,
                    [0.1],
                ),
                S.run_digest(
                    "h",
                    SmoothingSettings(soc_min_pu=0.2, soc_max_pu=0.9),
                    2.0,
                    unit,
                    [0.1],
                ),
                S.run_digest(
                    "h",
                    SmoothingSettings(soc_min_pu=0.1, soc_max_pu=0.8),
                    2.0,
                    unit,
                    [0.1],
                ),
            }
        )
        == 10
    )
    assert base == S.run_digest("h", SmoothingSettings(), 2.0, dict(unit), [0.1])


def test_a_stored_run_reads_current_and_its_files_are_there(tmp_path, hires):
    n = _network()
    run, rows = _store(tmp_path, hires, n)
    m = S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    assert m is not None and m["requirements"] == json.loads(json.dumps(rows))
    assert [s for _, s in m["schedule"]] == [w.schedule_mw for w in run.windows]
    root = tmp_path / "dc_hires" / "smoothing"
    assert (
        (root / "schedule.csv")
        .read_text()
        .startswith("snapshot,load_mw,bess_mw,poc_mw")
    )
    assert (
        sorted(p.name for p in root.glob("window-*.csv")) == sorted(m["windows"])
        and len(m["windows"]) == 2
    )


def _floors(*args, **kw):
    return S.project_smoothing(*args, **kw)[0]


@pytest.fixture
def project(monkeypatch):
    """The project's marker as `project_smoothing` and the gated write read it: the DC spec and the stored
    `dc_hires` settings block `_store` ran with. Tests move its values to move the project's inputs."""
    from services import dc_hires_settings

    meta = {
        "dc_load": {"spec": _spec().model_dump(mode="json")},
        dc_hires_settings.KEY: {
            "load": HS.model_dump(mode="json"),
            "smoothing": SmoothingSettings().model_dump(mode="json"),
        },
    }
    monkeypatch.setattr("services.template_marker.read_marker", lambda d: meta)
    return meta


@pytest.mark.parametrize(
    "change",
    [
        "ramp",
        "spec",
        "unit",
        "settings",
        "load",
        "timezone",
        "measured",
        "schema",
        "malformed",
    ],
)
def test_anything_moved_reads_stale(tmp_path, hires, project, change):
    n = _network()
    tz = None
    kw = dict(CUR)
    _store(tmp_path, hires, n)
    assert (
        _floors(tmp_path, n, RAMP, timezone=None) is not None
    )  # current before the move
    spec, ramp, root = _spec(), RAMP, tmp_path / "dc_hires"
    if change == "ramp":
        ramp = 2.5
    elif change == "spec":
        spec = _spec(41.0)
        project["dc_load"]["spec"] = spec.model_dump(mode="json")
    elif change == "unit":
        n.storage_units.loc["smooth", "efficiency_dispatch"] = 0.9
    elif change == "settings":  # a smoothing setting the project stores moved (DC 07c)
        kw["smoothing"] = SmoothingSettings(recovery_s=60.0)
        project["dc_hires"]["smoothing"] = kw["smoothing"].model_dump(mode="json")
    elif change == "load":  # a 06 setting the project stores moved
        kw["load"] = HS.model_copy(update={"seed": 6})
        project["dc_hires"]["load"] = kw["load"].model_dump(mode="json")
    elif change == "timezone":  # the project's commercial timezone moved
        kw["timezone"] = tz = "Europe/Berlin"
    elif change == "measured":
        m = json.loads((root / "manifest.json").read_text())
        m["measured"] = {"sha256": "x"}
        (root / "manifest.json").write_text(json.dumps(m))
    elif change == "schema":
        m = json.loads((root / "smoothing" / "manifest.json").read_text())
        m["schema"] = 99
        (root / "smoothing" / "manifest.json").write_text(json.dumps(m))
    else:
        (root / "smoothing" / "manifest.json").write_text("{not json")
    assert S.current_run(tmp_path, n, spec, ramp, "smooth", **kw) is None
    assert _floors(tmp_path, n, ramp, timezone=tz) is None


def test_the_callers_settings_are_what_counts_never_the_runs_copy(tmp_path, hires):
    """DC 07c: the run's own copy of its settings is never read; only the inputs the caller passes count."""
    n = _network()
    _store(tmp_path, hires, n)
    path = tmp_path / "dc_hires" / "smoothing" / "manifest.json"
    m = json.loads(path.read_text())
    m["settings"]["recovery_s"] = 60.0  # the run's own copy moved, the inputs did not
    path.write_text(json.dumps(m))
    path6 = tmp_path / "dc_hires" / "manifest.json"
    m6 = json.loads(
        path6.read_text()
    )  # so did the 06 run's own copy of its settings, timezone and cooling
    m6.update(cooling="plant", timezone="Europe/Berlin")
    m6["settings"]["seed"] = 6
    path6.write_text(json.dumps(m6))
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    moved = {**CUR, "smoothing": SmoothingSettings(recovery_s=60.0)}
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **moved) is None
    with pytest.raises(TypeError):
        S.current_run(
            tmp_path, n, _spec(), RAMP, "smooth"
        )  # no fallback: the inputs are required


@pytest.mark.parametrize(
    "source, current",
    [
        ("settings", True),
        ("assumed (generic engineering)", True),
        ("the load-side unit's e_min/e_max", False),
    ],
)
def test_a_band_from_the_unit_reads_stale(tmp_path, hires, source, current):
    n = _network()
    _store(tmp_path, hires, n)
    path = tmp_path / "dc_hires" / "smoothing" / "manifest.json"
    m = json.loads(path.read_text())
    m["soc_source"] = source
    path.write_text(json.dumps(m))
    assert (
        S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is not None
    ) is current


def test_a_run_without_its_06_manifest_reads_nothing(tmp_path, hires):
    n = _network()
    _store(tmp_path, hires, n)
    (tmp_path / "dc_hires" / "manifest.json").unlink()
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is None


@pytest.mark.parametrize(
    "damage", ["no_digest", "windows_not_a_list", "window_without_resolution"]
)
def test_a_malformed_06_manifest_reads_nothing_and_never_raises(
    tmp_path, hires, damage
):
    """GK A C2: a 06 manifest that cannot be read back reads as no run."""
    n = _network()
    _store(tmp_path, hires, n)
    path = tmp_path / "dc_hires" / "manifest.json"
    m = json.loads(path.read_text())
    if damage == "no_digest":
        del m["digest"]
    elif damage == "windows_not_a_list":
        m["windows"] = None
    else:
        m["windows"] = [{"name": "w0"}]
    path.write_text(json.dumps(m))
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is None


@pytest.mark.parametrize("tz", [None, "Europe/Berlin"])
def test_compare_and_the_card_agree_on_currency(tmp_path, hires, project, tz):
    """GK A C3: compare's floors (the saved config's timezone) are taken exactly when the card reads the run
    current (``commercial_timezone`` of the context holding that config); a moved timezone stales both."""
    from types import SimpleNamespace

    from services.profile_gen.apply import commercial_timezone, config_commercial
    from services.solver import load_smoothing_view as V
    from services.solver_service import SolverConfig

    n = _network()
    _store(tmp_path, hires, n)  # made with no commercial timezone
    config = SolverConfig() if tz is None else SolverConfig(commercial={"timezone": tz})
    card_tz = commercial_timezone(
        SimpleNamespace(solver_state={"solver_config": config})
    )
    compare_tz = config_commercial(config).get("timezone") or None
    assert compare_tz == card_tz
    state, _, _ = V.current_manifest(tmp_path, n, RAMP, timezone=card_tz)
    floors = _floors(tmp_path, n, RAMP, timezone=compare_tz)
    assert (floors is not None) is (state == "current") is (tz is None)


def test_the_manifest_records_the_run(tmp_path, hires):
    n = _network()
    run, _ = _store(tmp_path, hires, n)
    m = json.loads((tmp_path / "dc_hires" / "smoothing" / "manifest.json").read_text())
    assert m["ramp_mw_per_min"] == 2.0 and m["cutoff_hz"] == run.cutoff_hz
    assert m["soc_band"] == [0.1, 0.9]
    assert m["soc_source"] == "assumed (generic engineering)"
    assert [r["id"] for r in m["reconciliation"]] and m["notes"] == run.notes
    assert m["schedule_note"].startswith("s = 0 in every hour without a window")
    assert m["source"] == "simulated; controller terms assumed (generic engineering)"


def test_a_second_run_replaces_the_first_whole(tmp_path, hires):
    n = _network()
    _store(tmp_path, hires, n)
    root = tmp_path / "dc_hires" / "smoothing"
    first = sorted(p.name for p in root.glob("window-*.csv"))
    _store(tmp_path, hires, n, ramp=2.5)
    m = S.current_run(tmp_path, n, _spec(), 2.5, "smooth", **CUR)
    assert m is not None and sorted(
        p.name for p in root.glob("window-*.csv")
    ) == sorted(m["windows"])
    assert first != sorted(m["windows"])
    assert sorted(p.name for p in root.parent.iterdir() if p.name.startswith(".")) == []


def test_an_interrupted_store_keeps_the_old_run(tmp_path, hires, monkeypatch):
    n = _network()
    _store(tmp_path, hires, n)
    root = tmp_path / "dc_hires" / "smoothing"
    before = {p.name: p.read_bytes() for p in root.iterdir()}

    def boom(path, text):
        if path.name == "manifest.json":
            raise OSError("disk full")
        path.write_text(text)

    monkeypatch.setattr(S, "atomic_write_text", boom)
    with pytest.raises(OSError, match="disk full"):
        _store(tmp_path, hires, n, ramp=2.5)
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before
    assert sorted(p.name for p in root.parent.iterdir() if p.name.startswith(".")) == []
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is not None


def test_a_failed_swap_puts_the_old_run_back(tmp_path, hires, monkeypatch):
    import pathlib

    n = _network()
    _store(tmp_path, hires, n)
    root = tmp_path / "dc_hires" / "smoothing"
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    rename = pathlib.Path.rename

    def flaky(self, target):
        if ".stage." in self.name:
            raise OSError("rename refused")
        return rename(self, target)

    monkeypatch.setattr(pathlib.Path, "rename", flaky)
    with pytest.raises(OSError, match="rename refused"):
        _store(tmp_path, hires, n, ramp=2.5)
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before
    assert [p.name for p in root.parent.iterdir() if p.name.startswith(".")] == []


def test_no_manifest_reads_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setattr(
        S, "inputs_digest", lambda *a, **k: pytest.fail("hashed without a manifest")
    )
    assert S.current_run(tmp_path, _network(), _spec(), RAMP, "smooth", **CUR) is None
    assert _floors(tmp_path, _network(), RAMP, timezone=None) is None


# -- the floors -------------------------------------------------------------------------------------------------


def test_floors_with_smoothing_raises_never_lowers():
    closed = {"power_floor_mw": 10.0, "energy_floor_mwh": 0.5}
    assert S.floors_with_smoothing(closed, None) is closed
    assert S.floors_with_smoothing(
        closed, {"power_floor_mw": 12.0, "energy_floor_mwh": 0.2}
    ) == {"power_floor_mw": 12.0, "energy_floor_mwh": 0.5}


@pytest.mark.parametrize(
    "power, floors",
    [
        (0.0, {"power_floor_mw": 0.0, "energy_floor_mwh": 1.0}),
        (-1.0, None),
        (float("inf"), None),
    ],
)
def test_smoothing_floors_take_finite_non_negative_values(power, floors):
    rows = [{"id": "power_mw", "value": power}, {"id": "energy_mwh", "value": 1.0}]
    assert S.smoothing_floors({"requirements": rows}) == floors
    rows = [{"id": "power_mw", "value": 1.0}, {"id": "energy_mwh", "value": power}]
    assert (S.smoothing_floors({"requirements": rows}) is None) is (floors is None)


def test_project_floors_come_from_the_current_run(tmp_path, hires, project):
    n = _network()
    _, rows = _store(tmp_path, hires, n)
    stored = json.loads(
        (tmp_path / "dc_hires" / "smoothing" / "manifest.json").read_text()
    )
    by_id = {r["id"]: r["value"] for r in stored["requirements"]}
    assert _floors(tmp_path, n, RAMP, timezone=None) == {
        "power_floor_mw": by_id["power_mw"],
        "energy_floor_mwh": by_id["energy_mwh"],
    }
    assert (
        _floors(tmp_path, _network(role="generation_side"), RAMP, timezone=None) is None
    )


def test_project_floors_drop_after_a_settings_save(tmp_path, hires, project):
    """GK B's #2750 probe: after the project's settings move, compare must not take the old run's floors."""
    from services import dc_hires_settings

    n = _network()
    _store(tmp_path, hires, n)
    assert _floors(tmp_path, n, RAMP, timezone=None) is not None
    project[dc_hires_settings.KEY]["smoothing"]["recovery_s"] = 60.0
    assert _floors(tmp_path, n, RAMP, timezone=None) is None
    del project[
        dc_hires_settings.KEY
    ]  # nothing stored: the seed-1 defaults, which this run was not made from
    assert _floors(tmp_path, n, RAMP, timezone=None) is None


def test_project_floors_take_only_the_run_unit(tmp_path, hires, project, monkeypatch):
    """The run is made for the first scheduled unit (`run_unit`); another unit's match is never taken."""
    n = _network()
    _store(tmp_path, hires, n)
    n.add(
        "StorageUnit",
        "first",
        bus="ac",
        carrier="battery",
        p_nom=60.0,
        max_hours=1.0,
        efficiency_store=0.9,
        efficiency_dispatch=0.9,
    )
    n.storage_units.loc["first", R.COLUMN] = "load_side"
    monkeypatch.setattr(R, "scheduled", lambda net: ["first", "smooth"])
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is not None
    assert _floors(tmp_path, n, RAMP, timezone=None) is None


def test_an_unreadable_cooling_plant_is_refused_not_read_as_no_run(
    tmp_path, hires, project, monkeypatch
):
    """GK A S2-4: the plant's own refusal reaches the callers by name (compare's
    422 path); any other ValueError in the digest still reads as no run."""
    from services.dc_cooling_plant import CoolingPlantUnreadable

    n = _network()
    _store(tmp_path, hires, n)

    def unreadable(*a, **k):
        raise CoolingPlantUnreadable("plant figures not finite", "dc_load.cooling")

    monkeypatch.setattr(S, "inputs_digest", unreadable)
    with pytest.raises(CoolingPlantUnreadable) as exc:
        S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    assert exc.value.field == "dc_load.cooling"
    with pytest.raises(CoolingPlantUnreadable):
        _floors(tmp_path, n, RAMP, timezone=None)

    def other(*a, **k):
        raise ValueError("not the plant")

    monkeypatch.setattr(S, "inputs_digest", other)
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is None


def test_the_sizing_check_without_a_run_is_the_closed_form_exactly(monkeypatch):
    from services.adequacy import sizing_loop_runner as SL
    from services.solver.envelope_floors import floors_from_envelope

    env = P.dynamic_envelope(_spec())
    closed = floors_from_envelope(env, RAMP)
    n = _network()
    n.add("Bus", "dc")
    n.add("Store", "fast", bus="dc", e_nom_extendable=True)
    n.add("Link", "fast charger", bus0="ac", bus1="dc", p_nom_extendable=True)
    n.stores["charger"] = "fast charger"
    n.stores["smoothing_tier"] = 1.0
    sizes = {"p_sm": 0.0, "e_sm": 0.0}

    def inp(sim):
        return SL.SizingInputs(
            link="l",
            envelope=env,
            ramp_mw_per_min=RAMP,
            sk_mva=1.0,
            pst_limit=1.0,
            transformer_library_mva=(),
            simulated_floors=sim,
        )

    plain = SL._smoothing(n, inp(None), sizes)
    assert plain["cut"] == {
        "p_floor_mw": closed["power_floor_mw"],
        "e_floor_mwh": closed["energy_floor_mwh"],
    }
    assert SL.SizingInputs.__dataclass_fields__["simulated_floors"].default is None
    up = SL._smoothing(
        n,
        inp(
            {"power_floor_mw": closed["power_floor_mw"] + 5.0, "energy_floor_mwh": 0.0}
        ),
        sizes,
    )
    assert up["cut"] == {
        "p_floor_mw": closed["power_floor_mw"] + 5.0,
        "e_floor_mwh": closed["energy_floor_mwh"],
    }
    # DC07-FLOORS-1: both floors are shown beside the max; without a run nothing is added.
    assert up["floors"] == {
        "closed_form": {
            "power_floor_mw": closed["power_floor_mw"],
            "energy_floor_mwh": closed["energy_floor_mwh"],
        },
        "simulated": {
            "power_floor_mw": closed["power_floor_mw"] + 5.0,
            "energy_floor_mwh": 0.0,
        },
    }
    assert "floors" not in plain


# -- the schedule write -----------------------------------------------------------------------------------------


def test_apply_writes_the_window_hours_and_zero_elsewhere(tmp_path, hires):
    n = _network()
    run, _ = _store(tmp_path, hires, n)
    m = S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    series = S.apply_schedule(n, "smooth", m)
    got = n.storage_units_t[R.SCHEDULE]["smooth"]
    assert got.equals(series) and (got != 0).sum() == 2
    for w in run.windows:
        assert got.loc[w.snapshot] == w.schedule_mw
    assert R.schedule(n, ["smooth"], n.snapshots)["smooth"].equals(got)


def test_apply_moves_the_lp_fingerprint(tmp_path, hires):
    from tests.test_bess_roles import _fps

    n = _network()
    _store(tmp_path, hires, n)
    before = _fps(n)
    S.apply_schedule(
        n, "smooth", S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    )
    after = _fps(n)
    assert before[0] != after[0] and before[1] != after[1]


@pytest.mark.parametrize(
    "kw,match",
    [
        ({"role": "generation_side"}, "only a load-side battery"),
        ({"role": "both"}, "only a load-side battery"),
        ({"p_nom": 0.5}, "p_nom 0.5 MW is below"),
        ({"max_hours": 1e-6}, "MWh \\(p_nom x max_hours\\) is below"),
        (
            {"snapshots": pd.date_range("2030-01-01", periods=24, freq="h")},
            "not a snapshot",
        ),
    ],
)
def test_apply_refuses_what_the_unit_cannot_follow(tmp_path, hires, kw, match):
    m = _store(tmp_path, hires, _network()) and S.current_run(
        tmp_path, _network(), _spec(), RAMP, "smooth", **CUR
    )
    n = _network(**kw)
    with pytest.raises(L.LoadSmoothingError, match=match):
        S.apply_schedule(n, "smooth", m)
    assert R.SCHEDULE not in n.storage_units_t or n.storage_units_t[R.SCHEDULE].empty


def test_the_energy_check_is_p_nom_times_max_hours(tmp_path, hires):
    m = _store(tmp_path, hires, _network()) and S.current_run(
        tmp_path, _network(), _spec(), RAMP, "smooth", **CUR
    )
    energy = {r["id"]: r["value"] for r in m["requirements"]}["nameplate_mwh"]
    n = _network(p_nom=60.0, max_hours=1.01 * energy / 60.0)
    assert (S.apply_schedule(n, "smooth", m) != 0).sum() == 2


def test_a_non_finite_schedule_is_refused(tmp_path, hires):
    m = _store(tmp_path, hires, _network()) and S.current_run(
        tmp_path, _network(), _spec(), RAMP, "smooth", **CUR
    )
    m = {**m, "schedule": [[m["schedule"][0][0], float("nan")], *m["schedule"][1:]]}
    n = _network()
    with pytest.raises(L.LoadSmoothingError, match="non-finite"):
        S.apply_schedule(n, "smooth", m)
    assert R.SCHEDULE not in n.storage_units_t


def test_an_extendable_unit_takes_any_size(tmp_path, hires):
    m = _store(tmp_path, hires, _network()) and S.current_run(
        tmp_path, _network(), _spec(), RAMP, "smooth", **CUR
    )
    n = _network(p_nom=0.0, extendable=True)
    assert (S.apply_schedule(n, "smooth", m) != 0).sum() == 2


def test_a_missing_unit_is_refused():
    with pytest.raises(L.LoadSmoothingError, match="not a StorageUnit"):
        S._unit_params(_network(), "nope")


def test_a_multi_period_network_takes_the_hour_in_each_period(tmp_path, hires):
    m = _store(tmp_path, hires, _network()) and S.current_run(
        tmp_path, _network(), _spec(), RAMP, "smooth", **CUR
    )
    hours = pd.date_range("2028-01-01", periods=8784, freq="h")
    n = _network(snapshots=pd.MultiIndex.from_product([[2030, 2035], hours]))
    s = S.apply_schedule(n, "smooth", m)
    assert (s != 0).sum() == 4


# -- the gated path ---------------------------------------------------------------------------------------------


@pytest.fixture
def gate(monkeypatch, project, tmp_path):
    from types import SimpleNamespace

    calls = []
    holder = {"project": project, "home": tmp_path}
    stack = [("user-edit",)]  # the user's own last undo step
    holder["stack"] = stack

    def push(*a, **k):
        calls.append("undo")
        if holder.get("skip_undo"):
            return None
        entry = (f"step-{len(stack)}",)
        stack.append(entry)
        if holder.get("later"):  # another step lands above ours before the rollback
            stack.append(holder["later"])
        return entry

    def discard(token, *a, **k):
        calls.append("pop")
        for i, e in enumerate(stack):
            if e is token:
                del stack[i]
                return True
        return False

    monkeypatch.setattr(
        "services.pypsa_service.PyPSAService.get_lock",
        staticmethod(lambda: threading.Lock()),
    )
    monkeypatch.setattr(
        "services.pypsa_service.PyPSAService.get_network",
        staticmethod(lambda: holder["n"]),
    )
    monkeypatch.setattr(  # the open project: ``holder["home"]`` with ``holder["n"]`` loaded
        "services.pypsa_service.PyPSAService.get_active_context",
        staticmethod(
            lambda: SimpleNamespace(
                storage_dir=None if holder["home"] is None else str(holder["home"]),
                network=holder.get("n"),
            )
        ),
    )
    monkeypatch.setattr("services.network_undo.push_undo_snapshot", push)
    monkeypatch.setattr("services.undo_service.discard", discard)
    monkeypatch.setattr(
        "services.undo_service.pop_entry",
        lambda *a, **k: pytest.fail("rollback must drop its own step by token"),
    )
    monkeypatch.setattr(
        "services.dirty_state.bump_revision", lambda *a, **k: calls.append("rev") or 7
    )
    monkeypatch.setattr(
        "services.dirty_state.mark_dirty", lambda *a, **k: calls.append("dirty")
    )
    monkeypatch.setattr(
        "services.dirty_state.bump_inputs", lambda *a, **k: calls.append("inputs")
    )

    def clear(n):
        calls.append("clear")
        if holder.get("clear_raises"):
            raise RuntimeError("clear failed")

    monkeypatch.setattr("services.dispatch_status.clear_dispatch", clear)

    def refuse_if_study_running(action, **k):
        calls.append("busy?")
        if holder.get("busy"):
            from fastapi import HTTPException

            raise HTTPException(
                409, {"error_kind": "study_running", "message": f"cannot {action}"}
            )

    monkeypatch.setattr(
        "services.pypsa_service.PyPSAService.refuse_if_study_running",
        staticmethod(refuse_if_study_running),
    )
    return holder, calls


def test_the_gated_write_records_undo_and_bumps(tmp_path, hires, gate):
    holder, calls = gate
    holder["n"] = _network()
    _store(tmp_path, hires, holder["n"])
    out = S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert out == {"unit": "smooth", "network_revision": 7, "hours": 2}
    assert calls == ["busy?", "undo", "rev", "dirty", "clear", "inputs"]
    assert (holder["n"].storage_units_t[R.SCHEDULE]["smooth"] != 0).sum() == 2


def test_the_gated_write_refuses_a_stale_run_before_any_change(tmp_path, hires, gate):
    holder, calls = gate
    holder["n"] = _network()
    _store(tmp_path, hires, holder["n"])
    with pytest.raises(L.LoadSmoothingError, match="stale or missing"):
        S.apply_schedule_gated(tmp_path, RAMP + 1.0, timezone=None)
    assert calls == [] and R.SCHEDULE not in holder["n"].storage_units_t


@pytest.mark.parametrize("change", ["settings", "load", "timezone", "spec"])
def test_the_gated_write_refuses_when_the_projects_inputs_moved(
    tmp_path, hires, gate, change
):
    """DC 07c: the gated write judges the run from the project's inputs, never the run's own copy."""
    from services import dc_hires_settings

    holder, calls = gate
    holder["n"] = _network()
    _store(tmp_path, hires, holder["n"])
    project, tz = holder["project"], None
    if change == "settings":
        project[dc_hires_settings.KEY]["smoothing"]["recovery_s"] = 60.0
    elif change == "load":
        project[dc_hires_settings.KEY]["load"]["seed"] = 6
    elif change == "timezone":
        tz = "Europe/Berlin"
    else:
        project["dc_load"]["spec"] = _spec(41.0).model_dump(mode="json")
    with pytest.raises(L.LoadSmoothingError, match="stale or missing"):
        S.apply_schedule_gated(tmp_path, RAMP, timezone=tz)
    assert calls == [] and R.SCHEDULE not in holder["n"].storage_units_t


def test_the_gated_write_refuses_by_name_while_a_study_runs(tmp_path, hires, gate):
    from fastapi import HTTPException

    holder, calls = gate
    holder["n"] = _network()
    holder["busy"] = True
    _store(tmp_path, hires, holder["n"])
    with pytest.raises(HTTPException) as exc:
        S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert (
        exc.value.status_code == 409
        and exc.value.detail["error_kind"] == "study_running"
    )
    assert calls == [
        "busy?"
    ]  # refused before the undo step: nothing recorded, nothing written
    assert (
        holder["stack"] == [("user-edit",)]
        and R.SCHEDULE not in holder["n"].storage_units_t
    )


@pytest.mark.parametrize("where", ["another_project", "no_network", "no_project_open"])
def test_the_gated_write_refuses_a_project_that_is_not_the_open_one(
    tmp_path, hires, gate, where
):
    """GK A C1: a project's schedule is never written onto another project's network."""
    holder, calls = gate
    holder["n"] = n = _network()
    _store(tmp_path, hires, n)
    if where == "another_project":
        holder["home"] = tmp_path / "elsewhere"
    elif where == "no_project_open":
        holder["home"] = None
    else:
        holder["n"] = None
    with pytest.raises(S.ProjectNotOpen, match="not the open one"):
        S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert calls == [] and holder["stack"] == [("user-edit",)]
    assert R.SCHEDULE not in n.storage_units_t


def test_a_failed_gated_write_restores_and_drops_its_undo_step(tmp_path, hires, gate):
    holder, calls = gate
    holder["n"] = _network(p_nom=0.5)
    holder["n"].storage_units_t[R.SCHEDULE] = pd.DataFrame(
        {"smooth": np.full(8784, 0.0)}, index=holder["n"].snapshots
    )
    before = holder["n"].storage_units_t[R.SCHEDULE].copy()
    _store(tmp_path, hires, holder["n"])
    with pytest.raises(L.LoadSmoothingError, match="p_nom"):
        S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert calls == ["busy?", "undo", "pop", "inputs"]
    assert holder["n"].storage_units_t[R.SCHEDULE].equals(before)


def test_a_skipped_undo_step_refuses_and_keeps_the_users_undo(tmp_path, hires, gate):
    holder, calls = gate
    holder["n"] = _network()
    holder["skip_undo"] = True
    _store(tmp_path, hires, holder["n"])
    with pytest.raises(L.LoadSmoothingError, match="undo step could not be recorded"):
        S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert holder["stack"] == [("user-edit",)] and "pop" not in calls
    assert R.SCHEDULE not in holder["n"].storage_units_t


def test_a_failed_write_leaves_the_users_undo_on_top(tmp_path, hires, gate):
    holder, _ = gate
    holder["n"] = _network(p_nom=0.5)
    _store(tmp_path, hires, holder["n"])
    with pytest.raises(L.LoadSmoothingError, match="p_nom"):
        S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert holder["stack"] == [("user-edit",)]


@pytest.mark.parametrize("prior", [True, False])
def test_a_failure_after_the_write_restores_the_frame_and_drops_the_step(
    tmp_path, hires, gate, prior
):
    holder, calls = gate
    holder["n"] = n = _network()
    holder["clear_raises"] = True
    if prior:
        n.storage_units_t[R.SCHEDULE] = pd.DataFrame(
            {"smooth": np.linspace(-1.0, 1.0, 8784)}, index=n.snapshots
        )
        before = n.storage_units_t[R.SCHEDULE].copy()
    _store(tmp_path, hires, n)
    with pytest.raises(RuntimeError, match="clear failed"):
        S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert calls == ["busy?", "undo", "rev", "dirty", "clear", "pop", "inputs"]
    assert holder["stack"] == [("user-edit",)]
    if prior:
        pd.testing.assert_frame_equal(n.storage_units_t[R.SCHEDULE], before)
        assert (
            n.storage_units_t[R.SCHEDULE].to_numpy().tobytes()
            == before.to_numpy().tobytes()
        )
    else:
        assert R.SCHEDULE not in n.storage_units_t


def test_current_run_reads_while_the_lock_is_held_elsewhere(tmp_path, hires):
    from services.pypsa_service import PyPSAService

    n = _network()
    _store(tmp_path, hires, n)
    held, release, out = threading.Event(), threading.Event(), {}

    def holder():
        with PyPSAService.get_lock():
            held.set()
            release.wait(30)

    t = threading.Thread(target=holder)
    t.start()
    try:
        assert held.wait(10)
        reader = threading.Thread(
            target=lambda: out.update(
                m=S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR),
                floors=_floors(tmp_path, n, None, timezone=None),
            )
        )
        reader.start()
        reader.join(10)
        assert not reader.is_alive(), "current_run waited on the network lock"
        assert out["m"] is not None and out["floors"] is None
    finally:
        release.set()
        t.join()


def test_a_rollback_drops_its_own_step_not_the_top(tmp_path, hires, gate):
    holder, _ = gate
    holder["n"] = _network(p_nom=0.5)
    holder["later"] = ("another-edit",)
    _store(tmp_path, hires, holder["n"])
    with pytest.raises(L.LoadSmoothingError, match="p_nom"):
        S.apply_schedule_gated(tmp_path, RAMP, timezone=None)
    assert holder["stack"] == [("user-edit",), ("another-edit",)]


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"requirements": []},
        {"requirements": [{"id": "power_mw", "value": "x"}]},
        {
            "requirements": [
                {"id": "power_mw", "value": float("nan")},
                {"id": "energy_mwh", "value": 1.0},
            ]
        },
    ],
)
def test_a_malformed_manifest_gives_no_floors(bad):
    assert S.smoothing_floors(bad) is None
