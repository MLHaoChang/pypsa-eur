"""The TRGC chain is in force only under an SAGC/TRGC grid code (owner decisions GRID-04, GRID-04a/b).

``in_force`` says whether it applies and why; every tracker write is refused with ``gc_not_in_force``
otherwise, judged under the tracker's lock from the grid code as it is now (GK A G4-7). Reads stay open
and stored records are never deleted. A project that already holds records and has no grid code set
keeps the chain until one is set (GRID-04b).
"""

import json

import pytest
import yaml
from sqlalchemy import select

from db.models import Project
from services import campus_electrical_service as ce
from services import grid_code_setting as gcs
from services.grid_compliance import in_force as gif
from services.grid_compliance import store, tracker

NAME = "Gate Plant"
BASE = f"/api/grid-compliance/{NAME}"


@pytest.fixture
def plant(client, api_project, _auth_db):
    api_project(NAME)
    _engine, session_local = _auth_db
    with session_local() as db:
        project = db.execute(select(Project).where(Project.name == NAME)).scalar_one()
        db.expunge(project)
    return project


def _records(project, codes=("01", "02")):
    """Tracker records written as an earlier version would have: straight to the file."""
    path = store.tracker_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "deliverables": {c: {"status": "data"} for c in codes},
            }
        )
    )


def _state(project):
    return tracker.state(project)


def _refused(project):
    with pytest.raises(store.GridComplianceError) as exc:
        tracker.set_status(project, "01", "data")
    assert exc.value.kind == "gc_not_in_force" and exc.value.status == 409
    return exc.value.message


# ── whether it applies ──────────────────────────────────────────────────────


def test_a_new_project_under_the_default_code_does_not_apply_and_refuses_writes(plant):
    s = _state(plant)
    assert (s["applies"], s["basis"], s["kept"]) == (False, None, 0)
    assert s["grid_code"] == {
        "id": "eu_rfg_dcc_ce",
        "title": "EU RfG (2016/631) and DCC (2016/1388), Continental Europe",
        "source": "default",
        "missing": False,
    }
    assert s["note"].startswith(
        "Grid compliance follows EU RfG (2016/631) and DCC (2016/1388), Continental Europe."
    )
    assert len(s["deliverables"]) == 25  # reads stay open
    message = _refused(plant)
    assert "Nothing was changed." in message and "recorded" not in message
    assert not store.tracker_path(plant).exists()  # nothing written


def test_the_shipped_sagc_profile_puts_the_chain_in_force(plant):
    gcs.put(plant, "sagc_assumed")
    s = _state(plant)
    assert (s["applies"], s["basis"]) == (True, "grid_code")
    tracker.set_status(plant, "01", "data")
    assert _state(plant)["kept"] == 1


def test_the_last_run_on_sagc_puts_it_in_force_too(plant):
    (ce.campus_dir(plant) / ce.SETTINGS_FILE).write_text(
        json.dumps({**ce.DEFAULTS, "profile": "sagc_assumed"})
    )
    s = _state(plant)
    assert (s["applies"], s["basis"], s["grid_code"]["source"]) == (
        True,
        "grid_code",
        "last_run",
    )


def test_a_published_upload_that_declares_trgc_puts_it_in_force(plant):
    from gridspine.drivers.campus_study import load_grid_code

    p = load_grid_code("generic_assumed", raw=True)
    p.pop("name", None)
    ce.grid_codes_dir(plant).mkdir(parents=True, exist_ok=True)
    (ce.grid_codes_dir(plant) / "mine.yaml").write_text(
        yaml.safe_dump(
            {**p, "title": "Uploaded code", "process": "trgc"}, sort_keys=False
        )
    )
    gcs.put(plant, "mine")
    assert _state(plant)["basis"] == "grid_code"
    (ce.grid_codes_dir(plant) / "mine.yaml").write_text(
        yaml.safe_dump({**p, "title": "Uploaded code"}, sort_keys=False)
    )
    assert _state(plant)["applies"] is False


# ── GRID-04b: records from before the setting ───────────────────────────────


def test_records_with_no_code_set_keep_the_chain_until_a_code_is_set(plant):
    _records(plant)
    s = _state(plant)
    assert (s["applies"], s["basis"], s["kept"]) == (True, "legacy_tracker", 2)
    assert s["note"] == gif.LEGACY_NOTE
    tracker.set_status(plant, "03", "data")  # writes still work
    # A last run on another code does not end it; only a set code does.
    (ce.campus_dir(plant) / ce.SETTINGS_FILE).write_text(
        json.dumps({**ce.DEFAULTS, "profile": "generic_assumed"})
    )
    assert _state(plant)["basis"] == "legacy_tracker"
    gcs.put(plant, "eu_rfg_dcc_ce")
    s = _state(plant)
    assert (s["applies"], s["basis"], s["kept"]) == (False, None, 3)
    assert (
        "The 3 deliverables recorded are kept and show again under SAGC/TRGC."
        in _refused(plant)
    )


