"""
A campus declares its plant (GC-04e): a study run from the app on a campus
whose ``pcc.plant`` names its grid-following converter and PoC transformer
writes PSS/E packs with REPCA1, one psspy script per test-battery case and,
when the project's store holds a model set frozen from this campus, its
citation. A campus without the key writes the bundles a plain
``psse_campus`` call writes, whatever the store holds.

The drafted island campus has one grid-following converter, ``PV``
(``gfl_qu``), behind ``GRID_IMPORT``, the transformer at the PCC ``GRID``.
"""
import datetime
import json

import yaml

from gridspine.ingest.aggregate import freeze
from gridspine.schema.model_set import manifest
from services import campus_electrical_service as ce
from services.grid_compliance import model_sets as store
from tests import test_campus_electrical_service as _ces
from tests.test_campus_island_hours_run import _island_campus, _run
from tests.test_campus_island_tables import _sidecar
from tests.test_campus_psse_bundles import _tree

hub, user_and_db = _ces.hub, _ces.user_and_db

T0 = datetime.datetime(2026, 12, 3, 9, 0, tzinfo=datetime.UTC)
#: The test battery's psspy scripts (``gridspine.handoff.test_battery``), one per case.
SCRIPTS = [
    "run_f_ramp_skmax_xrmax_down.py",
    "run_f_ramp_skmax_xrmax_up.py",
    "run_f_step_skmax_xrmax_down.py",
    "run_f_step_skmax_xrmax_up.py",
    "run_fault_1ph_skmax_xrmax_v000.py",
    "run_fault_1ph_skmax_xrmax_v020.py",
    "run_fault_1ph_skmax_xrmax_v050.py",
    "run_fault_1ph_skmax_xrmin_v000.py",
]


#: PV (machine 1 on MV, bus 2): one REPCA1 measuring GRID_IMPORT from MV (bus 2) to the PCC GRID (bus 1).
REPCA1 = ["     2 'REPCA1' '1 '     1     2     1  '1 '     0     1     1"]


def _campus_file(project):
    return ce.campus_dir(project) / ce.CAMPUS_FILE


def _declare(project, plant=None):
    path = _campus_file(project)
    spec = yaml.safe_load(path.read_text())
    spec["campus"]["pcc"]["plant"] = plant or {"unit": "PV", "transformer": "GRID_IMPORT"}
    ce.save_campus(project, yaml.safe_dump(spec, sort_keys=False))
    return spec


def _frozen(project, spec, now=T0):
    ms = freeze(spec, {"network": "test"}, aggregated=False, now=now)
    store.save(ce.campus_dir(project) / store.MODEL_SETS_DIR, ms)
    return ms


def _status(run):
    return json.loads((run / ce.PSSE_STATUS_FILE).read_text())


def _packs(run):
    status = _status(run)
    assert status["bundles"], "the island campus has island hours"
    return [(name, run / "psse" / name / "psse_v35") for name in status["bundles"]]


def test_a_declared_plant_and_its_frozen_model_set_reach_every_pack(hub):
    _sidecar(hub)
    _island_campus(hub)
    ms = _frozen(hub, _declare(hub))
    run = _run(hub)
    status = _status(run)
    assert {k: status[k] for k in ("plant", "model_set")} == {"plant": "PV", "model_set": ms.model_set_id}
    assert "model_set_note" not in status
    packs = _packs(run)
    assert len(packs) >= 1
    for name, pack in packs:
        m = json.loads((pack / "manifest.json").read_text())
        dyr = (pack / f"{name}.dyr").read_text().splitlines()
        assert [ln for ln in dyr if "'REPCA1'" in ln] == REPCA1
        assert sorted(p.name for p in pack.glob("run_*.py")) == SCRIPTS
        assert m["model_set"] == manifest(ms, "detailed")
        assert m["plant_controller_not_written"] is None and m["scripts_not_written"] is None


def test_without_a_frozen_model_set_the_packs_hold_the_plant_and_say_why_nothing_is_cited(hub):
    _sidecar(hub)
    _island_campus(hub)
    _declare(hub)
    run = _run(hub)
    status = _status(run)
    assert (status["plant"], status["model_set"], status["model_set_note"]) == ("PV", None, ce.PSSE_NOT_CITED)
    for name, pack in _packs(run):
        m = json.loads((pack / "manifest.json").read_text())
        assert [ln for ln in (pack / f"{name}.dyr").read_text().splitlines() if "'REPCA1'" in ln] == REPCA1
        assert sorted(p.name for p in pack.glob("run_*.py")) == SCRIPTS
        assert m["model_set"] is None


def test_a_campus_edited_after_its_freeze_is_not_cited(hub):
    _sidecar(hub)
    _island_campus(hub)
    spec = _declare(hub)
    _frozen(hub, spec)
    spec["campus"]["name"] = "EDITED"
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    status = _status(_run(hub))
    assert (status["model_set"], status["model_set_note"]) == (None, ce.PSSE_NOT_CITED)


def test_the_latest_freeze_of_the_campus_is_cited(hub):
    _sidecar(hub)
    _island_campus(hub)
    spec = _declare(hub)
    _frozen(hub, spec)
    later = freeze(spec, {"network": "test2"}, aggregated=False, now=T0 + datetime.timedelta(hours=1))
    store.save(ce.campus_dir(hub) / store.MODEL_SETS_DIR, later)
    assert _status(_run(hub))["model_set"] == later.model_set_id


def test_a_campus_without_the_key_is_passed_as_before_whatever_the_store_holds(hub):
    from gridspine.drivers import campus_study as cs

    _sidecar(hub)
    _island_campus(hub)
    _frozen(hub, yaml.safe_load(_campus_file(hub).read_text()))  # the store matches this campus
    run = _run(hub)
    assert list(_status(run)) == ["bundles"]
    mine = _tree(run / "psse")
    cs.psse_campus(run, cs.island_hours(run))  # today's call, on the same run
    assert _tree(run / "psse") == mine
    for name, pack in _packs(run):
        assert json.loads((pack / "manifest.json").read_text())["model_set"] is None
        assert not list(pack.glob("run_*.py"))


def test_a_plant_the_campus_refuses_fails_the_save_not_the_study(hub):
    _sidecar(hub)
    _island_campus(hub)
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        _declare(hub, {"unit": "BESS", "transformer": "GRID_IMPORT"})
    assert "pcc.plant.unit: 'BESS' is not a grid-following converter" in str(err.value.detail)
