# ruff: noqa: F811
"""A3.6 (AA 41c): the report-store tools are read back from reports/<id>/ and,
for the two exports, from the sealed upload. A successful return whose store
is not the one the request asks for is not completed."""

import copy
import shutil
import importlib.util
import pathlib

import pytest

from harness import effect_map, outcomes, reports_store_readback as rs
from services import chat_tools, upload_service
from services.chat_dispatchers import report_templates as rt
from services.reports import store
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TOOLS = {
    "create_evidence_report",
    "delete_report",
    "set_report_template",
    "set_report_mapping",
    "import_edited_report",
    "export_report_docx",
    "export_report_pdf",
}
PROJECT = "Tool Baseline"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_BUILD = (
    pathlib.Path(__file__).resolve().parents[1]
    / "fixtures"
    / "report_templates"
    / "_build.py"
)


def test_the_report_store_tools_are_exactly_these_and_verified():
    assert outcomes.REPORTS_STORE_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
    assert effect_map.EFFECTS["propose_report_mapping"] == "read_back"  # AA 41d


def _fn(tool):
    return getattr(chat_tools, tool, None) or getattr(rt, tool)


def _go(tool, noted, called=None):
    note = outcomes.note_write(tool, noted)
    _fn(tool)(**(called or noted))
    return outcomes.project_write(note)


def _new(title="T"):
    return chat_tools.create_evidence_report(title=title)["report_id"]


@pytest.fixture
def templates(tmp_path):
    spec = importlib.util.spec_from_file_location("report_template_fixtures", _BUILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {k: v.read_bytes() for k, v in module.build_all(tmp_path).items()}


def _upload(root, data, kind="report_template", name="t.docx"):
    return upload_service.add_upload(
        PROJECT, data, name, DOCX, kind=kind, project_dir=root
    ).file_id


def _outline(root, tid):
    from routers import reports as routes

    return routes._resolve_template(chat_tools._report_project(), tid)[1]


def _plan(outline, text="4 Residual (renamed)"):
    idx = {h.text[:2].strip(): h.index for h in outline.headings if h.level == 1}
    return {
        "entries": [
            {
                "heading_index": idx["1"],
                "action": "keep",
                "new_text": None,
                "section_ids": ["executive_summary"],
            },
            {
                "heading_index": idx["4"],
                "action": "rename",
                "new_text": text,
                "section_ids": [],
            },
        ],
        "inserted": [],
        "placeholders": {},
        "unmapped_sections": [],
        "notes": [],
    }


def _untagged(root, templates):
    tid = _upload(root, templates["corporate_untagged.docx"], name="c.docx")
    return tid


def _edited(root, rid, text="Edited in Word."):
    """The report's own export with one body paragraph changed."""
    import io

    from docx import Document

    from services.reports.docx_writer import render_document_docx

    data = render_document_docx(store.load_report(root, rid), figure_bytes={})
    doc = Document(io.BytesIO(data))
    for p in doc.paragraphs:
        if p.style.name == "Normal" and len(p.text) > 20:
            for run in p.runs[1:]:
                run.text = ""
            p.runs[0].text = text
            break
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _fake_pdf(monkeypatch):
    from services.reports import pdf

    monkeypatch.setattr(pdf, "pdf_available", lambda: True)
    monkeypatch.setattr(
        pdf, "convert_docx_to_pdf", lambda data: b"%PDF-1.4 " + data[:64]
    )


# ── completed, one flow per tool ─────────────────────────────────────────────


def test_create_is_completed_for_the_title_the_route_gives(baseline):
    assert _go("create_evidence_report", {"title": "  Hi  "})["outcome"] == "completed"
    assert _go("create_evidence_report", {"title": "  "})["outcome"] == "completed"
    assert _go("create_evidence_report", {})["outcome"] == "completed"


def test_create_with_another_title_is_not_completed(baseline):
    got = _go("create_evidence_report", {"title": "A"}, {"title": "B"})
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_create_that_stored_nothing_is_failed(baseline):
    note = outcomes.note_write("create_evidence_report", {"title": "A"})
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_a_second_new_report_is_extra(baseline):
    note = outcomes.note_write("create_evidence_report", {"title": "A"})
    first = chat_tools.create_evidence_report(title="A")["report_id"]
    second = chat_tools.create_evidence_report(title="A")["report_id"]
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("partial", "extra_edits")
    assert got["paths_extra"] == [max(first, second)]


def test_create_ignores_a_new_report_that_is_not_the_requested_one(baseline):
    note = outcomes.note_write("create_evidence_report", {"title": "A"})
    chat_tools.create_evidence_report(title="B")
    chat_tools.create_evidence_report(title="A")
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("partial", "extra_edits")


def test_delete_is_completed_when_the_report_is_gone(baseline):
    rid = _new()
    assert _go("delete_report", {"report_id": rid})["outcome"] == "completed"


def test_delete_of_another_report_does_not_complete(baseline):
    a, b = _new("A"), _new("B")
    got = _go("delete_report", {"report_id": a}, {"report_id": b})
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_delete_that_removed_nothing_is_failed(baseline):
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_delete_of_an_unreadable_report_is_still_a_delete(baseline):
    ctx, pid, root = baseline
    rid = _new()
    (store.report_dir(root, rid) / "meta.json").write_text("{")
    assert _go("delete_report", {"report_id": rid})["outcome"] == "completed"


def test_delete_also_removing_another_report_is_partial(baseline):
    a, b = _new("A"), _new("B")
    note = outcomes.note_write("delete_report", {"report_id": a})
    chat_tools.delete_report(a)
    chat_tools.delete_report(b)
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"], got["paths_extra"]) == (
        "partial",
        "extra_edits",
        [b],
    )


@pytest.mark.parametrize("rid", ["nothex", "0" * 16, None, 5])
def test_a_refused_delete_reads_failed(baseline, rid):
    note = outcomes.note_write("delete_report", {"report_id": rid})
    assert note["refused"]
    assert outcomes.project_write(note) == {
        "version": outcomes.VERSION,
        "outcome": "failed",
        "reason": "not_as_requested",
    }