def test_each_note_writes_trgc_out_once(plant):
    """UX 43: the note under "Grid compliance (TRGC)" spells the abbreviation out, once."""
    notes = [_state(plant)["note"]]  # default code: not in force
    _records(plant)
    notes.append(_state(plant)["note"])  # legacy tracker
    gcs.put(plant, "sagc_assumed")
    notes.append(_state(plant)["note"])  # in force
    assert notes[1] == gif.LEGACY_NOTE
    for note in notes:
        assert note.count("Technical Requirements for Grid Connection") == 1, note
        assert note.index("TRGC (Technical Requirements") == note.index("TRGC"), note


def test_switching_away_and_back_keeps_every_record(plant):
    gcs.put(plant, "sagc_assumed")
    tracker.set_status(plant, "01", "data")
    tracker.set_data(
        plant, "01", [{"item_id": "single-line", "label": "Single-line diagram"}]
    )
    before = store.tracker_path(plant).read_bytes()
    gcs.put(plant, "us_ieee2800_nerc")
    _refused(plant)
    hidden = _state(plant)
    assert hidden["applies"] is False and hidden["kept"] == 1
    assert (
        next(d for d in hidden["deliverables"] if d["code"] == "01")["status"] == "data"
    )  # still readable
    assert store.tracker_path(plant).read_bytes() == before
    gcs.put(plant, "sagc_assumed")
    assert (
        _state(plant)["applies"] is True
        and store.tracker_path(plant).read_bytes() == before
    )


def test_a_set_code_that_no_longer_loads_refuses_naming_it(plant):
    from gridspine.drivers.campus_study import load_grid_code

    p = load_grid_code("sagc_assumed", raw=True)
    p.pop("name", None)
    ce.grid_codes_dir(plant).mkdir(parents=True, exist_ok=True)
    path = ce.grid_codes_dir(plant) / "ksa.yaml"
    path.write_text(yaml.safe_dump({**p, "title": "KSA upload"}, sort_keys=False))
    gcs.put(plant, "ksa")
    tracker.set_status(plant, "01", "data")
    path.unlink()
    s = _state(plant)
    assert (s["applies"], s["grid_code"]["missing"]) == (False, True)
    assert "The project's grid code ksa is not found" in _refused(plant)


def test_an_unreadable_setting_refuses_naming_it_and_keeps_no_legacy_chain(plant):
    _records(plant)
    path = ce.campus_dir(plant) / gcs.GRID_CODE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    before = store.tracker_path(plant).read_bytes()
    s = _state(plant)
    assert (s["applies"], s["basis"], s["kept"]) == (False, None, 2)
    assert s["grid_code"]["missing"] is True and s["grid_code"]["source"] == "set"
    assert s["note"].startswith("The project's grid-code setting (campus_electrical/")
    assert "None" not in s["note"]
    message = _refused(plant)
    assert (
        "cannot be read" in message
        and "The 2 deliverables recorded are kept" in message
    )
    assert store.tracker_path(plant).read_bytes() == before


def test_a_pack_is_refused_before_it_is_rendered(plant, monkeypatch):
    from services.grid_compliance import pack

    def _no_render(*_a, **_k):
        raise AssertionError("rendered a pack the gate refuses")

    monkeypatch.setattr(pack, "_render", _no_render)
    with pytest.raises(store.GridComplianceError) as exc:
        pack.build(plant, "01", include_pdf=False)
    assert exc.value.kind == "gc_not_in_force"


def test_the_gate_reads_the_code_at_write_time_not_a_cached_state(plant):
    gcs.put(plant, "sagc_assumed")
    assert _state(plant)["applies"] is True
    gcs.put(plant, "eu_rfg_dcc_ce")  # changed after the state was read
    _refused(plant)


# ── over HTTP ───────────────────────────────────────────────────────────────


def test_the_route_reads_open_and_refuses_a_write_with_the_kind(client, plant):
    got = client.get(BASE)
    assert got.status_code == 200 and got.json()["applies"] is False
    resp = client.put(f"{BASE}/deliverables/01/status", json={"status": "data"})
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["error_kind"] == "gc_not_in_force"
