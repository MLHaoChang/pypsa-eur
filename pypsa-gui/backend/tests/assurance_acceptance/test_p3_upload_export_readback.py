# ruff: noqa: F811
"""A3.6 (AA 41a): the exports that store a file in the project's uploads are
read back from the uploads store. A successful return whose stored file is not
the one the request asks for is not completed; an unreadable store never reads
verified."""

import base64
import io
import json
import zipfile

import pytest
from fastapi import HTTPException

from harness import effect_map, outcomes, upload_export_readback as ur
from services import assistant_tools, chat_tools, upload_service
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TOOLS = {"export_to_csv", "export_to_excel", "export_preview_png", "build_delivery"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
CSV = {"rows": [[1, 2], ["=x", 4]], "columns": ["a", "b"], "filename": "t.csv"}
XLSX = {"sheets": {"S": [["h1", "h2"], [1, "=y"]]}, "filename": "t.xlsx"}
PNG_ARGS = {"filename": "p.png", "png_bytes_b64": base64.b64encode(PNG).decode()}


def test_the_upload_export_tools_are_exactly_these_and_verified():
    assert outcomes.UPLOAD_EXPORT_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
    assert effect_map.EFFECTS["export_chat_summary"] == "unverified"


def _go(tool, noted, called=None):
    fn = getattr(chat_tools, tool, None) or getattr(assistant_tools, tool)
    note = outcomes.note_write(tool, noted)
    fn(**(called or noted))
    return outcomes.project_write(note)


@pytest.mark.parametrize(
    "tool,args",
    [
        ("export_to_csv", CSV),
        ("export_to_excel", XLSX),
        ("export_preview_png", PNG_ARGS),
    ],
)
def test_a_stored_file_that_is_the_requested_one_is_completed(baseline, tool, args):
    assert _go(tool, args)["outcome"] == "completed"


@pytest.mark.parametrize(
    "tool,args,other",
    [
        ("export_to_csv", CSV, {**CSV, "rows": [[9, 9]]}),
        ("export_to_excel", XLSX, {"sheets": {"S": [["z"]]}, "filename": "t.xlsx"}),
        (
            "export_preview_png",
            PNG_ARGS,
            {**PNG_ARGS, "png_bytes_b64": base64.b64encode(PNG + b"1").decode()},
        ),
    ],
)
def test_a_stored_file_with_other_content_is_not_completed(baseline, tool, args, other):
    got = _go(tool, args, other)
    assert got["outcome"] == "uncertain"
    assert got["reason"] == "not_as_requested"


def test_a_stored_file_under_another_name_is_not_completed(baseline):
    got = _go("export_to_csv", CSV, {**CSV, "filename": "other.csv"})
    assert got["outcome"] != "completed"


def test_a_call_that_stored_nothing_is_failed(baseline):
    note = outcomes.note_write("export_to_csv", CSV)
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_a_refused_call_stores_nothing_and_reads_failed(baseline):
    bad = {"filename": "p.png", "png_bytes_b64": "!!"}
    note = outcomes.note_write("export_preview_png", bad)
    assert note["refused"]
    with pytest.raises(HTTPException):
        chat_tools.export_preview_png(**bad)
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_a_handler_that_raised_with_nothing_stored_is_failed(baseline):
    note = outcomes.note_write("export_to_csv", CSV)
    assert ur.project_raised(note)["outcome"] == "failed"


def test_a_handler_that_raised_after_storing_is_uncertain(baseline):
    note = outcomes.note_write("export_to_csv", CSV)
    chat_tools.export_to_csv(**CSV)
    assert ur.project_raised(note)["outcome"] == "uncertain"


def test_an_unreadable_store_is_uncertain_never_verified(baseline, monkeypatch):
    note = outcomes.note_write("export_to_csv", CSV)
    chat_tools.export_to_csv(**CSV)

    def denied(*_a, **_k):
        raise PermissionError("denied")

    monkeypatch.setattr(upload_service, "list_uploads", denied)
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")


def test_an_unreadable_blob_is_uncertain(baseline, monkeypatch):
    note = outcomes.note_write("export_to_csv", CSV)
    chat_tools.export_to_csv(**CSV)
    monkeypatch.setattr(
        upload_service,
        "get_upload_bytes",
        lambda *a, **k: (_ for _ in ()).throw(OSError("io")),
    )
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_a_second_new_file_is_extra(baseline):
    note = outcomes.note_write("export_to_csv", CSV)
    chat_tools.export_to_csv(**CSV)
    chat_tools.export_to_csv(rows=[[5]], columns=["q"], filename="z.csv")
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("partial", "extra_edits")


@pytest.mark.parametrize("tool", sorted(TOOLS))
@pytest.mark.parametrize("read_", [None, {}, {"error": "x"}, {"after": 1}])
def test_classify_never_raises(tool, read_):
    for note_ in (None, {"tool": tool}, {"tool": tool, "error": True}):
        ur.classify(note_, read_)


# ── build_delivery ──────────────────────────────────────────────────────────


def _two_sources():
    a = chat_tools.export_to_csv(**CSV)
    b = chat_tools.export_to_csv(rows=[[7]], columns=["c"], filename="u.csv")
    return [a["file_id"], b["file_id"]]


def test_a_delivery_with_every_requested_file_is_completed(baseline):
    ids = _two_sources()
    args = {"file_ids": ids, "filename": "d.zip"}
    assert _go("build_delivery", args)["outcome"] == "completed"


def test_a_delivery_of_other_files_is_not_completed(baseline):
    ids = _two_sources()
    got = _go(
        "build_delivery",
        {"file_ids": ids, "filename": "d.zip"},
        {"file_ids": ids[:1], "filename": "d.zip"},
    )
    assert got["outcome"] == "uncertain"


def test_a_delivery_whose_entry_bytes_differ_is_not_matched(baseline):
    ids = _two_sources()
    want = ur._want(
        "build_delivery", {"file_ids": ids, "filename": "d.zip"}, *ur._where()
    )
    first = next(iter(want["entries"]))
    want["entries"][first] = "0" * 64
    chat_tools_result = assistant_tools.build_delivery(ids, "d.zip")
    project, root = ur._where()
    meta = upload_service.get_upload_meta(
        project.name, chat_tools_result["file_id"], project_dir=root
    )
    assert ur._matches(want, project, root, meta) is False


def test_a_delivery_of_a_missing_source_is_refused_before(baseline):
    note = outcomes.note_write(
        "build_delivery", {"file_ids": ["nope"], "filename": "d.zip"}
    )
    assert note["refused"]


def test_a_delivery_zip_has_the_manifest(baseline):
    ids = _two_sources()
    got = assistant_tools.build_delivery(ids, "d.zip")
    project, root = ur._where()
    data = upload_service.get_upload_bytes(
        project.name, got["file_id"], project_dir=root
    )
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert json.loads(z.read("manifest.json"))["files"][0]["file_id"] == ids[0]


# ── branches the flows above do not reach (mutants) ─────────────────────────


def _stored(name):
    project, root = ur._where()
    return {
        m.filename: upload_service.get_upload_bytes(
            project.name, m.file_id, project_dir=root
        )
        for m in upload_service.list_uploads(
            project.name, project_dir=root, kind="agent_export"
        )
    }[name]


def test_csv_header_cells_are_escaped_in_the_expected_file(baseline):
    args = {"rows": [], "columns": ["=1+1"], "filename": "h.csv"}
    assert _go("export_to_csv", args)["outcome"] == "completed"
    assert _stored("h.csv").startswith(b"'=1+1")


def test_a_long_or_empty_sheet_name_is_the_name_the_writer_makes(baseline):
    for name in ("s" * 40, ""):
        args = {"sheets": {name: [["a"]]}, "filename": "n.xlsx"}
        assert _go("export_to_excel", args)["outcome"] == "completed"


def test_an_unsafe_filename_is_compared_as_the_store_names_it(baseline):
    for tool, args in (
        ("export_to_csv", {**CSV, "filename": "a b/../x.csv"}),
        ("export_preview_png", {**PNG_ARGS, "filename": "a b/../x.png"}),
    ):
        assert _go(tool, args)["outcome"] == "completed", tool


def test_base64_with_junk_and_a_short_magic_are_refused_before():
    bad = base64.b64encode(PNG).decode() + "!!"
    assert (
        outcomes.note_write(
            "export_preview_png", {"filename": "p.png", "png_bytes_b64": bad}
        )
        is not None
    )
    short = base64.b64encode(b"\x89PNGxxxx").decode()
    for b64 in (bad, short):
        note = ur.note(
            "export_preview_png", {"filename": "p.png", "png_bytes_b64": b64}
        )
        assert note.get("refused") or note.get("error"), b64


@pytest.mark.parametrize("n", [0, 21])
def test_a_delivery_of_too_few_or_too_many_files_is_refused_before(baseline, n):
    note = ur.note(
        "build_delivery", {"file_ids": [str(i) for i in range(n)], "filename": "d.zip"}
    )
    assert note["refused"]


def test_a_delivery_of_one_duplicate_id_is_refused_before(baseline):
    ids = _two_sources()
    assert ur.note(
        "build_delivery", {"file_ids": [ids[0], ids[0]], "filename": "d.zip"}
    )["refused"]


def test_a_delivery_of_twenty_files_is_not_refused_before(baseline):
    ids = [
        chat_tools.export_to_csv(rows=[[i]], columns=["c"], filename=f"f{i}.csv")[
            "file_id"
        ]
        for i in range(20)
    ]
    note = ur.note("build_delivery", {"file_ids": ids, "filename": "d.zip"})
    assert not note.get("refused") and not note.get("error")


def test_a_delivery_entry_names_use_a_100_char_safe_name_and_file_for_empty(baseline):
    long_name = chat_tools.export_to_csv(
        rows=[[1]], columns=["c"], filename=("l" * 120) + ".csv"
    )
    ids = [long_name["file_id"]]
    project, root = ur._where()
    want = ur._want(
        "build_delivery", {"file_ids": ids, "filename": "d.zip"}, project, root
    )
    (entry,) = want["entries"]
    assert (
        entry
        == f"{ids[0]}_"
        + upload_service.get_upload_meta(
            project.name, ids[0], project_dir=root
        ).filename[:100]
    )
    assert (
        ur._want("build_delivery", {"file_ids": ids}, project, root)["filename"]
        == "delivery.zip"
    )


def test_garbage_under_the_wanted_name_is_not_the_file(baseline):
    note = outcomes.note_write("export_to_csv", CSV)
    chat_tools.export_to_csv(rows=[[0]], columns=["z"], filename="t.csv")
    got = outcomes.project_write(note)
    assert got["outcome"] == "uncertain"


def _zip(entries, manifest=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
        if manifest is not None:
            z.writestr("manifest.json", manifest)
    return buf.getvalue()


def _matches_zip(baseline_ids, data, monkeypatch, *, tamper=None):
    project, root = ur._where()
    want = ur._want(
        "build_delivery", {"file_ids": baseline_ids, "filename": "d.zip"}, project, root
    )
    monkeypatch.setattr(ur, "_blob", lambda *_a: data)
    return want, ur._matches(want, project, root, type("M", (), {"file_id": "x"}))


def test_a_stored_zip_is_matched_only_when_every_part_is_right(baseline, monkeypatch):
    ids = _two_sources()
    project, root = ur._where()
    want = ur._want(
        "build_delivery", {"file_ids": ids, "filename": "d.zip"}, project, root
    )
    good_files = [
        {"file_id": i, "archive_path": e, "sha256": h}
        for i, (e, h) in zip(ids, want["entries"].items())
    ]
    entries = {
        e: _stored_by_entry(project, root, i) for i, e in zip(ids, want["entries"])
    }
    manifest = json.dumps({"files": good_files})
    meta = type("M", (), {"file_id": "x"})

    def check(data):
        monkeypatch.setattr(ur, "_blob", lambda *_a: data)
        return ur._matches(want, project, root, meta)

    assert check(_zip(entries, manifest)) is True
    assert check(b"not a zip") is False
    assert (
        check(_zip(dict(list(entries.items())[:1]), manifest)) is False
    )  # missing entry
    assert check(_zip({**entries, "extra": b"x"}, manifest)) is False  # extra entry
    tampered = {**entries, next(iter(entries)): b"changed"}
    assert check(_zip(tampered, manifest)) is False
    assert check(_zip(entries, json.dumps([1]))) is False
    assert check(_zip(entries, json.dumps({"files": {}}))) is False
    assert check(_zip(entries, json.dumps({"files": [1, *good_files]}))) is False
    assert check(_zip(entries, "not json")) is False


def _stored_by_entry(project, root, file_id):
    return upload_service.get_upload_bytes(project.name, file_id, project_dir=root)


def test_six_extra_exports_report_five_paths(baseline):
    note = outcomes.note_write("export_to_csv", CSV)
    chat_tools.export_to_csv(**CSV)
    for i in range(6):
        chat_tools.export_to_csv(rows=[[i]], columns=["q"], filename=f"x{i}.csv")
    got = outcomes.project_write(note)
    assert got["reason"] == "extra_edits" and len(got["paths_extra"]) == 5


def test_a_refused_call_with_existing_exports_and_none_new_reads_failed(baseline):
    chat_tools.export_to_csv(**CSV)
    note = ur.note("export_preview_png", {"filename": "p.png", "png_bytes_b64": "!!"})
    assert note["before"]["ids"] and ur.project(note)["outcome"] == "failed"


def test_a_refused_call_that_stored_something_is_uncertain(baseline):
    note = ur.note("export_preview_png", {"filename": "p.png", "png_bytes_b64": "!!"})
    chat_tools.export_to_csv(**CSV)
    assert ur.project(note)["outcome"] == "uncertain"


def test_project_raised_through_outcomes_is_failed_when_nothing_changed(baseline):
    note = outcomes.note_write("export_to_csv", CSV)
    assert outcomes.project_raised(note) == {
        "version": outcomes.VERSION,
        "outcome": "failed",
        "reason": None,
    }


def test_project_raised_never_raises_and_names_its_reason(baseline, monkeypatch):
    assert ur.project_raised(None)["reason"] == "no_submission"
    assert (
        ur.project_raised({"tool": "export_to_csv", "error": True})["reason"]
        == "no_submission"
    )
    note = outcomes.note_write("export_to_csv", CSV)
    monkeypatch.setattr(
        upload_service,
        "list_uploads",
        lambda *a, **k: (_ for _ in ()).throw(OSError("x")),
    )
    assert ur.project_raised(note)["reason"] == "readback_failed"
    monkeypatch.undo()
    chat_tools.export_to_csv(**CSV)
    assert ur.project_raised(note) == {
        "outcome": "uncertain",
        "reason": "changed_before_error",
    }


def test_read_and_classify_answer_a_note_that_errored():
    assert ur.read({"error": True}) == {"error": "no_note"}
    assert ur.classify({"error": True}, {})["reason"] == "no_submission"


def test_the_project_dispatch_takes_no_note():
    assert outcomes.project_write(None)["outcome"] == "uncertain"


def test_verified_is_true_for_these_tools():
    assert effect_map.verified("export_to_csv")
    assert not effect_map.verified("export_chat_summary")
