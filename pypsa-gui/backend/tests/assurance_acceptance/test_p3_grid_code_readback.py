"""A3.6 (AA 40, PR b): the grid-code tools are read back from the grid_codes folder.

The right store is made by the service itself; the wrong one is written here.
A successful return with a wrong read-back is not completed, and an absent or
unreadable store never reads verified.
"""

import hashlib
import json

import pytest
import yaml

from db.models import User
from harness import effect_map, outcomes
from harness import grid_code_readback as R
from services import campus_grid_code_service as G
from services import chat_tools, project_registry, upload_service

TOOLS = {
    "campus_upload_grid_code_document",
    "campus_delete_grid_code_document",
    "campus_extract_grid_code",
    "campus_new_grid_code_draft",
    "campus_save_grid_code_draft",
    "campus_confirm_grid_code_limit",
    "campus_delete_grid_code_draft",
    "campus_publish_grid_code",
    "campus_delete_published_grid_code",
}
PDF = b"%PDF-1.4 a grid code"
SHA = hashlib.sha256(PDF).hexdigest()
PID = "gc_test"


@pytest.fixture
def hub(_auth_db, seeded_identity, monkeypatch):
    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])
        project = project_registry.create_root(db, user, "Chat Hub")
        project_registry.ensure_project_dir(project)
        monkeypatch.setattr(G, "_require", lambda project: None)
        monkeypatch.setattr(G, "_count_pages", lambda data: 5)
        monkeypatch.setattr(chat_tools, "_require_active_project", lambda: "Chat Hub")
        monkeypatch.setattr(
            upload_service, "get_upload_bytes", lambda name, fid, **k: PDF
        )
        yield project


@pytest.fixture
def root(hub):
    return R._paths(hub)[0]


def _note(tool, **args):
    return outcomes.note_write(tool, {"project_id": "Chat Hub", **args})


def _verdict(note):
    return outcomes.project_write(note)


def _put(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())


def _draft_with(hub, mutate=None):
    G.new_draft(hub, PID)
    if mutate:
        path = R._paths(hub)[0] / "drafts" / f"{PID}.yaml"
        profile = yaml.safe_load(path.read_text())
        mutate(profile)
        path.write_text(G._dump(profile))


def _extracted(profile):
    profile["q_range_demand"]["source"] = "extracted"
    profile["q_range_demand"]["page"] = 3
    profile["q_range_demand"]["quote"] = "the quote"
    profile["document"] = {"sha256": SHA, "filename": "code.pdf", "title": "t"}


def test_the_grid_code_tools_are_exactly_these_and_verified():
    assert outcomes.GRID_CODE_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
        assert R._targets(
            tool, {"profile_id": "p", "document_id": "d"}, {"doc_id": "x"}
        )


# ── upload / delete document ────────────────────────────────────────────────


def test_an_upload_that_stored_the_pdf_and_its_meta_is_completed(hub):
    note = _note("campus_upload_grid_code_document", file_id="f1")
    G.upload_document(hub, PDF, "code.pdf")
    assert _verdict(note)["outcome"] == "completed"


def test_an_upload_with_a_page_selection_expects_the_kept_ranges(hub):
    note = _note("campus_upload_grid_code_document", file_id="f1", page_ranges="1-2, 4")
    G.upload_document(hub, PDF, "code.pdf", page_ranges="1-2, 4")
    assert _verdict(note)["outcome"] == "completed"
    note = _note("campus_upload_grid_code_document", file_id="f1", page_ranges="2")
    out = _verdict(note)  # nothing changed since the first upload
    assert out["outcome"] == "failed" and out["reason"] == "not_as_requested", out
    assert out["paths_not_done"] == [f"documents/{SHA}.json"]


