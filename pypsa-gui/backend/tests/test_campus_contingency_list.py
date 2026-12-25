# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Grid-compliance 26: the TSO's contingency list, stored with the campus and taken by the run's planning
screen (TRGC 15). The upload reports each unmatched or unsupported element with its line; the planning row
names the list and never reads pass while any contingency of it is left out."""

import hashlib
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
    rows = G.grid_readiness(
        d, _site(), "generic_assumed", profile_dirs=(ce.grid_codes_dir(project),)
    )["rows"]
    return next(r for r in rows if r["id"] == G.PLANNING_ID)


def _refused(
    project, status, kind, field, data=WITH_GHOST, filename="tso.con", conmap=None
):
    with pytest.raises(HTTPException) as e:
        ce.put_contingency_list(project, data, filename, conmap)
    assert e.value.status_code == status, e.value.detail
    assert e.value.detail["error_kind"] == kind and e.value.detail["field"] == field
    assert not (_store(project) / ce.CONTINGENCY_META).exists()
    msg = e.value.detail["message"]
    assert "'" not in msg and "_" not in msg.replace(
        ".conmap.csv", ""
    )  # no repr quote, no engine key
    return msg


# ── the upload ───────────────────────────────────────────────────────────────


def test_an_unmatched_branch_is_reported_with_its_line_at_upload(drafted):
    got = ce.put_contingency_list(drafted, WITH_GHOST, "TSO list 2026.con")
    assert (
        got["has_list"]
        and got["filename"] == "TSO list 2026.con"
        and got["format"] == "con"
    )
    report = got["report"]
    assert report["matched"] == 1 and report["excluded"] == ["GHOST"]
    assert report["unmatched"] == [
        {
            "contingency_id": "GHOST",
            "line": 5,
            "element": report["unmatched"][0]["element"],
            "reason": "unknown_circuit",
            "reason_text": "no branch with that circuit between those buses",
        }
    ]
    assert "CKT 9" in report["unmatched"][0]["element"]
    assert ce.get_contingency_list(drafted) == got


def test_the_list_is_stored_under_a_fixed_name_and_the_filename_is_metadata(drafted):
    got = ce.put_contingency_list(drafted, WITH_GHOST, "../../evil name.con")
    assert sorted(p.name for p in _store(drafted).iterdir()) == ["meta.json", "tso.con"]
    assert (_store(drafted) / "tso.con").read_bytes() == WITH_GHOST
    assert got["filename"] == "evil name.con"


def _marked(project, tmp_path):
    """A .con written by gridspine for the campus (marked), and its label map."""
    from gridspine.handoff.contingencies import write_con
    from gridspine.static.contingency_set import branch_contingencies

    net = _net(project)
    write_con(branch_contingencies(net), net, tmp_path / "x.con")
    return (tmp_path / "x.con").read_bytes(), (tmp_path / "x.conmap.csv").read_bytes()


def test_a_marked_con_is_stored_with_its_label_map(drafted, tmp_path):
    from gridspine.static.contingency_set import branch_contingencies

    net = _net(drafted)
    data, conmap = _marked(drafted, tmp_path)
    got = ce.put_contingency_list(drafted, data, "x.con", conmap)
    assert got["conmap_sha256"] == hashlib.sha256(conmap).hexdigest()
    assert got["report"] == {"matched": 1, "excluded": [], "unmatched": []}
    assert sorted(p.name for p in _store(drafted).iterdir()) == [
        "meta.json",
        "tso.con",
        "tso.conmap.csv",
    ]
    # a CSV replacing it leaves only the CSV's files
    from gridspine.handoff.contingencies import write_contingencies

    write_contingencies(branch_contingencies(net), net, tmp_path / "x.csv")
    ce.put_contingency_list(drafted, (tmp_path / "x.csv").read_bytes(), "x.csv")
    assert sorted(p.name for p in _store(drafted).iterdir()) == ["meta.json", "tso.csv"]
    assert ce.get_contingency_list(drafted)["format"] == "csv"


def test_the_size_cap_is_named_and_refused_with_413(drafted):
    big = WITH_GHOST + b" " * (ce.MAX_CONTINGENCY_BYTES - len(WITH_GHOST) + 1)
    assert (
        _refused(drafted, 413, "campus_contingency_list_too_large", "file", data=big)
        == "File: larger than 1 MB. Upload a list under 1 MB, or split it."
    )
    assert (
        _refused(
            drafted, 413, "campus_contingency_list_too_large", "conmap", conmap=big
        )
        == "Label map: larger than 1 MB. Upload a list under 1 MB, or split it."
    )


def test_exactly_at_the_cap_is_not_refused_for_size(drafted):
    data = WITH_GHOST + b"\n" * (ce.MAX_CONTINGENCY_BYTES - len(WITH_GHOST))
    assert ce.put_contingency_list(drafted, data, "tso.con")["has_list"]


@pytest.mark.parametrize(
    "kw, field, start",
    [
        (
            {"filename": "tso.txt"},
            "file",
            "File: upload the list as a PSS/E .con file or a .csv file.",
        ),
        (
            {"filename": None},
            "file",
            "File: upload the list as a PSS/E .con file or a .csv file.",
        ),
        (
            {"filename": "f" * 197 + ".con"},
            "file",
            "File: name longer than 200 characters. Rename the file and upload it again.",
        ),
        (
            {"data": b"\xff\xfe\x00bad"},
            "file",
            "File: not UTF-8 text; save it as UTF-8 and upload it again.",
        ),
        (
            {"filename": "tso.csv", "conmap": b"label,contingency_id\n"},
            "conmap",
            "Label map: only a .con list takes a label map; upload the .con with it, or leave the label map out.",
        ),
        (
            {"conmap": b"label,contingency_id\nC1,X\n"},
            "conmap",
            "Label map: this .con names its contingencies itself and takes no label map; leave the label map out.",
        ),
        (
            {"data": b"COM gridspine conmap x.conmap.csv\n" + WITH_GHOST},
            "conmap",
            "Label map: this .con was written with a label map; upload its .conmap.csv file with it.",
        ),
        (
            {
                "data": b"COM gridspine conmap x.conmap.csv\n" + WITH_GHOST,
                "conmap": b"label,contingency_id\nC1,X\n",
            },
            "conmap",
            "Label map: it does not match this .con. Upload the .conmap.csv written with this .con.",
        ),
        (
            {"data": b"CONTINGENCY A\n OPEN BRANCH 1 2\nEND\nEND\n"},
            "file",
            "File: line 2 cannot be read as a PSS/E contingency command or CSV row. Correct it and upload the list again.",
        ),
        (
            {"data": GOOD.encode()},
            "file",
            "File: the list does not read to its end. Correct it and upload the list again.",
        ),
    ],
)
def test_a_list_that_does_not_read_is_a_422_that_names_the_field_and_stores_nothing(
    drafted, kw, field, start
):
    msg = _refused(drafted, 422, "campus_contingency_list_invalid", field, **kw)
    assert msg == start


def test_no_campus_yet_is_a_422(hub):  # noqa: F811
    msg = _refused(hub, 422, "campus_contingency_list_no_campus", "file")
    assert (
        msg
        == "Save the campus first: the list is matched against its buses and branches."
    )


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
    assert {
        p.name: p.read_bytes()
        for p in _store(drafted).iterdir()
        if not p.name.startswith(".")
    } == before


def test_delete_removes_the_list(drafted):
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    assert ce.delete_contingency_list(drafted) == {"has_list": False}
    assert ce.get_contingency_list(drafted) == {"has_list": False}
    assert list(_store(drafted).iterdir()) == []


# ── the run and the scorecard row ────────────────────────────────────────────


def test_without_a_list_the_run_screens_the_campus_n1(drafted):
    ce.run(drafted, SETTINGS)
    run = ce.campus_dir(drafted) / "run"
    assert json.loads((run / ce.CONTINGENCY_USED_FILE).read_text()) == {
        "status": "none",
        "fingerprint": "none",
    }
    assert json.loads((run / ce.PLANNING_META).read_text())["source"].startswith(
        "campus N-1"
    )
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
    assert (
        row["verdict"] == "fail"
    )  # tripping the one transformer fails; GHOST alone would read unknown
    assert row["note"] == (
        f"Contingencies from TSO list TSO 2026.con, uploaded {_today(drafted)}. 1 outage screened "
        "at every hour of the project (12). 1 fails. “GRID_MV” in 2030 fails at 12 of 12 hours. 1 contingency of the list was left out, so the screen "
        "cannot pass (GHOST). Not screened from the list: line 5 “OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 9”: "
        "no branch with that circuit between those buses."
    )


@pytest.mark.parametrize(
    "damage, reason",
    [
        (lambda d: (d / "tso.con").unlink(), ce.CONTINGENCY_UNREADABLE),
        (
            lambda d: (d / "tso.con").write_bytes(WITH_GHOST + b"\n"),
            ce.CONTINGENCY_UNREADABLE,
        ),
        (
            lambda d: (d / "meta.json").write_text("{not json"),
            ce.CONTINGENCY_UNREADABLE,
        ),
    ],
)
def test_a_stored_list_that_cannot_be_read_is_refused_never_replaced_by_the_n1(
    drafted, damage, reason
):
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    damage(_store(drafted))
    _refused_unreadable(drafted, reason)


def _refused_unreadable(project, reason):
    with pytest.raises(HTTPException) as e:
        ce.get_contingency_list(project)
    assert e.value.status_code == 409 and e.value.detail == {
        "error_kind": "campus_contingency_list_unreadable",
        "message": reason,
        "field": "file",
    }
    ce.run(project, SETTINGS)
    run = ce.campus_dir(project) / "run"
    assert (
        not (run / ce.PLANNING_META).exists()
        and not (run / ce.cs.PLANNING_CSV).exists()
    )
    assert json.loads((run / ce.PLANNING_ERROR).read_text()) == {
        "error": reason,
        "error_kind": "campus_contingency_list_unreadable",
    }
    row = _planning_row(project)
    assert row["verdict"] == "unknown"
    assert row["note"] == f"The planning screen could not run: {reason}"


def test_a_marked_con_whose_label_map_went_missing_is_refused_by_name(
    drafted, tmp_path
):
    data, conmap = _marked(drafted, tmp_path)
    ce.put_contingency_list(drafted, data, "x.con", conmap)
    (_store(drafted) / "tso.conmap.csv").unlink()
    _refused_unreadable(drafted, ce.CONTINGENCY_MAP_MISSING)


def test_a_new_or_removed_list_marks_the_run_stale(drafted):
    ce.run(drafted, SETTINGS)
    assert ce.get_state(drafted)["stale"] is False
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    assert ce.get_state(drafted)["stale"] is True
    ce.run(drafted, SETTINGS)
    assert ce.get_state(drafted)["stale"] is False
    ce.put_contingency_list(
        drafted, WITH_GHOST, "renamed.con"
    )  # the same bytes: not stale
    assert ce.get_state(drafted)["stale"] is False
    ce.delete_contingency_list(drafted)
    assert ce.get_state(drafted)["stale"] is True


def test_the_stored_record_carries_the_planning_rows_out_of_date_sentence(drafted):
    assert "out_of_date_note" not in ce.get_contingency_list(drafted)  # no run yet
    ce.run(drafted, SETTINGS)
    assert "out_of_date_note" not in ce.get_contingency_list(drafted)
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    assert (
        ce.get_contingency_list(drafted)["out_of_date_note"] == ce.CONTINGENCY_CHANGED
    )
    ce.run(drafted, SETTINGS)
    assert "out_of_date_note" not in ce.get_contingency_list(drafted)
    ce.delete_contingency_list(drafted)
    assert ce.get_contingency_list(drafted) == {
        "has_list": False,
        "out_of_date_note": ce.CONTINGENCY_CHANGED,
    }


@pytest.mark.parametrize(
    "damage",
    [
        lambda d: (d / "tso.con").unlink(),
        lambda d: (d / "tso.con").write_bytes(WITH_GHOST + b"\n"),
    ],
)
def test_the_same_bytes_uploaded_again_after_a_damaged_run_mark_it_stale(
    drafted, damage
):
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    damage(_store(drafted))
    ce.run(drafted, SETTINGS)
    assert ce.get_state(drafted)["stale"] is False  # nothing changed since the refusal
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")  # as the refusal asks
    assert ce.get_state(drafted)["stale"] is True
    assert _planning_row(drafted)["note"] == ce.CONTINGENCY_CHANGED


def test_the_same_bytes_again_change_nothing_on_disk_and_stale_nothing(drafted):
    first = ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    ce.run(drafted, SETTINGS)
    before = {
        p.name: (p.read_bytes(), p.stat().st_mtime_ns)
        for p in _store(drafted).iterdir()
    }
    again = ce.put_contingency_list(drafted, WITH_GHOST, "second name.con")
    assert {
        p.name: (p.read_bytes(), p.stat().st_mtime_ns)
        for p in _store(drafted).iterdir()
    } == before
    assert (
        again == first and ce.get_contingency_list(drafted)["filename"] == "first.con"
    )
    assert ce.get_state(drafted)["stale"] is False


def test_control_characters_are_stripped_from_the_shown_name(drafted):
    got = ce.put_contingency_list(drafted, WITH_GHOST, "tso\x1b[31m\nlist\x00.con")
    assert got["filename"] == "tso[31mlist.con"


def test_a_failed_label_map_write_leaves_the_earlier_unit(
    drafted, monkeypatch, tmp_path
):
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    before = {p.name: p.read_bytes() for p in _store(drafted).iterdir()}
    data, conmap = _marked(drafted, tmp_path)
    real = os.replace

    def failing(src, dst):
        if str(dst).endswith("tso.conmap.csv"):
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", failing)
    with pytest.raises(OSError):
        ce.put_contingency_list(drafted, data, "x.con", conmap)
    monkeypatch.setattr(os, "replace", real)
    assert {
        p.name: p.read_bytes()
        for p in _store(drafted).iterdir()
        if not p.name.startswith(".")
    } == before
    assert ce.get_contingency_list(drafted)["filename"] == "first.con"


def test_the_run_screens_its_own_copy_even_when_the_store_changes_mid_run(
    drafted, monkeypatch
):
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    real = ce.cs.planning_campus

    def replaced_mid_run(*a, **kw):
        ce.put_contingency_list(drafted, (GOOD + "END\n").encode(), "second.con")
        return real(*a, **kw)

    monkeypatch.setattr(ce.cs, "planning_campus", replaced_mid_run)
    ce.run(drafted, SETTINGS)
    meta = json.loads((ce.campus_dir(drafted) / "run" / ce.PLANNING_META).read_text())
    assert meta["excluded"] == ["GHOST"] and meta["source"].startswith(
        "TSO list first.con, uploaded "
    )
    assert (
        meta["list_sha256"] == hashlib.sha256(WITH_GHOST).hexdigest()
        and meta["list_conmap_sha256"] is None
    )
    # the list stored now is not the one screened: the row says the result is out of date
    assert _planning_row(drafted)["note"] == ce.CONTINGENCY_CHANGED
    assert ce.get_state(drafted)["stale"] is True


def test_a_list_uploaded_after_the_run_makes_the_row_out_of_date(drafted):
    ce.run(drafted, SETTINGS)
    assert _planning_row(drafted)["note"].startswith("Contingencies from campus N-1")
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    row = _planning_row(drafted)
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert (
        row["note"]
        == "Out of date: the TSO contingency list changed after the campus run. Run the campus study "
        "again to see the result."
    )
    ce.delete_contingency_list(drafted)
    assert _planning_row(drafted)["note"].startswith("Contingencies from campus N-1")


def _second_transformer(project):
    """The campus with a parallel grid transformer (RAW circuit 2 between buses 1 and 2)."""
    f = ce.campus_dir(project) / ce.CAMPUS_FILE
    spec = yaml.safe_load(f.read_text())
    spec["campus"]["transformers"]["GRID_IMP_2"] = {
        **spec["campus"]["transformers"]["GRID_IMPORT"],
        "pypsa_name": None,
    }
    f.write_text(yaml.safe_dump(spec, sort_keys=False))
    return spec


def test_matching_is_judged_again_at_run_time_after_a_campus_edit(drafted):
    f = ce.campus_dir(drafted) / ce.CAMPUS_FILE
    original = f.read_text()
    _second_transformer(drafted)
    second = "CONTINGENCY SECOND\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 2\nEND\n"
    got = ce.put_contingency_list(drafted, (second + "END\n").encode(), "tso.con")
    assert got["report"]["unmatched"] == [] and got["report"]["matched"] == 1
    f.write_text(original)  # the parallel transformer is gone again
    ce.run(drafted, SETTINGS)
    row = _planning_row(drafted)
    assert row["verdict"] == "unknown"
    assert row["note"] == (
        f"Contingencies from TSO list tso.con, uploaded {_today(drafted)}. No contingency was screened, so the "
        "screen cannot pass. No contingency to screen (period 2030 hours 0-11). 1 contingency of the list was left out, so "
        "the screen cannot pass (SECOND). Not screened from the list: line 2 “OPEN BRANCH FROM BUS 1 TO BUS 2 "
        "CKT 2”: no branch with that circuit between those buses."
    )


def test_a_list_that_matches_nothing_is_never_a_pass(drafted):
    ce.put_contingency_list(drafted, (GHOST + "END\n").encode(), "ghost.con")
    ce.run(drafted, SETTINGS)
    row = _planning_row(drafted)
    assert row["verdict"] == "unknown"
    assert row["note"] == (
        f"Contingencies from TSO list ghost.con, uploaded {_today(drafted)}. No contingency was screened, so the "
        "screen cannot pass. No contingency to screen (period 2030 hours 0-11). 1 contingency of the list was left out, so the screen cannot pass (GHOST). "
        "Not screened from the list: line 2 “OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 9”: "
        "no branch with that circuit between those buses."
    )


def test_more_than_three_left_out_are_counted(drafted):
    ghosts = "".join(
        f"CONTINGENCY G{i}\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT {i}\nEND\n"
        for i in range(5, 10)
    )
    ce.put_contingency_list(drafted, (GOOD + ghosts + "END\n").encode(), "many.con")
    ce.run(drafted, SETTINGS)
    note = _planning_row(drafted)["note"]
    assert (
        "5 contingencies of the list were left out, so the screen cannot pass (G5, G6, G7, …)."
        in note
    )
    assert note.endswith(
        " Not screened from the list: line 5 “OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 5”: no branch with that circuit between those buses · "
        "line 8 “OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 6”: no branch with that circuit between those buses · "
        "line 11 “OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 7”: no branch with that circuit between those buses, and 2 more."
    )


@pytest.mark.parametrize(
    "refusal, sentence",
    [
        (
            "line 3: not a contingency command: 'TRIP BUS SECRET-7'",
            "The stored TSO list: line 3 cannot be read as a PSS/E contingency command or CSV row. "
            "Correct it, upload the list again, then run the campus study again.",
        ),
        (
            "label map entry 'SECRET-7' has no block in the .con",
            "The label map of the stored TSO list does not match its .con. Upload the .con with the "
            ".conmap.csv written with it, then run the campus study again.",
        ),
        (
            "the list ends inside contingency 'SECRET-7'",
            "The stored TSO list does not read to its end. Correct it, upload the list again, then "
            "run the campus study again.",
        ),
    ],
)
def test_a_contract_refusal_at_run_reads_unknown_with_a_fixed_sentence(
    drafted, monkeypatch, refusal, sentence
):
    """GC-36: the importer's text quotes the list; the row gets the line number and the next step only."""
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")

    def refuse(*a, **kw):
        raise ce.ContractError(refusal)

    monkeypatch.setattr(ce, "read_contingency_list", refuse)
    ce.run(drafted, SETTINGS)
    run = ce.campus_dir(drafted) / "run"
    assert json.loads((run / ce.PLANNING_ERROR).read_text()) == {"error": sentence}
    row = _planning_row(drafted)
    assert row["verdict"] == "unknown"
    assert row["note"] == f"The planning screen could not run: {sentence}"
    assert "SECRET" not in row["note"] and "'" not in row["note"]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="the kill needs os.fork")