def test_a_refused_call_that_stored_something_reads_uncertain(baseline):
    note = outcomes.note_write("delete_report", {"report_id": "0" * 16})
    _new()
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_template_bind_and_unbind_are_completed(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["tagged_minimal.docx"])
    assert (
        _go("set_report_template", {"report_id": rid, "file_id": tid})["outcome"]
        == "completed"
    )
    # already bound: the claim holds, nothing new is written
    assert (
        _go("set_report_template", {"report_id": rid, "file_id": tid})["outcome"]
        == "completed"
    )
    assert _go("set_report_template", {"report_id": rid})["outcome"] == "completed"
    assert (
        _go("set_report_template", {"report_id": rid, "file_id": ""})["outcome"]
        == "completed"
    )


def test_template_rebind_to_another_file_is_completed(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    a = _upload(root, templates["tagged_minimal.docx"])
    b = _upload(root, templates["corporate_untagged.docx"], name="c.docx")
    chat_tools.set_report_template(rid, a) if hasattr(
        chat_tools, "set_report_template"
    ) else rt.set_report_template(rid, a)
    assert (
        _go("set_report_template", {"report_id": rid, "file_id": b})["outcome"]
        == "completed"
    )


def test_the_wrong_template_under_a_plausible_name_is_not_completed(
    baseline, templates
):
    ctx, pid, root = baseline
    rid = _new()
    a = _upload(root, templates["tagged_minimal.docx"])
    b = _upload(root, templates["corporate_untagged.docx"], name="c.docx")
    got = _go(
        "set_report_template",
        {"report_id": rid, "file_id": a},
        {"report_id": rid, "file_id": b},
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_the_template_bound_to_another_report_is_not_completed(baseline, templates):
    ctx, pid, root = baseline
    a, b = _new("A"), _new("B")
    tid = _upload(root, templates["tagged_minimal.docx"])
    got = _go(
        "set_report_template",
        {"report_id": a, "file_id": tid},
        {"report_id": b, "file_id": tid},
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_template_that_changed_nothing_is_failed(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["tagged_minimal.docx"])
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": tid}
    )
    assert outcomes.project_write(note)["outcome"] == "failed"


@pytest.mark.parametrize(
    "field", ["template_mode", "template_language", "mapping_plan"]
)
def test_each_meta_field_of_the_binding_is_read(baseline, templates, field):
    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["corporate_untagged.docx"], name="c.docx")
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": tid}
    )
    rt.set_report_template(rid, tid)
    value = {
        "template_mode": "tagged",
        "template_language": "zz",
        "mapping_plan": {"entries": []},
    }[field]
    store.update_meta(root, rid, **{field: value})
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_a_template_binding_that_added_an_unexpected_version_is_partial(
    baseline, templates
):
    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["tagged_minimal.docx"])
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": tid}
    )
    rt.set_report_template(rid, tid)
    rdir = store.report_dir(root, rid)
    (rdir / "v9.json").write_text((rdir / "v1.json").read_text())
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"], got["paths_extra"]) == (
        "partial",
        "extra_edits",
        [f"{rid}/v9"],
    )


def test_a_template_binding_that_changed_an_earlier_version_is_partial(
    baseline, templates
):
    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["tagged_minimal.docx"])
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": tid}
    )
    rt.set_report_template(rid, tid)
    path = store.report_dir(root, rid) / "v1.json"
    path.write_text(path.read_text() + " ")
    got = outcomes.project_write(note)
    assert (got["outcome"], got["paths_extra"]) == ("partial", [f"{rid}/v1"])


@pytest.mark.parametrize("rid,file_id", [("0" * 16, "x"), ("bad", "x"), (None, "x")])
def test_a_refused_template_reads_failed(baseline, rid, file_id):
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": file_id}
    )
    assert note["refused"]
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_a_template_upload_that_is_not_found_is_refused(baseline):
    rid = _new()
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": "0" * 16}
    )
    assert note["refused"]