def test_an_upload_that_stored_other_bytes_is_not_completed(hub, root):
    note = _note("campus_upload_grid_code_document", file_id="f1")
    _put(root, f"documents/{SHA}.pdf", b"%PDF-1.4 other")
    out = _verdict(note)
    assert out["outcome"] == "uncertain", out
    assert f"documents/{SHA}.pdf" in out["paths_not_done"]


def test_an_upload_that_stored_nothing_is_failed(hub):
    out = _verdict(_note("campus_upload_grid_code_document", file_id="f1"))
    assert out["outcome"] == "failed" and out["reason"] == "not_as_requested", out


def test_an_upload_with_a_wrong_meta_is_not_completed(hub, root):
    note = _note("campus_upload_grid_code_document", file_id="f1")
    G.upload_document(hub, PDF, "code.pdf")
    meta = json.loads((root / f"documents/{SHA}.json").read_text())
    for key, value in (("size", 1), ("id", "x"), ("sha256", "x")):
        _put(root, f"documents/{SHA}.json", json.dumps({**meta, key: value}))
        out = _verdict(note)
        assert out["outcome"] == "uncertain", (key, out)
    _put(root, f"documents/{SHA}.json", "not json")
    assert _verdict(note)["outcome"] == "uncertain"
    _put(root, f"documents/{SHA}.json", "[1]")
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_second_identical_upload_is_completed(hub):
    G.upload_document(hub, PDF, "code.pdf")
    note = _note("campus_upload_grid_code_document", file_id="f1")
    assert _verdict(note)["outcome"] == "completed"


def test_an_upload_that_also_wrote_a_draft_is_partial(hub, root):
    note = _note("campus_upload_grid_code_document", file_id="f1")
    G.upload_document(hub, PDF, "code.pdf")
    G.new_draft(hub, "stray")
    out = _verdict(note)
    assert out["outcome"] == "partial" and out["reason"] == "extra_edits", out
    assert out["paths_extra"] == ["drafts/stray.yaml"]


def test_a_delete_document_is_completed_only_when_both_files_are_gone(hub, root):
    G.upload_document(hub, PDF, "code.pdf")
    note = _note("campus_delete_grid_code_document", document_id=SHA)
    out = _verdict(note)
    assert out["outcome"] == "failed", out
    assert sorted(out["paths_not_done"]) == [
        f"documents/{SHA}.json",
        f"documents/{SHA}.pdf",
    ]
    (root / f"documents/{SHA}.pdf").unlink()
    assert _verdict(note)["outcome"] == "uncertain"
    (root / f"documents/{SHA}.json").unlink()
    assert _verdict(note)["outcome"] == "completed"


def test_a_delete_document_with_a_bad_id_reads_no_submission(hub):
    out = _verdict(_note("campus_delete_grid_code_document", document_id="nope"))
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


# ── new / save / confirm / delete draft ─────────────────────────────────────


def test_a_new_draft_written_as_the_service_would_is_completed(hub):
    note = _note("campus_new_grid_code_draft", profile_id=PID, title=" My code ")
    G.new_draft(hub, PID, " My code ")
    assert _verdict(note)["outcome"] == "completed"


def test_a_new_draft_with_the_default_title_is_completed(hub):
    note = _note("campus_new_grid_code_draft", profile_id=PID)
    G.new_draft(hub, PID)
    assert _verdict(note)["outcome"] == "completed"


def test_a_new_draft_with_another_title_is_not_completed(hub, root):
    note = _note("campus_new_grid_code_draft", profile_id=PID, title="Mine")
    G.new_draft(hub, PID, "Theirs")
    out = _verdict(note)
    assert out["outcome"] == "uncertain", out
    assert out["paths_not_done"] == [f"drafts/{PID}.yaml"]


def test_a_new_draft_that_left_the_old_review_is_not_completed(hub, root):
    _put(root, f"drafts/{PID}.review.json", "{}")
    note = _note("campus_new_grid_code_draft", profile_id=PID, overwrite=True)
    G.new_draft(hub, PID, overwrite=True)
    assert _verdict(note)["outcome"] == "completed"
    _put(root, f"drafts/{PID}.review.json", "{}")
    out = _verdict(note)
    assert out["outcome"] == "uncertain", out