def test_a_write_killed_between_the_list_and_the_record_never_reads_the_earlier_result_as_current(
    drafted,
):
    """GC-36: the process dies after the new list's rename and before the record's (same format). The
    row reads out of date, then the run refuses the store, and an upload makes it whole again."""
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    ce.run(drafted, SETTINGS)
    assert _planning_row(drafted)["note"].startswith(
        "Contingencies from TSO list first.con"
    )
    second = (GOOD + "END\n").encode()
    pid = os.fork()
    if pid == 0:  # the child: dies at the record's rename, with no clean-up of any kind
        try:
            real = os.replace

            def killed(src, dst):
                if str(dst).endswith(ce.CONTINGENCY_META):
                    os._exit(7)
                return real(src, dst)

            os.replace = killed
            ce.put_contingency_list(drafted, second, "second.con")
        finally:
            os._exit(1)
    import signal
    import time

    deadline = (
        time.monotonic() + 120
    )  # a child stuck on a lock taken across the fork fails, never hangs
    while (done := os.waitpid(pid, os.WNOHANG))[0] == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    if done[0] == 0:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        pytest.fail("the forked upload did not finish within 120 s")
    assert os.waitstatus_to_exitcode(done[1]) == 7, (
        "the write was not killed at the record rename"
    )
    store = _store(drafted)
    assert (
        store / "tso.con"
    ).read_bytes() == second  # the new list beside the earlier record
    assert (
        json.loads((store / ce.CONTINGENCY_META).read_text())["filename"] == "first.con"
    )

    row = _planning_row(drafted)
    assert row["verdict"] == "unknown" and row["note"] == ce.CONTINGENCY_CHANGED
    assert ce.get_state(drafted)["stale"] is True
    with pytest.raises(HTTPException) as e:
        ce.get_contingency_list(drafted)
    assert e.value.status_code == 409
    assert e.value.detail["error_kind"] == "campus_contingency_list_unreadable"

    ce.run(
        drafted, SETTINGS
    )  # the run refuses the store, never screens the N-1 in its place
    row = _planning_row(drafted)
    assert row["verdict"] == "unknown" and ce.CONTINGENCY_UNREADABLE in row["note"]

    ce.put_contingency_list(
        drafted, second, "second.con"
    )  # the same bytes again: a whole unit
    assert not (store / ce.CONTINGENCY_WRITING).exists()
    assert ce.get_contingency_list(drafted)["filename"] == "second.con"
    ce.run(drafted, SETTINGS)
    assert _planning_row(drafted)["note"].startswith(
        "Contingencies from TSO list second.con"
    )


