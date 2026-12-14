# ruff: noqa: F811
"""A3.6 (AA 43e): delete_upload and clear_uploads are read back from the
project's uploads/ folder. A successful return whose folder still holds what
the request named is not completed; the request is bound to its own project's
folder, so the same id elsewhere never stands in for it."""

import logging
import os
import pathlib
import shutil

import pytest

from harness import effect_map, outcomes, upload_store_readback as us
from services import chat_tools, upload_service
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TOOLS = {"delete_upload", "clear_uploads"}


def _got(v):
    return (v["outcome"], v["reason"])


def _add(data=b"a,b\n1,2\n", name="a.csv"):
    from harness import upload_export_readback

    project, root = upload_export_readback._where()
    meta = upload_service.add_upload(
        project.name, data, name, "text/csv", project_dir=root
    )
    return meta.file_id


def _uploads() -> pathlib.Path:
    from harness import upload_export_readback

    return pathlib.Path(upload_export_readback._where()[1]) / "uploads"


def _go(tool, args=None, mutate=None):
    note = outcomes.note_write(tool, args or {})
    if mutate:
        mutate()
    else:
        getattr(chat_tools, tool)(**(args or {}))
    return outcomes.project_write(note)


def _boom(*a, **k):
    raise RuntimeError("boom")


def _one_warning(caplog, text):
    recs = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(recs) == 1, [r.getMessage() for r in recs]
    assert text in recs[0].getMessage()
    assert recs[0].exc_info is not None


def test_the_upload_store_tools_are_exactly_these_and_verified():
    assert outcomes.UPLOAD_STORE_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS


# ── delete_upload ───────────────────────────────────────────────────────────


def test_a_deleted_upload_is_completed(baseline):
    fid = _add()
    assert _got(_go("delete_upload", {"file_id": fid})) == ("completed", None)


def test_a_delete_that_removed_nothing_is_failed(baseline):
    fid = _add()
    out = _go("delete_upload", {"file_id": fid}, mutate=lambda: None)
    assert _got(out) == ("failed", "not_deleted"), out


def test_a_delete_of_an_upload_that_was_not_there_is_failed(baseline):
    _add()
    out = _go("delete_upload", {"file_id": "0" * 16})
    assert _got(out) == ("failed", "nothing_to_delete"), out


@pytest.mark.parametrize("bad", ["..", "../x", "ABCDEF0123456789", "short", 5, None])
def test_a_malformed_id_is_nothing_to_delete(baseline, bad):
    _add()
    note = outcomes.note_write("delete_upload", {"file_id": bad})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_delete")


def test_deleting_another_upload_leaves_the_request_present(baseline):
    a, b = _add(b"1,1\n", "a.csv"), _add(b"2,2\n", "b.csv")

    out = _go(
        "delete_upload",
        {"file_id": a},
        mutate=lambda: chat_tools.delete_upload(file_id=b),
    )
    assert _got(out) == ("uncertain", "not_deleted"), out


def test_a_delete_that_also_removed_another_upload_is_partial(baseline):
    a, b = _add(b"1,1\n", "a.csv"), _add(b"2,2\n", "b.csv")

    def both():
        chat_tools.delete_upload(file_id=a)
        chat_tools.delete_upload(file_id=b)

    out = _go("delete_upload", {"file_id": a}, mutate=both)
    assert _got(out) == ("partial", "extra_edits")
    assert out["paths_extra"] == [f"/uploads/{b}"]


def test_at_most_five_extra_paths_are_named(baseline):
    ids = [_add(bytes([65 + i]) * 4, f"{i}.csv") for i in range(8)]

    def all_():
        for i in ids:
            chat_tools.delete_upload(file_id=i)

    out = _go("delete_upload", {"file_id": ids[0]}, mutate=all_)
    assert len(out["paths_extra"]) == 5


def test_a_new_upload_beside_the_delete_changes_no_verdict(baseline):
    fid = _add()

    def both():
        chat_tools.delete_upload(file_id=fid)
        _add(b"new\n", "n.csv")

    assert _got(_go("delete_upload", {"file_id": fid}, mutate=both)) == (
        "completed",
        None,
    )