def test_a_new_draft_that_wrote_nothing_is_failed(hub):
    out = _verdict(_note("campus_new_grid_code_draft", profile_id=PID))
    assert out["outcome"] == "failed", out


def test_a_saved_draft_is_completed_only_with_the_validated_text(hub, root):
    _draft_with(hub)
    text = (root / f"drafts/{PID}.yaml").read_text()
    profile = yaml.safe_load(text)
    profile["title"] = "Edited"
    edited = yaml.safe_dump(profile, sort_keys=False)
    note = _note("campus_save_grid_code_draft", profile_id=PID, yaml=edited)
    assert _verdict(note)["outcome"] == "failed"  # nothing saved yet
    G.save_draft(hub, PID, edited)
    assert _verdict(note)["outcome"] == "completed"
    profile["title"] = "Another"
    _put(root, f"drafts/{PID}.yaml", G._dump(profile))
    assert _verdict(note)["outcome"] == "uncertain"  # something else was saved


def test_a_save_of_text_the_service_refuses_reads_no_submission(hub):
    _draft_with(hub)
    out = _verdict(_note("campus_save_grid_code_draft", profile_id=PID, yaml="a: ["))
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


def test_a_confirmed_limit_is_completed_only_when_it_became_code(hub, root):
    _draft_with(hub, _extracted)
    note = _note(
        "campus_confirm_grid_code_limit", profile_id=PID, limit="q_range_demand"
    )
    out = _verdict(note)
    assert out["outcome"] == "failed", out  # still extracted
    G.confirm(hub, PID, "q_range_demand")
    assert _verdict(note)["outcome"] == "completed"


def test_a_confirm_of_a_limit_that_is_not_extracted_reads_no_submission(hub):
    _draft_with(hub)
    out = _verdict(
        _note("campus_confirm_grid_code_limit", profile_id=PID, limit="q_range_demand")
    )
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


def test_a_confirm_that_changed_another_limit_is_not_completed(hub, root):
    _draft_with(hub, _extracted)
    note = _note(
        "campus_confirm_grid_code_limit", profile_id=PID, limit="q_range_demand"
    )
    profile = yaml.safe_load((root / f"drafts/{PID}.yaml").read_text())
    profile["q_range_demand"]["source"] = "code"
    profile["rvc_limit_pct"]["source"] = "code"
    _put(root, f"drafts/{PID}.yaml", G._dump(profile))
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_delete_draft_is_completed_only_when_both_files_are_gone(hub, root):
    _draft_with(hub)
    _put(root, f"drafts/{PID}.review.json", "{}")
    note = _note("campus_delete_grid_code_draft", profile_id=PID)
    assert _verdict(note)["outcome"] == "failed"
    (root / f"drafts/{PID}.yaml").unlink()
    out = _verdict(note)
    assert out["outcome"] == "uncertain"
    assert out["paths_not_done"] == [f"drafts/{PID}.review.json"]
    (root / f"drafts/{PID}.review.json").unlink()
    assert _verdict(note)["outcome"] == "completed"


# ── publish / delete published ──────────────────────────────────────────────


def _publishable(hub):
    _draft_with(hub)
    return _note("campus_publish_grid_code", profile_id=PID)


def test_a_published_profile_equal_to_the_validated_draft_is_completed(hub):
    note = _publishable(hub)
    assert _verdict(note)["outcome"] == "failed"
    G.publish(hub, PID)
    assert _verdict(note)["outcome"] == "completed"


def test_a_published_profile_with_other_text_is_not_completed(hub, root):
    note = _publishable(hub)
    _put(root, f"{PID}.yaml", "title: other\n")
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [f"{PID}.yaml"]