def test_a_failed_write_that_put_the_earlier_files_back_leaves_no_marker(
    drafted, monkeypatch
):
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    ce.run(drafted, SETTINGS)
    real = os.replace

    def failing(src, dst):
        if str(dst).endswith(ce.CONTINGENCY_META):
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", failing)
    with pytest.raises(OSError):
        ce.put_contingency_list(drafted, (GOOD + "END\n").encode(), "second.con")
    monkeypatch.setattr(os, "replace", real)
    assert not (_store(drafted) / ce.CONTINGENCY_WRITING).exists()
    assert ce.get_state(drafted)["stale"] is False
    assert _planning_row(drafted)["note"].startswith(
        "Contingencies from TSO list first.con"
    )


def test_a_failed_upload_over_a_killed_write_keeps_the_store_unreadable(
    drafted, monkeypatch
):
    """A failed retry puts the crashed files back: the marker stays, so they never read as whole."""
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    store = _store(drafted)
    (store / "tso.con").write_bytes(
        (GOOD + "END\n").encode()
    )  # what a killed write leaves
    (store / ce.CONTINGENCY_WRITING).touch()
    real = os.replace

    def failing(src, dst):
        if str(dst).endswith(ce.CONTINGENCY_META):
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", failing)
    with pytest.raises(OSError):
        ce.put_contingency_list(drafted, WITH_GHOST + b"\n", "third.con")
    monkeypatch.setattr(os, "replace", real)
    assert (store / ce.CONTINGENCY_WRITING).exists()
    assert ce._contingency_now(ce.campus_dir(drafted)) == "unreadable"
    with pytest.raises(HTTPException) as e:
        ce.get_contingency_list(drafted)
    assert e.value.status_code == 409