def test_the_same_id_in_another_project_is_not_the_request(baseline):
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    # the upload is gone from the bound folder; another folder keeps the id
    shutil.rmtree(_uploads() / fid)
    other = _uploads().parent.parent / "Other" / "uploads" / fid
    other.mkdir(parents=True)
    assert _got(outcomes.project_write(note)) == ("completed", None)
    # and a bound folder that still holds it is not completed by an empty twin
    fid2 = _add(b"z\n", "z.csv")
    note = outcomes.note_write("delete_upload", {"file_id": fid2})
    (_uploads().parent.parent / "Other" / "uploads" / fid2).mkdir(parents=True)
    assert _got(outcomes.project_write(note))[0] == "failed"


def test_the_read_goes_to_the_noted_folder_not_the_active_one(baseline, monkeypatch):
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    chat_tools.delete_upload(file_id=fid)
    from harness import upload_export_readback

    monkeypatch.setattr(upload_export_readback, "_where", _boom)
    assert _got(outcomes.project_write(note)) == ("completed", None)


def test_an_entry_that_is_a_file_and_stays_is_not_deleted(baseline):
    fid = _add()
    shutil.rmtree(_uploads() / fid)
    (_uploads() / fid).write_text("x")  # a file where the folder is expected
    out = _go("delete_upload", {"file_id": fid})
    assert _got(out) == ("failed", "not_deleted"), out


# ── clear_uploads ───────────────────────────────────────────────────────────


def test_a_cleared_store_is_completed(baseline):
    _add(b"1\n", "a.csv")
    _add(b"2\n", "b.csv")
    assert _got(_go("clear_uploads")) == ("completed", None)


def test_a_clear_of_an_empty_store_is_failed(baseline):
    out = _go("clear_uploads")
    assert _got(out) == ("failed", "nothing_to_clear"), out


def test_a_clear_that_removed_nothing_is_failed(baseline):
    _add()
    out = _go("clear_uploads", mutate=lambda: None)
    assert _got(out) == ("failed", "not_cleared"), out


def test_a_clear_that_left_one_upload_is_partial(baseline):
    a, b = _add(b"1\n", "a.csv"), _add(b"2\n", "b.csv")
    out = _go("clear_uploads", mutate=lambda: chat_tools.delete_upload(file_id=a))
    assert _got(out) == ("partial", "not_all_removed")
    assert out["paths_not_done"] == [f"/uploads/{b}"]


def test_at_most_five_left_paths_are_named(baseline):
    for i in range(8):
        _add(bytes([65 + i]) * 4, f"{i}.csv")
    out = _go("clear_uploads", mutate=lambda: None)
    assert _got(out) == ("failed", "not_cleared")
    ids = [p.name for p in _uploads().iterdir()]
    chat_tools.delete_upload(file_id=ids[0])
    note = outcomes.note_write("clear_uploads", {})
    chat_tools.delete_upload(file_id=sorted(p.name for p in _uploads().iterdir())[0])
    out = outcomes.project_write(note)
    assert (
        _got(out) == ("partial", "not_all_removed") and len(out["paths_not_done"]) == 5
    )


def test_a_clear_that_also_removed_an_unlisted_entry_is_partial(baseline):
    _add()
    stray = _uploads() / "stray"  # an orphan with no meta: not listed, not cleared
    stray.mkdir()
    note = outcomes.note_write("clear_uploads", {})
    chat_tools.clear_uploads()
    stray.rmdir()
    out = outcomes.project_write(note)
    assert _got(out) == ("partial", "extra_edits")
    assert out["paths_extra"] == ["/uploads/stray"]


def test_poisoned_unrelated_entries_change_no_verdict(baseline):
    import json

    _add()
    up = _uploads()
    (up / "a_file").write_text("x")  # a file in the folder of folders
    broken = up / "broken"
    broken.mkdir()
    (broken / "meta.json").mkdir()  # a directory where its file is expected
    deep = up / "deep"
    deep.mkdir()
    (deep / "meta.json").write_text("[" * 100000 + "]" * 100000)  # RecursionError
    (up / "bad").mkdir()
    (up / "bad" / "meta.json").write_text("{")
    assert _got(_go("clear_uploads")) == ("completed", None)
    assert json  # the poison is never parsed by the read-back itself


def test_an_orphan_only_store_is_nothing_to_clear(baseline):
    (_uploads()).mkdir(exist_ok=True)
    (_uploads() / "stray").mkdir()
    out = _go("clear_uploads")
    assert _got(out) == ("failed", "nothing_to_clear"), out