def test_a_publish_that_changed_the_draft_is_partial(hub, root):
    note = _publishable(hub)
    G.publish(hub, PID)
    _put(root, f"drafts/{PID}.yaml", "title: changed\n")
    out = _verdict(note)
    assert out["outcome"] == "partial", out
    assert out["paths_extra"] == [f"drafts/{PID}.yaml"]


def test_a_publish_of_a_draft_that_does_not_exist_reads_no_submission(hub):
    out = _verdict(_note("campus_publish_grid_code", profile_id="nope"))
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


def test_a_delete_published_is_completed_only_when_the_file_is_gone(hub, root):
    _publishable(hub)
    G.publish(hub, PID)
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    assert _verdict(note)["outcome"] == "failed"
    G.delete_published(hub, PID)
    assert _verdict(note)["outcome"] == "completed"


# ── extract ─────────────────────────────────────────────────────────────────


def _extracted_draft(hub, root, doc=SHA, review_doc=SHA):
    G.new_draft(hub, PID)
    profile = yaml.safe_load((root / f"drafts/{PID}.yaml").read_text())
    profile["document"] = {"sha256": doc, "filename": "code.pdf", "title": "t"}
    _put(root, f"drafts/{PID}.yaml", G._dump(profile))
    _put(root, f"drafts/{PID}.review.json", json.dumps({"document": review_doc}))


def _extract_note(**args):
    return _note("campus_extract_grid_code", document_id=SHA, profile_id=PID, **args)


def test_an_extract_that_left_a_draft_naming_the_document_is_completed(hub, root):
    note = _extract_note()
    assert _verdict(note)["outcome"] == "failed"
    _extracted_draft(hub, root)
    assert _verdict(note)["outcome"] == "completed"


def test_an_extract_defaults_the_profile_id_from_the_document(hub, root):
    note = _note("campus_extract_grid_code", document_id=SHA)
    assert note["targets"] == [
        f"drafts/{G.default_profile_id(SHA)}.yaml",
        f"drafts/{G.default_profile_id(SHA)}.review.json",
    ]


@pytest.mark.parametrize("which", ["doc", "review"])
def test_an_extract_naming_another_document_is_not_completed(hub, root, which):
    note = _extract_note()
    other = "f" * 64
    if which == "doc":
        _extracted_draft(hub, root, doc=other)
    else:
        _extracted_draft(hub, root, review_doc=other)
    assert _verdict(note)["outcome"] == "uncertain"


def test_an_extract_without_a_review_is_not_completed(hub, root):
    note = _extract_note()
    _extracted_draft(hub, root)
    (root / f"drafts/{PID}.review.json").unlink()
    out = _verdict(note)
    assert out["outcome"] == "uncertain"
    assert out["paths_not_done"] == [f"drafts/{PID}.review.json"]
    _put(root, f"drafts/{PID}.review.json", "not json")
    assert _verdict(note)["outcome"] == "uncertain"


def test_an_extract_whose_draft_does_not_validate_is_not_completed(hub, root):
    note = _extract_note()
    _extracted_draft(hub, root)
    _put(root, f"drafts/{PID}.yaml", f"document: {{sha256: {SHA}}}\n")
    assert _verdict(note)["outcome"] == "uncertain"
    _put(root, f"drafts/{PID}.yaml", "[1, 2]")
    assert _verdict(note)["outcome"] == "uncertain"


def test_an_extract_that_left_the_old_draft_alone_is_not_completed(hub, root):
    _extracted_draft(hub, root)
    note = _extract_note(overwrite=True)
    out = _verdict(note)
    assert out["outcome"] == "failed", out
    assert out["paths_not_done"] == [f"drafts/{PID}.yaml"]


def test_an_extract_may_not_touch_another_draft(hub, root):
    note = _extract_note()
    _extracted_draft(hub, root)
    G.new_draft(hub, "stray")
    out = _verdict(note)
    assert out["outcome"] == "partial" and out["paths_extra"] == ["drafts/stray.yaml"]