def test_mapping_is_completed_for_the_plan_the_route_stores(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _untagged(root, templates)
    rt.set_report_template(rid, tid)
    plan = _plan(_outline(root, tid))
    assert (
        _go("set_report_mapping", {"report_id": rid, "plan": plan})["outcome"]
        == "completed"
    )
    assert (
        _go("set_report_mapping", {"report_id": rid, "plan": plan, "strict": True})[
            "outcome"
        ]
        == "completed"
    )


def test_mapping_with_another_plan_is_not_completed(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _untagged(root, templates)
    rt.set_report_template(rid, tid)
    out = _outline(root, tid)
    got = _go(
        "set_report_mapping",
        {"report_id": rid, "plan": _plan(out)},
        {"report_id": rid, "plan": _plan(out, "other")},
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_mapping_stored_on_another_report_is_not_completed(baseline, templates):
    ctx, pid, root = baseline
    a, b = _new("A"), _new("B")
    tid = _untagged(root, templates)
    rt.set_report_template(a, tid)
    rt.set_report_template(b, tid)
    plan = _plan(_outline(root, tid))
    got = _go(
        "set_report_mapping",
        {"report_id": a, "plan": plan},
        {"report_id": b, "plan": plan},
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_mapping_that_stored_nothing_is_failed(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _untagged(root, templates)
    rt.set_report_template(rid, tid)
    note = outcomes.note_write(
        "set_report_mapping", {"report_id": rid, "plan": _plan(_outline(root, tid))}
    )
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_mapping_that_wrote_a_version_too_is_partial(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _untagged(root, templates)
    rt.set_report_template(rid, tid)
    args = {"report_id": rid, "plan": _plan(_outline(root, tid))}
    note = outcomes.note_write("set_report_mapping", args)
    rt.set_report_mapping(**args)
    rdir = store.report_dir(root, rid)
    (rdir / "v9.json").write_text((rdir / "v1.json").read_text())
    got = outcomes.project_write(note)
    assert (got["outcome"], got["paths_extra"]) == ("partial", [f"{rid}/v9"])


@pytest.mark.parametrize("plan", ["x", None, 5, [1]])
def test_a_plan_that_is_not_an_object_is_refused(baseline, templates, plan):
    ctx, pid, root = baseline
    rid = _new()
    note = outcomes.note_write("set_report_mapping", {"report_id": rid, "plan": plan})
    assert note["refused"]


def test_a_mapping_the_route_refuses_is_refused(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()  # no template bound: 400 no_template
    note = outcomes.note_write(
        "set_report_mapping", {"report_id": rid, "plan": {"entries": []}}
    )
    assert note["refused"]
    tid = _untagged(root, templates)
    rt.set_report_template(rid, tid)
    plan = {"entries": [{"heading_index": 9999, "action": "keep", "section_ids": []}]}
    note = outcomes.note_write(
        "set_report_mapping", {"report_id": rid, "plan": plan, "strict": True}
    )
    assert note["refused"]
    note = outcomes.note_write("set_report_mapping", {"report_id": rid, "plan": plan})
    assert not note.get("refused")


def test_import_is_completed_for_the_merge_of_the_edited_copy(baseline):
    ctx, pid, root = baseline
    rid = _new()
    fid = _upload(root, _edited(root, rid), kind="report_roundtrip", name="e.docx")
    assert (
        _go("import_edited_report", {"report_id": rid, "file_id": fid})["outcome"]
        == "completed"
    )
    fid2 = _upload(
        root, _edited(root, rid, "Again."), kind="report_roundtrip", name="f.docx"
    )
    args = {"report_id": rid, "file_id": fid2, "bind_as_template": False}
    assert _go("import_edited_report", args)["outcome"] == "completed"


def test_import_of_another_copy_is_not_completed(baseline):
    ctx, pid, root = baseline
    rid = _new()
    a = _upload(
        root, _edited(root, rid, "One."), kind="report_roundtrip", name="a.docx"
    )
    b = _upload(
        root, _edited(root, rid, "Two."), kind="report_roundtrip", name="b.docx"
    )
    got = _go(
        "import_edited_report",
        {"report_id": rid, "file_id": a},
        {"report_id": rid, "file_id": b},
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_import_into_another_report_is_not_completed(baseline):
    ctx, pid, root = baseline
    a, b = _new("A"), _new("B")
    fid = _upload(root, _edited(root, a), kind="report_roundtrip", name="a.docx")
    got = _go(
        "import_edited_report",
        {"report_id": a, "file_id": fid},
        {"report_id": b, "file_id": fid},
    )
    assert got["outcome"] == "uncertain"


def test_import_that_stored_nothing_is_failed(baseline):
    ctx, pid, root = baseline
    rid = _new()
    fid = _upload(root, _edited(root, rid), kind="report_roundtrip", name="a.docx")
    note = outcomes.note_write(
        "import_edited_report", {"report_id": rid, "file_id": fid}
    )
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_import_whose_bind_was_not_recorded_is_not_completed(baseline):
    ctx, pid, root = baseline
    rid = _new()
    fid = _upload(root, _edited(root, rid), kind="report_roundtrip", name="a.docx")
    note = outcomes.note_write(
        "import_edited_report", {"report_id": rid, "file_id": fid}
    )
    chat_tools.import_edited_report(rid, fid)
    store.update_meta(root, rid, roundtrip_file_id=None)
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_import_that_touched_an_earlier_version_is_partial(baseline):
    ctx, pid, root = baseline
    rid = _new()
    fid = _upload(root, _edited(root, rid), kind="report_roundtrip", name="a.docx")
    note = outcomes.note_write(
        "import_edited_report", {"report_id": rid, "file_id": fid}
    )
    chat_tools.import_edited_report(rid, fid)
    path = store.report_dir(root, rid) / "v1.json"
    path.write_text(path.read_text() + " ")
    got = outcomes.project_write(note)
    assert (got["outcome"], got["paths_extra"]) == ("partial", [f"{rid}/v1"])


def test_an_import_the_service_refuses_is_refused(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    for fid in (
        "0" * 16,  # no such upload
        _upload(root, b"not a docx", kind="report_roundtrip", name="x.docx"),
        _upload(
            root,
            templates["tagged_minimal.docx"],
            kind="report_roundtrip",
            name="t.docx",
        ),
    ):
        note = outcomes.note_write(
            "import_edited_report", {"report_id": rid, "file_id": fid}
        )
        assert note["refused"], fid
    note = outcomes.note_write(
        "import_edited_report", {"report_id": "0" * 16, "file_id": "0" * 16}
    )
    assert note["refused"]


# ── the exports ──────────────────────────────────────────────────────────────


def test_a_docx_export_is_completed(baseline):
    rid = _new()
    assert _go("export_report_docx", {"report_id": rid})["outcome"] == "completed"
    assert (
        _go(
            "export_report_docx", {"report_id": rid, "version": 1, "filename": " mine "}
        )["outcome"]
        == "completed"
    )
    assert _go("export_report_docx", {})["outcome"] == "completed"  # the newest report


def test_a_pdf_export_is_completed(baseline, monkeypatch):
    _fake_pdf(monkeypatch)
    rid = _new()
    assert _go("export_report_pdf", {"report_id": rid})["outcome"] == "completed"
    assert (
        _go("export_report_pdf", {"report_id": rid, "filename": "a.PDF"})["outcome"]
        == "completed"
    )


def test_an_export_of_another_report_is_not_completed(baseline):
    a, b = _new("A"), _new("B")
    got = _go(
        "export_report_docx",
        {"report_id": a, "filename": "same.docx"},
        {"report_id": b, "filename": "same.docx"},
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_an_export_of_another_version_is_not_completed(baseline):
    ctx, pid, root = baseline
    rid = _new()
    store.save_version(root, store.load_report(root, rid))
    got = _go(
        "export_report_docx",
        {"report_id": rid, "version": 1},
        {"report_id": rid, "version": 2},
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_an_export_that_stored_nothing_is_failed(baseline):
    rid = _new()
    note = outcomes.note_write("export_report_docx", {"report_id": rid})
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_an_identical_earlier_export_with_no_call_is_not_completed(baseline):
    rid = _new()
    chat_tools.export_report_docx(report_id=rid)
    note = outcomes.note_write("export_report_docx", {"report_id": rid})
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_an_export_of_a_version_that_does_not_exist_is_refused(baseline):
    rid = _new()
    for args in (
        {"report_id": rid, "version": 7},
        {"report_id": "0" * 16},
        {"report_id": "bad"},
    ):
        note = outcomes.note_write("export_report_docx", args)
        assert note["refused"], args


def test_an_export_without_a_seal_is_not_completed(baseline):
    ctx, pid, root = baseline
    rid = _new()
    note = outcomes.note_write("export_report_docx", {"report_id": rid})
    meta = chat_tools.export_report_docx(report_id=rid)
    (root / "assistant_artifacts" / (meta["file_id"] + ".json")).unlink()
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_an_export_whose_bytes_do_not_read_as_the_document_is_not_completed(
    baseline, monkeypatch, caplog
):
    rid = _new()
    note = outcomes.note_write("export_report_docx", {"report_id": rid})
    chat_tools.export_report_docx(report_id=rid)
    monkeypatch.setattr(rs, "_sealed", lambda *a: True)
    monkeypatch.setattr(upload_service, "get_upload_bytes", lambda *a, **k: b"junk")
    with caplog.at_level("WARNING", logger=rs.logger.name):
        got = outcomes.project_write(note)
    assert got["outcome"] != "completed"
    recs = [r for r in caplog.records if r.name == rs.logger.name]
    assert len(recs) == 1 and recs[0].exc_info


def test_an_export_missing_a_disclosure_of_the_version_is_not_completed(baseline):
    rid = _new()
    note = outcomes.note_write("export_report_docx", {"report_id": rid})
    note["want"]["disclosures"].append("a sentence the file does not carry")
    chat_tools.export_report_docx(report_id=rid)
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_a_pdf_without_the_magic_is_not_completed(baseline, monkeypatch):
    from services.reports import pdf

    monkeypatch.setattr(pdf, "pdf_available", lambda: True)
    monkeypatch.setattr(pdf, "convert_docx_to_pdf", lambda data: b"junk")
    rid = _new()
    got = _go("export_report_pdf", {"report_id": rid})
    assert got["outcome"] == "uncertain"


def test_the_pdf_export_is_judged_as_a_pdf_and_the_docx_as_a_docx():
    assert rs._bytes_ok({"fmt": "pdf"}, b"%PDF-1.7 x")
    assert not rs._bytes_ok({"fmt": "pdf"}, b"PK\x03\x04")


WANT = {"report_id": "r", "version": 2, "version_sha256": "h", "fmt": "docx"}


def _record(**over):
    dataset = {"report_id": "r", "version": 2, "version_sha256": "h"}
    manifest = {
        "dataset": dataset,
        "render_spec": {"format": "docx"},
        "artifact_sha256": "d",
    }
    record = {"manifest": manifest}
    for path, value in over.items():
        node = record
        *head, last = path.split(".")
        for key in head:
            node = node[key]
        node[last] = value
    return record


def test_the_seal_binds_report_version_hash_format_and_bytes():
    assert rs._sealed(_record(), "s", "s", WANT, "d")
    assert not rs._sealed(_record(), "s", "t", WANT, "d")
    assert not rs._sealed(_record(), "s", None, WANT, "d")
    assert not rs._sealed(_record(), "s", "s", WANT, "e")
    for path, value in (
        ("manifest.dataset.report_id", "q"),
        ("manifest.dataset.version", 3),
        ("manifest.dataset.version_sha256", "x"),
        ("manifest.render_spec.format", "pdf"),
        ("manifest.artifact_sha256", "e"),
        ("manifest", None),
        ("manifest.dataset", []),
    ):
        assert not rs._sealed(_record(**{path: value}), "s", "s", WANT, "d"), path
    assert not rs._sealed([], "s", "s", WANT, "d")


def test_a_sidecar_that_is_not_json_is_no_seal_and_logged_once(baseline, caplog):
    ctx, pid, root = baseline
    (root / "assistant_artifacts").mkdir(exist_ok=True)
    (root / "assistant_artifacts" / "f.json").write_text("{")
    with caplog.at_level("WARNING", logger=rs.logger.name):
        assert rs._sidecar(root, "f") is None
    recs = [r for r in caplog.records if r.name == rs.logger.name]
    assert len(recs) == 1 and recs[0].exc_info
    assert rs._sidecar(root, "missing") is None
    (root / "assistant_artifacts" / "n.json").write_text("NaN")
    assert rs._sidecar(root, "n") is None


def test_an_unreadable_sidecar_is_uncertain(baseline, monkeypatch):
    rid = _new()
    note = outcomes.note_write("export_report_docx", {"report_id": rid})
    chat_tools.export_report_docx(report_id=rid)
    real = pathlib.Path.read_text

    def denied(self, *a, **k):
        if self.parent.name == "assistant_artifacts":
            raise PermissionError("x")
        return real(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", denied)
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")


# ── every tool: raised, unreadable, never raises ─────────────────────────────


def test_a_handler_that_raised_with_nothing_stored_is_failed(baseline):
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    assert rs.project_raised(note)["outcome"] == "failed"


def test_a_handler_that_raised_after_storing_is_uncertain(baseline):
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    chat_tools.delete_report(rid)
    assert rs.project_raised(note) == {
        "outcome": "uncertain",
        "reason": "changed_before_error",
    }


def test_a_raised_call_with_no_note_reads_the_no_note_verdict():
    assert rs.project_raised(None) == {
        "outcome": "uncertain",
        "reason": "no_submission",
    }


def test_an_unreadable_store_is_uncertain_never_verified(baseline, monkeypatch):
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    chat_tools.delete_report(rid)
    monkeypatch.setattr(
        store, "load_meta", lambda *a, **k: (_ for _ in ()).throw(PermissionError("x"))
    )
    monkeypatch.setattr(
        rs, "_light", lambda root: (_ for _ in ()).throw(PermissionError("x"))
    )
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")
    assert rs.project_raised(note)["outcome"] == "uncertain"


def test_a_busy_report_lock_is_uncertain(baseline, monkeypatch):
    rid = _new()
    note = outcomes.note_write("set_report_template", {"report_id": rid})
    monkeypatch.setattr(
        store,
        "report_lock",
        lambda *a, **k: (_ for _ in ()).throw(store.ReportBusy("busy")),
    )
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")


def test_an_unreadable_meta_is_not_absent(baseline):
    ctx, pid, root = baseline
    rid = _new()
    (store.report_dir(root, rid) / "meta.json").write_text("{")
    assert rs._entry(root, rid) == {"state": "unreadable"}
    note = outcomes.note_write("set_report_template", {"report_id": rid})
    assert note == {"tool": "set_report_template", "error": True}
    assert rs._entry(root, "0" * 16) == {"state": "absent"}
    (store.report_dir(root, rid) / "meta.json").unlink()
    assert rs._entry(root, rid) == {"state": "unreadable"}
    shutil.rmtree(store.report_dir(root, rid))
    assert rs._entry(root, rid) == {"state": "absent"}


def test_the_store_listing_skips_files_and_other_names(baseline):
    ctx, pid, root = baseline
    assert rs._light(root) == {}
    rid = _new()
    folder = store.reports_dir(root)
    (folder / "notes.txt").write_text("x")
    (folder / "not-an-id").mkdir()
    (folder / ("a" * 16)).write_text("file, not a directory")
    assert list(rs._light(root)) == [rid]


def test_no_note_is_logged_once_with_exc_info(baseline, monkeypatch, caplog):
    monkeypatch.setattr(
        rs, "_context", lambda: (_ for _ in ()).throw(RuntimeError("x"))
    )
    with caplog.at_level("WARNING", logger=rs.logger.name):
        got = rs.note("delete_report", {})
    assert got == {"tool": "delete_report", "error": True}
    recs = [r for r in caplog.records if r.name == rs.logger.name]
    assert len(recs) == 1 and recs[0].exc_info
    assert rs.read(got) == {"error": "no_note"}
    assert rs.classify(got, {}) == {"outcome": "uncertain", "reason": "no_submission"}


def test_read_catch_all_is_logged_once_with_exc_info(baseline, monkeypatch, caplog):
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    monkeypatch.setattr(rs, "_light", lambda root: (_ for _ in ()).throw(OSError("x")))
    with caplog.at_level("WARNING", logger=rs.logger.name):
        assert rs.read(note) == {"error": "readback_failed"}
    recs = [r for r in caplog.records if r.name == rs.logger.name]
    assert len(recs) == 1 and recs[0].exc_info


def test_classify_catch_all_reads_uncertain_with_one_logged_record(caplog):
    with caplog.at_level("WARNING", logger=rs.logger.name):
        got = rs.classify({"tool": "delete_report", "before": 1}, {"after": 1})
    assert got == {"outcome": "uncertain", "reason": "readback_failed"}
    recs = [r for r in caplog.records if r.name == rs.logger.name]
    assert len(recs) == 1 and recs[0].exc_info


@pytest.mark.parametrize("tool", sorted(TOOLS))
@pytest.mark.parametrize("read_", [None, {}, {"error": "x"}, {"after": 1}])
def test_classify_never_raises(tool, read_):
    for note_ in (None, {"tool": tool}, {"tool": tool, "error": True}):
        rs.classify(note_, read_)


# ── branches the flows above do not reach (mutants) ─────────────────────────


def _deep(**over):
    deep = {
        "meta": {
            "title": "T",
            "mode": "evidence_only",
            "template_mode": None,
            "template_language": None,
            "mapping_plan": None,
            "roundtrip_file_id": None,
        },
        "latest": 1,
        "versions": [1],
        "shas": {1: "a"},
        "doc": {
            "report_id": "r",
            "title": "T",
            "template_file_id": None,
            "digest": "d",
        },
    }
    deep = copy.deepcopy(deep)
    for path, value in copy.deepcopy(over).items():
        node = deep
        *head, last = path.split("__")
        for key in head:
            node = node[key]
        node[last] = value
    return deep


def _verdict(check, want, after, before=None, **read_):
    note_ = {
        "tool": check,
        "want": {"report_id": "r", **want},
        "before": before or {"r": {"state": "ok"}},
    }
    read_ = {"after": note_["before"], "deep": {"r": after}, **read_}
    return rs.classify(note_, read_)


CREATE_BAD = [
    {"versions": [1, 2]},
    {"meta__title": "X"},
    {"meta__mode": "generated"},
    {"latest": 2},
    {"doc": None},
    {"doc__report_id": "q"},
    {"doc__title": "X"},
    {"doc__template_file_id": "f"},
]


@pytest.mark.parametrize("bad", CREATE_BAD)
def test_every_field_of_a_new_report_is_read(bad):
    note_ = {"tool": "create_evidence_report", "want": {"title": "T"}, "before": {}}
    good = {"after": {"r": {"state": "ok"}}, "deep": {"r": _deep()}}
    assert rs.classify(note_, good)["outcome"] == "completed"
    got = rs.classify(note_, {**good, "deep": {"r": _deep(**bad)}})
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


TEMPLATE_WANT = {
    "file_id": "f",
    "mode": "tagged",
    "language": "en",
    "new_version": 2,
    "before": _deep(versions=[1], shas={1: "a"}, latest=1),
}
TEMPLATE_GOOD = {
    "meta__template_mode": "tagged",
    "meta__template_language": "en",
    "latest": 2,
    "versions": [1, 2],
    "shas": {1: "a", 2: "b"},
    "doc": {"report_id": "r", "title": "T", "template_file_id": "f", "digest": "d"},
}


@pytest.mark.parametrize(
    "bad",
    [
        {"doc": None},
        {"doc__template_file_id": "g"},
        {"meta__template_mode": "untagged"},
        {"meta__template_language": "de"},
        {"latest": 3},
        {"meta__mapping_plan": {"a": 1}},
    ],
)
def test_every_field_of_a_template_binding_is_read(bad):
    assert (
        _verdict("set_report_template", TEMPLATE_WANT, _deep(**TEMPLATE_GOOD))[
            "outcome"
        ]
        == "completed"
    )
    got = _verdict(
        "set_report_template", TEMPLATE_WANT, _deep(**{**TEMPLATE_GOOD, **bad})
    )
    assert got["outcome"] == "failed"


def test_a_template_binding_with_no_new_version_expected_ignores_the_version_fields():
    want = {**TEMPLATE_WANT, "new_version": None}
    after = _deep(
        **{
            **TEMPLATE_GOOD,
            "latest": 1,
            "versions": [1],
            "shas": {1: "a"},
            "meta__mapping_plan": {"keep": 1},
        }
    )
    assert _verdict("set_report_template", want, after)["outcome"] == "completed"


IMPORT_WANT = {
    "load": 2,
    "digest": "d",
    "bind": True,
    "file_id": "f",
    "before": _deep(versions=[1], shas={1: "a"}),
}
IMPORT_GOOD = {
    "latest": 2,
    "versions": [1, 2],
    "shas": {1: "a", 2: "b"},
    "meta__roundtrip_file_id": "f",
}


@pytest.mark.parametrize(
    "bad",
    [
        {"doc": None},
        {"doc__digest": "e"},
        {"latest": 3},
        {"meta__roundtrip_file_id": None},
    ],
)
def test_every_field_of_an_import_is_read(bad):
    assert (
        _verdict("import_edited_report", IMPORT_WANT, _deep(**IMPORT_GOOD))["outcome"]
        == "completed"
    )
    got = _verdict("import_edited_report", IMPORT_WANT, _deep(**{**IMPORT_GOOD, **bad}))
    assert got["outcome"] == "failed"


def test_an_import_that_did_not_bind_does_not_read_the_roundtrip_file():
    want = {**IMPORT_WANT, "bind": False}
    after = _deep(**{**IMPORT_GOOD, "meta__roundtrip_file_id": None})
    assert _verdict("import_edited_report", want, after)["outcome"] == "completed"


def test_a_mapping_is_compared_as_json():
    want = {"plan": {"a": [1, 2.0]}, "before": _deep()}
    after = _deep(meta__mapping_plan={"a": [1, 2]})
    assert _verdict("set_report_mapping", want, after)["outcome"] == "completed"
    after = _deep(meta__mapping_plan=None)
    assert _verdict("set_report_mapping", want, after)["outcome"] == "failed"


@pytest.mark.parametrize(
    "tool", ["set_report_template", "set_report_mapping", "import_edited_report"]
)
def test_a_report_that_is_not_readable_after_the_call_is_not_completed(tool):
    note_ = {
        "tool": tool,
        "before": {"r": {"state": "ok", "latest": 1}},
        "want": {"report_id": "r", "before": _deep()},
    }
    got = rs.classify(note_, {"after": {"r": {"state": "unreadable"}}, "deep": {}})
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_a_not_completed_call_with_a_tampered_version_but_no_other_change_is_uncertain():
    after = _deep(
        **{**TEMPLATE_GOOD, "doc__template_file_id": "g", "shas": {1: "z", 2: "b"}}
    )
    got = _verdict("set_report_template", TEMPLATE_WANT, after)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_the_version_extras_name_added_changed_and_vanished_files():
    before = _deep(versions=[1, 2], shas={1: "a", 2: "b"})
    after = _deep(versions=[1, 3, 4], shas={1: "a", 3: "c", 4: "d"})
    assert rs._version_extras("r", before, after, 4) == ["r/v2", "r/v3"]
    assert rs._version_extras("r", before, before, None) == []


@pytest.mark.parametrize(
    "status,refused",
    [(400, True), (404, True), (422, True), (409, False), (500, False)],
)
def test_only_the_routes_own_refusals_read_as_refused(
    baseline, monkeypatch, templates, status, refused
):
    from fastapi import HTTPException

    from routers import reports as routes

    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["tagged_minimal.docx"])
    monkeypatch.setattr(
        routes,
        "_resolve_template",
        lambda *a: (_ for _ in ()).throw(HTTPException(status, {})),
    )
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": tid}
    )
    assert bool(note.get("refused")) is refused
    assert bool(note.get("error")) is not refused


def test_a_stray_report_folder_beside_a_delete_is_an_extra_change(baseline):
    ctx, pid, root = baseline
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    chat_tools.delete_report(rid)
    (store.reports_dir(root) / ("b" * 16)).mkdir()
    got = outcomes.project_write(note)
    assert (got["outcome"], got["paths_extra"]) == ("partial", ["b" * 16])


def test_a_vanished_target_after_a_template_call_is_uncertain(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["tagged_minimal.docx"])
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": tid}
    )
    chat_tools.delete_report(rid)
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_an_unreadable_target_after_the_call_is_not_a_read_failure(baseline, templates):
    ctx, pid, root = baseline
    rid = _new()
    tid = _upload(root, templates["tagged_minimal.docx"])
    note = outcomes.note_write(
        "set_report_template", {"report_id": rid, "file_id": tid}
    )
    rt.set_report_template(rid, tid)
    (store.report_dir(root, rid) / "meta.json").write_text("{")
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


# ── survivors of the first mutant run (AA 41c, round 2) ─────────────────────


def _args_for(tool, rid, tid="0" * 16):
    return {
        "create_evidence_report": {"title": "A"},
        "delete_report": {"report_id": rid},
        "set_report_template": {"report_id": rid},
        "set_report_mapping": {"report_id": rid, "plan": {}},
        "import_edited_report": {"report_id": rid, "file_id": tid},
        "export_report_docx": {"report_id": rid},
        "export_report_pdf": {"report_id": rid},
    }[tool]


@pytest.mark.parametrize(
    "tool", sorted(TOOLS - {"create_evidence_report", "delete_report"})
)
def test_an_unreadable_meta_makes_every_tool_note_an_error(baseline, tool):
    ctx, pid, root = baseline
    rid = _new()
    (store.report_dir(root, rid) / "meta.json").write_text("{")
    assert outcomes.note_write(tool, _args_for(tool, rid)) == {
        "tool": tool,
        "error": True,
    }


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_a_raised_call_with_an_unchanged_store_reads_failed_through_outcomes(
    baseline, tool
):
    rid = _new()
    note = outcomes.note_write(tool, _args_for(tool, rid))
    assert outcomes.project_raised(note) == {
        "version": outcomes.VERSION,
        "outcome": "failed",
        "reason": None,
    }


def test_project_write_of_no_note_does_not_raise():
    assert isinstance(outcomes.project_write(None), dict)


def test_the_listing_sees_a_version_bump_and_ignores_junk_names(baseline):
    ctx, pid, root = baseline
    rid = _new()
    before = rs._light(root)
    meta = store.load_meta(root, rid)
    store._write_meta(
        store.report_dir(root, rid), meta.model_copy(update={"latest_version": 5})
    )
    assert rs._changed(before, rs._light(root)) == {rid}
    store._write_meta(store.report_dir(root, rid), meta)
    assert rs._changed(before, rs._light(root)) == set()
    rdir = store.report_dir(root, rid)
    (rdir / "v7.json").write_text((rdir / "v1.json").read_text())
    assert rs._changed(before, rs._light(root)) == {rid}
    (store.reports_dir(root) / ("a" * 16 + "x")).mkdir()
    assert list(rs._light(root)) == [rid]


def test_a_report_folder_without_meta_that_vanishes_is_no_change():
    assert rs._changed({"a": {"state": "absent"}}, {}) == set()
    assert rs._changed({}, {"a": {"state": "absent"}}) == set()


def test_the_digest_ignores_version_and_created_at_only():
    d = {"a": 1, "version": 1, "created_at": "x"}
    assert rs._digest(d) == rs._digest({"a": 1, "version": 2, "created_at": "y"})
    assert rs._digest(d) != rs._digest({"a": 2, "version": 1, "created_at": "x"})


@pytest.mark.parametrize("how", ["dict", "other_id"])
def test_an_import_is_read_against_what_the_service_validates_and_pins(
    baseline, monkeypatch, how
):
    from services.reports import roundtrip_service

    real = roundtrip_service._merge_round_trip()

    def merge(base, result):
        merged = real(base, result)
        if how == "dict":
            return merged.model_dump()
        return merged.model_copy(update={"report_id": "f" * 16})

    ctx, pid, root = baseline
    rid = _new()
    fid = _upload(root, _edited(root, rid), kind="report_roundtrip", name="e.docx")
    monkeypatch.setattr(roundtrip_service, "_merge_round_trip", lambda: merge)
    assert (
        _go("import_edited_report", {"report_id": rid, "file_id": fid})["outcome"]
        == "completed"
    )


def test_an_export_with_no_report_to_default_to_is_refused_and_other_errors_are_not(
    baseline, monkeypatch
):
    from fastapi import HTTPException

    assert outcomes.note_write("export_report_docx", {})["refused"]
    monkeypatch.setattr(
        chat_tools,
        "_newest_report_id",
        lambda p: (_ for _ in ()).throw(HTTPException(409, {})),
    )
    assert outcomes.note_write("export_report_docx", {}) == {
        "tool": "export_report_docx",
        "error": True,
    }


def test_an_export_of_an_older_version_is_read_against_that_version(baseline):
    ctx, pid, root = baseline
    rid = _new()
    store.save_version(root, store.load_report(root, rid))
    assert (
        _go("export_report_docx", {"report_id": rid, "version": 1})["outcome"]
        == "completed"
    )
    note = outcomes.note_write("export_report_docx", {"report_id": rid, "version": 1})
    from services.reports.report_job import disclosure_texts

    want = disclosure_texts(store.load_report(root, rid, 1))
    assert want and note["want"]["disclosures"] == want
    assert note["want"]["version_sha256"] == store.version_sha256(root, rid, 1)


def test_the_seal_reads_a_non_dict_level_as_nothing():
    same = {"report_id": "x", "version": "x", "version_sha256": "x", "fmt": "docx"}
    record = {
        "manifest": {
            "dataset": "x",
            "render_spec": {"format": "docx"},
            "artifact_sha256": "d",
        }
    }
    assert not rs._sealed(record, "s", "s", same, "d")


def test_bytes_that_are_not_a_word_document_are_not_the_docx(caplog):
    with caplog.at_level("WARNING", logger=rs.logger.name):
        assert rs._bytes_ok({"fmt": "docx", "disclosures": []}, b"junk") is False
    assert len([r for r in caplog.records if r.name == rs.logger.name]) == 1
    assert rs._bytes_ok({"fmt": "pdf"}, b"%PDFx") is False
    assert rs._bytes_ok({"fmt": "pdf"}, b"%PDF-") is True


def test_an_export_with_no_sealed_sidecar_is_a_new_file_that_is_not_the_request(
    baseline,
):
    ctx, pid, root = baseline
    rid = _new()
    note = outcomes.note_write("export_report_docx", {"report_id": rid})
    meta = chat_tools.export_report_docx(report_id=rid)
    (root / "assistant_artifacts" / (meta["file_id"] + ".json")).unlink()
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_a_refused_export_is_read_without_candidates(baseline):
    note = outcomes.note_write("export_report_docx", {"report_id": "0" * 16})
    assert note["refused"]
    assert "found" not in rs.read(note)
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_a_note_for_no_arguments_is_an_ordinary_note(baseline):
    note = rs.note("delete_report", None)
    assert note.get("refused") and "error" not in note


def test_only_the_new_report_is_judged_against_the_requested_title(baseline):
    ctx, pid, root = baseline
    _new("A")
    broken = _new("Z")
    (store.report_dir(root, broken) / "meta.json").write_text("{")
    assert _go("create_evidence_report", {"title": "A"})["outcome"] == "completed"


def test_a_delete_that_left_an_unreadable_meta_is_not_gone(baseline):
    ctx, pid, root = baseline
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    (store.report_dir(root, rid) / "meta.json").write_text("{")
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def test_a_delete_that_removed_nothing_reads_no_version_files(baseline, monkeypatch):
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    monkeypatch.setattr(rs, "_deep", lambda *a: (_ for _ in ()).throw(OSError("x")))
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_classify_reads_a_missing_or_failed_read_without_a_log(caplog):
    note_ = {"tool": "delete_report", "before": {}, "want": {"report_id": "r"}}
    with caplog.at_level("WARNING", logger=rs.logger.name):
        for read_ in (None, {"error": "x"}):
            assert rs.classify(note_, read_) == {
                "outcome": "uncertain",
                "reason": "readback_failed",
            }
    assert not [r for r in caplog.records if r.name == rs.logger.name]


@pytest.mark.parametrize("n,shown", [(5, 5), (6, 5)])
def test_paths_extra_are_capped_at_five(n, shown):
    others = [f"{i:016x}" for i in range(n)]
    ok = {"state": "ok"}
    note_ = {
        "tool": "delete_report",
        "want": {"report_id": "r"},
        "before": {"r": ok, **dict.fromkeys(others, ok)},
    }
    got = rs.classify(note_, {"after": {}})
    assert got["paths_extra"] == others[:shown]


def test_the_extras_and_the_good_reports_are_named_in_order():
    before = _deep(versions=[1], shas={1: "a"})
    after = _deep(versions=[1, 9, 2], shas={1: "a", 9: "b", 2: "c"})
    assert rs._version_extras("r", before, after, None) == ["r/v2", "r/v9"]
    note_ = {"tool": "create_evidence_report", "want": {"title": "T"}, "before": {}}
    read_ = {
        "after": {"b": {"state": "ok"}, "a": {"state": "ok"}},
        "deep": {"b": _deep(doc__report_id="b"), "a": _deep(doc__report_id="a")},
    }
    assert rs.classify(note_, read_)["paths_extra"] == ["b"]


def test_a_raised_call_whose_read_failed_reads_readback_failed(baseline, monkeypatch):
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    monkeypatch.setattr(rs, "_light", lambda root: (_ for _ in ()).throw(OSError("x")))
    assert rs.project_raised(note) == {
        "outcome": "uncertain",
        "reason": "readback_failed",
    }


# ── GK B (95): dedup hits and entries that are not files ────────────────────


def test_a_second_identical_report_exported_after_the_first_reads_uncertain(
    baseline, monkeypatch
):
    # The docx prints "generated <created_at to the minute>", so two reports
    # created either side of a minute boundary export different bytes and
    # never dedup. Freeze the creation clock so "identical" is exact.
    from datetime import UTC, datetime
    from services.reports import assemble

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 2, 3, 4, 5, 678901, tzinfo=tz or UTC)

    monkeypatch.setattr(assemble, "datetime", _Frozen)
    # The .docx zip stamps each part with the wall clock (2 s steps), so two
    # exports either side of a step differ too: freeze zipfile's clock as well.
    import time
    import types
    import zipfile

    monkeypatch.setattr(
        zipfile,
        "time",
        types.SimpleNamespace(time=lambda: 1_767_323_045.0, localtime=time.localtime),
    )
    a, b = _new("Same"), _new("Same")
    chat_tools.export_report_docx(report_id=a)
    note = outcomes.note_write("export_report_docx", {"report_id": b})
    chat_tools.export_report_docx(report_id=b)
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


def _replace_with_dir(root, rid, name):
    path = store.report_dir(root, rid) / name
    path.unlink()
    path.mkdir()


@pytest.mark.parametrize("name", ["meta.json", "v1.json"])
@pytest.mark.parametrize(
    "tool", sorted(TOOLS - {"create_evidence_report", "delete_report"})
)
def test_a_meta_or_version_that_is_a_directory_is_unreadable_for_every_reader(
    baseline, tool, name
):
    ctx, pid, root = baseline
    rid = _new()
    _replace_with_dir(root, rid, name)
    assert outcomes.note_write(tool, _args_for(tool, rid)) == {
        "tool": tool,
        "error": True,
    }


def test_a_delete_over_a_folder_that_stayed_is_not_gone(baseline):
    ctx, pid, root = baseline
    rid = _new()
    note = outcomes.note_write("delete_report", {"report_id": rid})
    shutil.rmtree(store.report_dir(root, rid))
    store.report_dir(root, rid).mkdir()
    (store.report_dir(root, rid) / "meta.json").mkdir()
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")


@pytest.mark.parametrize("name", ["meta.json", "v1.json"])
def test_a_new_report_whose_files_are_directories_is_not_the_request(baseline, name):
    ctx, pid, root = baseline
    note = outcomes.note_write("create_evidence_report", {"title": "A"})
    rid = chat_tools.create_evidence_report(title="A")["report_id"]
    _replace_with_dir(root, rid, name)
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")
