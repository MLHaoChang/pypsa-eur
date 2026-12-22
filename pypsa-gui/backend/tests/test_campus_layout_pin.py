# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 14 S3, the campus study's layout pin (GK A (54) Q1, conditions 1 and 2).

``draft()`` records the digest of the marker's layout beside the campus file;
the run copies it into a sidecar of its own; ``_stale`` compares that with
the marker's layout now. No layout on either side writes no file."""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi import HTTPException

import project_templates.eh_templates as T
from services import campus_electrical_service as ce
from services import dc_layout as L
from services import project_registry
from services.template_marker import MARKER_FILE
from tests.test_campus_du_draft import du_project  # noqa: F401 - fixture
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures

SETTINGS = {"k": 1, "invest": False, "profile": "generic_assumed"}


def _fresh(project) -> bool:
    pin = ce._layout_pin(project, ce.campus_dir(project))
    try:
        return pin.recorded == pin.read()
    except Exception:  # noqa: BLE001 - an unreadable marker layout is stale
        return False


def _set_marker(project, body):
    """The project's ``dc_load`` marker as created from ``body``."""
    spec = T.dc_load_spec("eh_datacenter", body)
    path = project_registry.project_dir(project) / MARKER_FILE
    path.write_text(json.dumps({"dc_load": T.dc_load_meta("eh_datacenter", spec)}))


def _record_run(project):
    """The run's sidecar as a run copies it from the draft's record."""
    d = ce.campus_dir(project)
    (d / "run").mkdir(exist_ok=True)
    (d / "run" / ce.LAYOUT_USED_FILE).write_text(
        (d / ce.LAYOUT_DRAFTED_FILE).read_text()
    )


def test_the_digest_is_canonical_json_of_the_drafted_layout():
    drafted = {"units": {"du01": {"compute": {"count": 2}}}, "feeder_km": 0.3}
    text = '{"feeder_km": 0.3, "units": {"du01": {"compute": {"count": 2}}}}'
    assert L.digest(drafted) == hashlib.sha256(text.encode()).hexdigest()
    assert L.digest(None) is None


def test_no_layout_on_either_side_writes_no_file_and_is_fresh(hub):  # noqa: F811
    ce.draft(hub)
    d = ce.campus_dir(hub)
    assert not (d / ce.LAYOUT_DRAFTED_FILE).exists()
    ce.run(hub, SETTINGS)
    assert not (d / "run" / ce.LAYOUT_USED_FILE).exists()
    assert _fresh(hub)
    assert ce.get_state(hub)["stale"] is False


def test_the_run_copies_the_drafted_record_and_a_removed_layout_is_stale(
    hub,  # noqa: F811
    monkeypatch,
):
    ce.draft(hub)
    d = ce.campus_dir(hub)
    drafted = {"sha256": "ab" * 32}
    (d / ce.LAYOUT_DRAFTED_FILE).write_text(json.dumps(drafted))
    with monkeypatch.context() as m:  # the layout the campus was drafted from
        m.setattr(L, "digest", lambda layout: drafted["sha256"])
        ce.run(hub, SETTINGS)
        assert ce.get_state(hub)["stale"] is False
    assert json.loads((d / "run" / ce.LAYOUT_USED_FILE).read_text()) == drafted
    assert ce.get_state(hub)["stale"] is True


def test_a_campus_drafted_from_another_layout_does_not_run(hub):  # noqa: F811
    ce.draft(hub)
    d = ce.campus_dir(hub)
    # A campus drafted from a layout the marker no longer has.
    (d / ce.LAYOUT_DRAFTED_FILE).write_text(json.dumps({"sha256": "ab" * 32}))
    with pytest.raises(HTTPException) as err:
        ce.run(hub, SETTINGS)
    assert err.value.detail["error_kind"] == "campus_file_behind"
    assert not (d / "run" / ce.LAYOUT_USED_FILE).exists()


def test_draft_records_the_layout_and_the_preview_does_not(du_project):  # noqa: F811
    d = ce.campus_dir(du_project)
    ce.planned_draft(du_project)
    assert not (d / ce.LAYOUT_DRAFTED_FILE).exists()
    ce.draft(du_project)
    rec = json.loads((d / ce.LAYOUT_DRAFTED_FILE).read_text())
    assert rec == {"sha256": L.digest(ce.project_layout(du_project))}
    # A redraft without the layout removes the record.
    _set_marker(du_project, {})
    ce.draft(du_project, overwrite=True)
    assert not (d / ce.LAYOUT_DRAFTED_FILE).exists()


def test_the_pin_follows_the_marker(du_project):  # noqa: F811
    ce.draft(du_project)
    _record_run(du_project)
    assert _fresh(du_project)
    # The marker edited with no redraft.
    _set_marker(du_project, {"layout": {"feeder": {"length_km": 0.5}}})
    assert not _fresh(du_project)
    # The layout removed.
    _set_marker(du_project, {})
    assert not _fresh(du_project)
    # Back as drafted: fresh again.
    _set_marker(du_project, {"layout": {}})
    assert _fresh(du_project)


def test_a_phases_edit_that_moves_the_derived_counts_is_stale(du_project):  # noqa: F811
    ce.draft(du_project)
    _record_run(du_project)
    before = ce.project_layout(du_project)
    it = T.dc_load_spec("eh_datacenter", {}).phases[0].it_mw
    _set_marker(
        du_project, {"layout": {}, "phases": [{"cod": "2030-01-01", "it_mw": it / 2}]}
    )
    assert ce.project_layout(du_project) != before
    assert not _fresh(du_project)


def test_a_layout_campus_without_a_record_is_stale(du_project):  # noqa: F811
    # A campus drafted before S3 (the known edge in the issue).
    ce.draft(du_project)
    assert not _fresh(du_project)


@pytest.mark.parametrize("bad", ["not json", '{"x": 1}', "[]", '{"sha256": 3}'])
def test_an_unreadable_run_record_reads_stale_whatever_the_marker_holds(hub, bad):  # noqa: F811
    # GK A (54) A1: fail closed. The hub has no layout, so a record read as
    # "none" would read fresh.
    ce.draft(hub)
    ce.run(hub, SETTINGS)
    assert ce.get_state(hub)["stale"] is False
    (ce.campus_dir(hub) / "run" / ce.LAYOUT_USED_FILE).write_text(bad)
    assert ce.get_state(hub)["stale"] is True
