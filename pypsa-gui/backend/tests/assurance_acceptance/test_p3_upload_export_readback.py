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