def test_nothing_to_clear_beside_a_vanished_entry_is_not_hidden(baseline):
    (_uploads()).mkdir(exist_ok=True)
    stray = _uploads() / "stray"
    stray.mkdir()
    note = outcomes.note_write("clear_uploads", {})
    stray.rmdir()
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_clear")


# ── the store itself ────────────────────────────────────────────────────────


def test_an_uploads_folder_that_is_a_file_reads_uncertain_not_empty(baseline):
    up = _uploads()
    if up.exists():
        shutil.rmtree(up)
    up.write_text("x")
    note = outcomes.note_write("clear_uploads", {})
    assert _got(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_folder_that_cannot_be_listed_after_the_call_reads_uncertain(
    baseline, monkeypatch
):
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    chat_tools.delete_upload(file_id=fid)

    def denied(path):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(os, "scandir", denied)
    assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")


def test_a_missing_uploads_folder_after_the_call_is_an_empty_store(baseline):
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    shutil.rmtree(_uploads())
    assert _got(outcomes.project_write(note)) == ("completed", None)


def test_a_busy_upload_lock_reads_uncertain(baseline, monkeypatch):
    from harness import campus_file_readback

    _add()
    monkeypatch.setattr(campus_file_readback, "_LOCK_WAIT_S", 0.05)
    lock = upload_service._project_upload_lock(
        __import__("harness.upload_export_readback", fromlist=["x"])._where()[0].name
    )
    import threading

    done = threading.Event()
    go = threading.Event()

    def hold():
        with lock:
            go.set()
            done.wait(5)

    t = threading.Thread(target=hold)
    t.start()
    go.wait(5)
    try:
        note = outcomes.note_write("clear_uploads", {})
    finally:
        done.set()
        t.join()
    assert note == {"tool": "clear_uploads", "error": True}


def test_no_active_project_is_refused(client):
    note = outcomes.note_write("delete_upload", {"file_id": "0" * 16})
    assert note == {"tool": "delete_upload", "refused": True}
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert outcomes.project_raised(note)["outcome"] == "failed"


# ── raised calls and the catch-alls ─────────────────────────────────────────


def test_a_delete_that_raised_reads_failed_or_uncertain(baseline):
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    assert outcomes.project_raised(note)["outcome"] == "failed"
    chat_tools.delete_upload(file_id=fid)
    assert _got(outcomes.project_raised(note)) == ("uncertain", "changed_before_error")


def test_a_clear_that_raised_after_deleting_one_of_two_uploads_is_uncertain(baseline):
    first = _add(b"a,b\n1,2\n", "a.csv")
    _add(b"c,d\n3,4\n", "b.csv")
    note = outcomes.note_write("clear_uploads", {})
    chat_tools.delete_upload(file_id=first)  # the clear got this far, then raised
    assert _got(outcomes.project_raised(note)) == ("uncertain", "changed_before_error")


def test_a_raised_call_with_no_note_or_no_read_is_uncertain(baseline, monkeypatch):
    assert _got(us.project_raised({"tool": "clear_uploads", "error": True})) == (
        "uncertain",
        "no_submission",
    )
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    monkeypatch.setattr(us, "_entries", _boom)
    assert _got(us.project_raised(note)) == ("uncertain", "readback_failed")


def test_a_note_that_cannot_be_taken_logs_once(baseline, monkeypatch, caplog):
    monkeypatch.setattr(us, "_entries", _boom)
    with caplog.at_level(logging.WARNING):
        note = outcomes.note_write("clear_uploads", {})
    assert note == {"tool": "clear_uploads", "error": True}
    _one_warning(caplog, "no note for clear_uploads")
    assert _got(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_read_that_fails_logs_once(baseline, monkeypatch, caplog):
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    monkeypatch.setattr(us, "_entries", _boom)
    with caplog.at_level(logging.WARNING):
        out = us.project(note)
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "upload store read-back failed")


def test_a_classify_that_fails_logs_once(baseline, caplog):
    fid = _add()
    note = outcomes.note_write("delete_upload", {"file_id": fid})
    with caplog.at_level(logging.WARNING):
        out = us.classify(note, {"after": 5})
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "classify failed")


def test_no_note_and_no_dict_read_are_uncertain():
    assert _got(us.classify(None, {"after": []})) == ("uncertain", "no_submission")
    note = {"tool": "clear_uploads", "ids": [], "before": [], "uploads": "x"}
    assert _got(us.classify(note, None)) == ("uncertain", "readback_failed")
    assert us.read(None) == {"error": "no_note"}