def test_an_intact_list_with_a_marker_is_refused_by_the_run_and_the_get(drafted):
    """A write killed before its first rename (or after the record's) leaves whole files and the marker.
    The run and the GET refuse it like the polled read, so the row shows the refusal, never a result that
    reads out of date after every run."""
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    (_store(drafted) / ce.CONTINGENCY_WRITING).touch()
    with pytest.raises(HTTPException) as e:
        ce.get_contingency_list(drafted)
    assert e.value.status_code == 409
    ce.run(drafted, SETTINGS)
    row = _planning_row(drafted)
    assert row["verdict"] == "unknown" and ce.CONTINGENCY_UNREADABLE in row["note"]
    assert ce.get_state(drafted)["stale"] is False


def test_remove_clears_a_marker_left_by_a_killed_write(drafted):
    ce.put_contingency_list(drafted, WITH_GHOST, "first.con")
    (_store(drafted) / ce.CONTINGENCY_WRITING).touch()
    assert ce._contingency_now(ce.campus_dir(drafted)) == "unreadable"
    ce.delete_contingency_list(drafted)
    assert not (_store(drafted) / ce.CONTINGENCY_WRITING).exists()
    assert ce.get_contingency_list(drafted) == {"has_list": False}


def _today(project):
    return ce.get_contingency_list(project)["uploaded_at"][:10]


