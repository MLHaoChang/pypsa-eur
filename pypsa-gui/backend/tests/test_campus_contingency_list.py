# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Grid-compliance 26: the TSO's contingency list, stored with the campus and taken by the run's planning
screen (TRGC 15). The upload reports each unmatched or unsupported element with its line; the planning row
names the list and never reads pass while any contingency of it is left out."""

import json
import os

import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services.adequacy import grid_readiness as G
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures
from tests.test_grid_readiness_motor_start import _site

SETTINGS = {"k": 1, "invest": False, "profile": "generic_assumed"}
#: The hub campus has one branch, the grid transformer between RAW buses 1 and 2 (circuit 1); GHOST names
#: a circuit 9 that is not there.
GOOD = "CONTINGENCY GRID_MV\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1\nEND\n"
GHOST = "CONTINGENCY GHOST\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 9\nEND\n"
WITH_GHOST = (GOOD + GHOST + "END\n").encode()


@pytest.fixture
def drafted(hub):  # noqa: F811
    ce.draft(hub)
    return hub


def _store(project):
    return ce.campus_dir(project) / ce.CONTINGENCY_DIR


def _net(project):
    spec = yaml.safe_load((ce.campus_dir(project) / ce.CAMPUS_FILE).read_text())
    return ce.cs.build_campus(spec).net


def _planning_row(project):
    d = ce.campus_dir(project).parent
    rows = G.grid_readiness(d, _site(), "generic_assumed", profile_dirs=(ce.grid_codes_dir(project),))["rows"]
    return next(r for r in rows if r["id"] == G.PLANNING_ID)


def _refused(project, status, kind, field, data=WITH_GHOST, filename="tso.con", conmap=None):
    with pytest.raises(HTTPException) as e:
        ce.put_contingency_list(project, data, filename, conmap)
    assert e.value.status_code == status, e.value.detail
    assert e.value.detail["error_kind"] == kind and e.value.detail["field"] == field
    assert not (_store(project) / ce.CONTINGENCY_META).exists()
    msg = e.value.detail["message"]
    assert "'" not in msg and "_" not in msg.replace(".conmap.csv", "")  # no repr quote, no engine key
    return msg


# ── the upload ───────────────────────────────────────────────────────────────


def test_an_unmatched_branch_is_reported_with_its_line_at_upload(drafted):
    got = ce.put_contingency_list(drafted, WITH_GHOST, "TSO list 2026.con")
    assert got["has_list"] and got["filename"] == "TSO list 2026.con" and got["format"] == "con"
    report = got["report"]
    assert report["matched"] == 1 and report["excluded"] == ["GHOST"]
    assert report["unmatched"] == [{
        "contingency_id": "GHOST", "line": 5, "element": report["unmatched"][0]["element"],
        "reason": "unknown_circuit", "reason_text": "no branch with that circuit between those buses"}]
    assert "CKT 9" in report["unmatched"][0]["element"]
    assert ce.get_contingency_list(drafted) == got


def test_the_list_is_stored_under_a_fixed_name_and_the_filename_is_metadata(drafted):
    got = ce.put_contingency_list(drafted, WITH_GHOST, "../../evil name.con")
    assert sorted(p.name for p in _store(drafted).iterdir()) == ["meta.json", "tso.con"]
    assert (_store(drafted) / "tso.con").read_bytes() == WITH_GHOST
    assert got["filename"] == "evil name.con"


def test_a_marked_con_is_stored_with_its_label_map(drafted, tmp_path):
    from gridspine.handoff.contingencies import write_con
    from gridspine.static.contingency_set import branch_contingencies

    net = _net(drafted)
    write_con(branch_contingencies(net), net, tmp_path / "x.con")
    data, conmap = (tmp_path / "x.con").read_bytes(), (tmp_path / "x.conmap.csv").read_bytes()
    got = ce.put_contingency_list(drafted, data, "x.con", conmap)
    assert got["conmap"] is True and got["report"] == {"matched": 1, "excluded": [], "unmatched": []}
    assert sorted(p.name for p in _store(drafted).iterdir()) == ["meta.json", "tso.con", "tso.conmap.csv"]
    # a CSV replacing it leaves only the CSV's files
    from gridspine.handoff.contingencies import write_contingencies

    write_contingencies(branch_contingencies(net), net, tmp_path / "x.csv")
    ce.put_contingency_list(drafted, (tmp_path / "x.csv").read_bytes(), "x.csv")
    assert sorted(p.name for p in _store(drafted).iterdir()) == ["meta.json", "tso.csv"]
    assert ce.get_contingency_list(drafted)["format"] == "csv"


def test_the_size_cap_is_named_and_refused_with_413(drafted):
    big = WITH_GHOST + b" " * (ce.MAX_CONTINGENCY_BYTES - len(WITH_GHOST) + 1)
    assert _refused(drafted, 413, "campus_contingency_list_too_large", "file", data=big) == "File: larger than 1 MB"
    _refused(drafted, 413, "campus_contingency_list_too_large", "conmap", conmap=big)


def test_exactly_at_the_cap_is_not_refused_for_size(drafted):
    data = WITH_GHOST + b"\n" * (ce.MAX_CONTINGENCY_BYTES - len(WITH_GHOST))
    assert ce.put_contingency_list(drafted, data, "tso.con")["has_list"]


@pytest.mark.parametrize("kw, field, start", [
    ({"filename": "tso.txt"}, "file", "File: upload the list as"),
    ({"filename": None}, "file", "File: upload the list as"),
    ({"filename": "f" * 197 + ".con"}, "file", "File: name longer"),
    ({"data": b"\xff\xfe\x00bad"}, "file", "File: not UTF-8"),
    ({"filename": "tso.csv", "conmap": b"label,contingency_id\n"}, "conmap", "Label map: only a .con"),
    ({"conmap": b"label,contingency_id\nC1,X\n"}, "conmap", "Label map: this .con names"),
    ({"data": b"COM gridspine conmap x.conmap.csv\n" + WITH_GHOST}, "conmap", "Label map: this .con was"),
    ({"data": b"COM gridspine conmap x.conmap.csv\n" + WITH_GHOST, "conmap": b"label,contingency_id\nC1,X\n"},
     "conmap", "Label map: it does not match"),
    ({"data": b"CONTINGENCY A\n OPEN BRANCH 1 2\nEND\nEND\n"}, "file", "File: line 2 cannot be read"),
    ({"data": GOOD.encode()}, "file", "File: the list cannot be read to its end"),
])
def test_a_list_that_does_not_read_is_a_422_that_names_the_field_and_stores_nothing(drafted, kw, field, start):
    msg = _refused(drafted, 422, "campus_contingency_list_invalid", field, **kw)
    assert msg.startswith(start), msg


def test_no_campus_yet_is_a_422(hub):  # noqa: F811
    msg = _refused(hub, 422, "campus_contingency_list_no_campus", "file")
    assert msg.startswith("Save the campus first")


def test_a_failed_record_write_leaves_the_earlier_list(drafted, monkeypatch):
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    before = {p.name: p.read_bytes() for p in _store(drafted).iterdir()}
    real = os.replace

    def failing(src, dst):
        if str(dst).endswith(ce.CONTINGENCY_META):
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", failing)
    with pytest.raises(OSError):
        ce.put_contingency_list(drafted, (GOOD + "END\n").encode(), "second.con")
    monkeypatch.setattr(os, "replace", real)
    assert {p.name: p.read_bytes() for p in _store(drafted).iterdir() if not p.name.startswith(".")} == before


def test_delete_removes_the_list(drafted):
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    assert ce.delete_contingency_list(drafted) == {"has_list": False}
    assert ce.get_contingency_list(drafted) == {"has_list": False}
    assert list(_store(drafted).iterdir()) == []


# ── the run and the scorecard row ────────────────────────────────────────────


def test_without_a_list_the_run_screens_the_campus_n1(drafted):
    ce.run(drafted, SETTINGS)
    run = ce.campus_dir(drafted) / "run"
    assert json.loads((run / ce.CONTINGENCY_USED_FILE).read_text()) == {"status": "none"}
    assert json.loads((run / ce.PLANNING_META).read_text())["source"].startswith("campus N-1")
    assert "Not screened from the list" not in _planning_row(drafted)["note"]


def test_an_unmatched_branch_shows_on_the_row_and_the_row_never_reads_pass(drafted):
    ce.put_contingency_list(drafted, WITH_GHOST, "TSO 2026.con")
    ce.run(drafted, SETTINGS)
    run = ce.campus_dir(drafted) / "run"
    meta = json.loads((run / ce.PLANNING_META).read_text())
    assert meta["excluded"] == ["GHOST"] and meta["verdict"] != "pass"
    assert meta["source"].startswith("TSO list TSO 2026.con, uploaded 20")
    assert (run / "tso_contingencies.con").read_bytes() == WITH_GHOST
    row = _planning_row(drafted)
    assert row["verdict"] != "pass"
    assert "Contingencies from TSO list TSO 2026.con, uploaded" in row["note"]
    assert "line 5, OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 9 (no branch with that circuit between those buses)" \
        in row["note"]


def test_a_stored_list_that_cannot_be_read_is_refused_never_replaced_by_the_n1(drafted):
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    (_store(drafted) / "tso.con").unlink()
    ce.run(drafted, SETTINGS)
    run = ce.campus_dir(drafted) / "run"
    assert not (run / ce.PLANNING_META).exists()
    assert json.loads((run / ce.PLANNING_ERROR).read_text())["error"] == ce.CONTINGENCY_UNREADABLE
    assert _planning_row(drafted)["verdict"] == "unknown"
    assert ce.get_contingency_list(drafted)["unreadable"] is True


def test_a_new_or_removed_list_marks_the_run_stale(drafted):
    ce.run(drafted, SETTINGS)
    assert ce.get_state(drafted)["stale"] is False
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    assert ce.get_state(drafted)["stale"] is True
    ce.run(drafted, SETTINGS)
    assert ce.get_state(drafted)["stale"] is False
    ce.put_contingency_list(drafted, WITH_GHOST, "renamed.con")  # the same bytes: not stale
    assert ce.get_state(drafted)["stale"] is False
    ce.delete_contingency_list(drafted)
    assert ce.get_state(drafted)["stale"] is True