# ── the store, not the result ───────────────────────────────────────────────


def test_an_unreadable_file_reads_uncertain_never_absent(hub, root, monkeypatch):
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    _put(root, f"{PID}.yaml", "title: x\n")
    real_open = open

    def deny(path, *a, **k):
        if str(path).endswith(f"{PID}.yaml"):
            raise PermissionError(13, "denied")
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", deny)
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out


def test_a_missing_folder_is_absent_not_unreadable(hub, root):
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    assert not root.exists()
    assert _verdict(note)["outcome"] == "completed"


def test_a_busy_lock_reads_uncertain_and_is_released(hub, root, monkeypatch):
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    monkeypatch.setattr("harness.campus_file_readback._LOCK_WAIT_S", 0.01)
    with note["lock"]:
        out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out
    assert not note["lock"].locked()
    assert _verdict(note)["outcome"] == "completed"


def test_a_raise_with_the_folder_unchanged_is_failed_and_changed_is_uncertain(
    hub, root
):
    note = _note("campus_new_grid_code_draft", profile_id=PID)
    assert outcomes.project_raised(note)["outcome"] == "failed"
    G.new_draft(hub, PID)
    out = outcomes.project_raised(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "changed_before_error"


def test_a_raise_with_no_note_is_uncertain(hub):
    out = outcomes.project_raised(
        outcomes.note_write("campus_new_grid_code_draft", {"profile_id": PID})
    )
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


def test_a_raise_with_an_unreadable_folder_is_uncertain(hub, root, monkeypatch):
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    monkeypatch.setattr("harness.campus_file_readback._LOCK_WAIT_S", 0.01)
    with note["lock"]:
        out = outcomes.project_raised(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out


def test_a_tool_outside_the_set_gets_no_note_even_with_a_request_that_fits(hub):
    # An extract-shaped request: without the table refusing the tool, the
    # fall-through branch would build an expectation for it.
    args = {"project_id": "Chat Hub", "document_id": SHA, "profile_id": PID}
    note = R.note("campus_save_campus", args)
    assert note == {"tool": "campus_save_campus", "error": True}
    assert "want" in R.note("campus_extract_grid_code", args)


def test_at_most_five_extra_paths_are_named(hub, root):
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    for i in range(7):
        _put(root, f"drafts/s{i}.yaml", "a: 1\n")
    out = _verdict(note)
    assert out["outcome"] == "partial" and len(out["paths_extra"]) == 5, out
    assert out["paths_extra"] == sorted(out["paths_extra"])


def test_a_folder_that_cannot_be_listed_reads_uncertain_never_absent(
    hub, root, monkeypatch
):
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    root.mkdir(parents=True)

    def deny(path):
        raise PermissionError(13, "denied")

    monkeypatch.setattr("os.scandir", deny)
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out


def test_the_note_holds_hashes_not_text(hub, root):
    _put(root, f"{PID}.yaml", "secret: 1\n")
    note = _note("campus_delete_published_grid_code", profile_id=PID)
    assert note["before"][f"{PID}.yaml"] == hashlib.sha256(b"secret: 1\n").hexdigest()
    assert "secret" not in json.dumps(note["before"])


def test_a_publish_expects_the_normalised_dump_not_the_drafts_raw_bytes(hub, root):
    _draft_with(hub)
    raw = "# written by hand\n" + (root / f"drafts/{PID}.yaml").read_text()
    _put(root, f"drafts/{PID}.yaml", raw)
    dump = G._dump(yaml.safe_load(raw))
    assert raw != dump
    note = _note("campus_publish_grid_code", profile_id=PID)
    _put(root, f"{PID}.yaml", raw)  # a publish that copied the draft as it was
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [f"{PID}.yaml"]
    G.publish(hub, PID)  # the service writes the dump
    assert (root / f"{PID}.yaml").read_text() == dump
    assert _verdict(note)["outcome"] == "completed"