def test_the_polled_reads_never_wait_on_the_store_lock(drafted):
    import threading

    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    ce.run(drafted, SETTINGS)
    got = {}
    with ce._lock(_store(drafted)):  # a PUT or a run copy in progress
        t = threading.Thread(
            target=lambda: got.update(
                stale=ce.get_state(drafted)["stale"],
                note=_planning_row(drafted)["note"],
            )
        )
        t.start()
        t.join(timeout=60)
        assert not t.is_alive(), "a polled read waited on the store lock"
    assert got["stale"] is False and got["note"].startswith(
        "Contingencies from TSO list tso.con"
    )


def _unmatched(n, element="OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 9"):
    return {
        "unmatched": [
            {"line": i + 2, "element": element, "reason": "unknown_circuit"}
            for i in range(n)
        ]
    }


def test_exactly_three_left_out_are_all_named_with_no_count():
    words = G._planning_unmatched(ce, _unmatched(3))
    assert words.count("line ") == 3 and "more" not in words


def test_an_element_is_cut_after_60_characters_and_a_missing_one_reads_empty():
    sixty, longer = "X" * 60, "Y" * 61
    assert f"line 2 “{sixty}”: " in G._planning_unmatched(ce, _unmatched(1, sixty))
    assert f"line 2 “{'Y' * 59}…”: " in G._planning_unmatched(ce, _unmatched(1, longer))
    assert G._planning_unmatched(ce, _unmatched(1, None)) == (
        " Not screened from the list: line 2: no branch with that circuit between those buses."
    )
    assert (
        G._planning_unmatched(ce, {}) == ""
        and G._planning_unmatched(ce, {"unmatched": None}) == ""
    )


def test_with_no_run_yet_a_stored_list_does_not_read_out_of_date(drafted):
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    assert _planning_row(drafted)["note"] != ce.CONTINGENCY_CHANGED


def test_a_refused_run_reads_out_of_date_once_the_list_is_replaced(drafted):
    ce.put_contingency_list(drafted, WITH_GHOST, "tso.con")
    (_store(drafted) / "meta.json").write_text("{not json")
    ce.run(drafted, SETTINGS)
    assert (ce.campus_dir(drafted) / "run" / ce.PLANNING_ERROR).is_file()
    ce.put_contingency_list(drafted, (GOOD + "END\n").encode(), "good.con")
    assert _planning_row(drafted)["note"] == ce.CONTINGENCY_CHANGED


def test_the_row_cuts_a_long_file_name_after_60_characters(drafted):
    name = "n" * 70 + ".con"
    ce.put_contingency_list(drafted, WITH_GHOST, name)
    ce.run(drafted, SETTINGS)
    assert _planning_row(drafted)["note"].startswith(
        f"Contingencies from TSO list {'n' * 59}…, uploaded "
    )
    assert ce._shown("x" * 60) == "x" * 60
