# ruff: noqa: F811
"""A3.6 (AA 43e): put_library_item, import_urdb_tariff and attach_tariff are
read back from the Library store and the active commercial config. A
successful return whose store is not the one the request asks for is not
completed; the request is bound to its own (kind, name), so a look-alike never
stands in for it."""

import json
import logging
from datetime import UTC, datetime

import pytest

from harness import effect_map, library_item_readback as lr, outcomes
from services import chat_tools
from tests.test_chat_tools_library import ORACLES, TARIFF, _project

TOOLS = {"put_library_item", "import_urdb_tariff", "attach_tariff"}
DEFERRED = {
    "apply_library_reference",
    "apply_document_values",
    "apply_commercial_document_values",
    "set_finance_inputs",
    "set_weather_choice",
    "set_requirement",
    "put_stress_scenarios",
    "record_asset_health",
    "save_fmea_worksheet",
    "define_participants",
    "clear_audit_log",
    "clear_chat_history",
    "propose_memory",
}
OTHER = {**TARIFF, "id": "other-id", "name": "Other"}


def _got(v):
    return (v["outcome"], v["reason"])


def _put_args(name="nl", payload=None, meta=None, kind="tariff"):
    return {
        "kind": kind,
        "name": name,
        "payload": payload if payload is not None else TARIFF,
        **({"meta": meta} if meta is not None else {}),
    }


def _org():
    from services import library_acl

    with chat_tools._acting() as (db, user):
        return library_acl.org_of(db, user)


def _store(name="nl", payload=None, meta=None, kind="tariff"):
    """Another way of writing the Library: the store's own put, no tool."""
    from services.library import items as I

    with chat_tools._acting() as (db, user):
        return I.put_item(
            db,
            _org(),
            kind,
            name,
            payload if payload is not None else TARIFF,
            meta,
            created_by=user.id,
        )


def _row_path(name="nl", kind="tariff"):
    from services.library import items as I
    from services.storage_paths import library_file

    with chat_tools._acting() as (db, _user):
        row = I._latest_row(db, _org(), kind, name)
        return library_file(I._default_root(), _org(), row.path)


def _go(args, mutate=None, tool="put_library_item"):
    note = outcomes.note_write(tool, args)
    if mutate:
        mutate()
    else:
        getattr(chat_tools, tool)(**args)
    return outcomes.project_write(note)


@pytest.fixture
def lib(client, tmp_path, monkeypatch):
    """The Library files under a root of this test alone: the files are
    content-addressed, so a poisoned one would leak into the next test."""
    from services.library import items as I

    monkeypatch.setattr(I, "_default_root", lambda: tmp_path / "library")
    return client


# ── wiring ──────────────────────────────────────────────────────────────────


def test_the_library_item_tools_are_exactly_these_and_verified():
    assert outcomes.LIBRARY_ITEM_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool


def test_the_deferred_tools_stay_unverified():
    for tool in DEFERRED:
        assert effect_map.EFFECTS[tool] == "unverified", tool


# ── put_library_item ────────────────────────────────────────────────────────


def test_a_put_stored_as_requested_is_completed(lib):
    out = _go(_put_args(meta={"source": "pytest"}))
    assert _got(out) == ("completed", None), out


def test_a_put_that_stored_nothing_is_failed(lib):
    out = _go(_put_args(), mutate=lambda: None)
    assert _got(out) == ("failed", "not_stored"), out


def test_a_put_under_another_name_is_not_completed(lib):
    out = _go(_put_args("nl"), mutate=lambda: _store("nl2"))
    assert _got(out) == ("failed", "not_stored"), out


def test_a_put_holding_other_content_is_uncertain(lib):
    out = _go(_put_args(), mutate=lambda: _store("nl", OTHER))
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_other_content_that_was_already_there_reads_failed(lib):
    _store("nl", OTHER)
    out = _go(_put_args(), mutate=lambda: None)
    assert _got(out) == ("failed", "not_as_requested"), out


def test_a_row_of_the_same_name_in_another_kind_is_not_the_request(lib):
    # a contract named "nl" must not stand in for the tariff "nl"
    from db.models import LibraryItem

    note = outcomes.note_write("put_library_item", _put_args())
    prepared = lr._prepared("put_library_item", _put_args())[2]
    with chat_tools._acting() as (db, user):
        db.add(
            LibraryItem(
                org_id=_org(),
                kind="contract",
                name="nl",
                version=1,
                hash=prepared.digest,
                path="items/contract/nl.json",
                meta_json="{}",
                created_by=user.id,
                created_at=datetime.now(UTC),
            )
        )
        db.commit()
    out = outcomes.project_write(note)
    assert _got(out) == ("failed", "not_stored"), out


def test_a_new_row_with_other_meta_is_not_completed(lib):
    out = _go(
        _put_args(meta={"source": "pytest"}),
        mutate=lambda: _store("nl", TARIFF, {"source": "someone else"}),
    )
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_a_dedup_hit_with_another_meta_did_not_store_the_requested_meta(lib):
    _store("nl", TARIFF, {"source": "first"})
    out = _go(_put_args(meta={"source": "second"}))
    assert _got(out) == ("failed", "meta_not_stored"), out


def test_a_dedup_hit_with_the_same_meta_is_completed(lib):
    _store("nl", TARIFF, {"source": "first"})
    out = _go(_put_args(meta={"source": "first"}))
    assert _got(out) == ("completed", None), out


def test_a_new_version_must_be_above_the_one_before(lib):
    _store("nl", OTHER)
    note = outcomes.note_write("put_library_item", _put_args())
    chat_tools.put_library_item(**_put_args())
    note["before"]["tariff/nl"][0] = 99  # claims the row was already past v2
    out = outcomes.project_write(note)
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_a_put_that_also_wrote_another_item_is_partial(lib):
    def both():
        chat_tools.put_library_item(**_put_args())
        _store("stray", OTHER)

    out = _go(_put_args(), mutate=both)
    assert _got(out) == ("partial", "extra_edits"), out
    assert out["paths_extra"] == ["/library/tariff/stray"]


def test_at_most_five_extra_paths_are_named(lib):
    def many():
        chat_tools.put_library_item(**_put_args())
        for i in range(7):
            _store(f"s{i}", {**OTHER, "id": f"o{i}"})

    out = _go(_put_args(), mutate=many)
    assert len(out["paths_extra"]) == 5


def test_a_stored_file_that_became_a_directory_is_unreadable_not_absent(lib):
    def stored():
        chat_tools.put_library_item(**_put_args())
        path = _row_path()
        path.unlink()
        path.mkdir()

    out = _go(_put_args(), mutate=stored)
    assert _got(out) == ("uncertain", "stored_unreadable"), out


def test_a_stored_file_that_no_longer_hashes_is_unreadable(lib):
    def stored():
        chat_tools.put_library_item(**_put_args())
        _row_path().write_bytes(b"{}")

    out = _go(_put_args(), mutate=stored)
    assert _got(out) == ("uncertain", "stored_unreadable"), out


def test_a_stored_file_that_is_missing_is_unreadable(lib):
    def stored():
        chat_tools.put_library_item(**_put_args())
        _row_path().unlink()

    out = _go(_put_args(), mutate=stored)
    assert _got(out) == ("uncertain", "stored_unreadable"), out


def test_a_poisoned_unrelated_item_changes_no_verdict(lib):
    _store("poison", OTHER)
    path = _row_path("poison")
    path.unlink()
    path.mkdir()  # a directory where its file is expected
    out = _go(_put_args())
    assert _got(out) == ("completed", None), out


def test_a_vanished_own_row_is_not_failure(lib):
    _store("nl", OTHER)
    note = outcomes.note_write("put_library_item", _put_args())
    from sqlalchemy import delete

    from db.models import LibraryItem

    with chat_tools._acting() as (db, _user):
        db.execute(delete(LibraryItem).where(LibraryItem.name == "nl"))
        db.commit()
    assert _got(outcomes.project_write(note)) == ("uncertain", "not_as_requested")


def test_the_row_vanishing_between_listing_and_file_check_is_absent(lib, monkeypatch):
    from services.library import items as I
    from services.library.series_store import LibraryRefNotFound

    chat_tools.put_library_item(**_put_args())

    def gone(*a, **k):
        raise LibraryRefNotFound("gone")

    monkeypatch.setattr(I, "payload_bytes", gone)
    with chat_tools._acting() as (db, _user):
        assert lr._own(db, _org(), "tariff", "nl") == {"state": "absent"}


@pytest.mark.parametrize(
    "args",
    [
        _put_args(kind="gadget"),
        _put_args(name="a/b"),
        _put_args(name=7),
        _put_args(payload={"bogus": 1}),
        _put_args(meta={"scope": "common"}),
        _put_args(name="x", payload={**TARIFF, "jurisdiction": "Mars"}),
    ],
    ids=["kind", "slash", "name_type", "payload", "meta", "currency"],
)
def test_a_refused_request_that_stored_nothing_is_failed(lib, args):
    note = outcomes.note_write("put_library_item", args)
    assert note.get("refused") is True, note
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_shipped_common_name_is_refused(lib):
    from services.library import common

    name = common.names("tariff")[0]
    note = outcomes.note_write("put_library_item", _put_args(name))
    assert note.get("refused") is True
    assert _got(outcomes.project_write(note))[0] == "failed"


def test_a_refused_request_beside_a_changed_store_is_uncertain(lib):
    note = outcomes.note_write("put_library_item", _put_args(kind="gadget"))
    _store("stray", OTHER)
    assert _got(outcomes.project_write(note)) == ("uncertain", "not_as_requested")


def test_a_user_without_an_organization_is_refused(lib, monkeypatch):
    monkeypatch.setattr(lr, "_library_org", lambda db, user: None)
    note = outcomes.note_write("put_library_item", _put_args())
    assert note == {"tool": "put_library_item", "refused": True, "org": None}
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_a_user_who_changed_organization_reads_uncertain(lib, monkeypatch):
    note = outcomes.note_write("put_library_item", _put_args())
    import uuid

    other = uuid.uuid4()  # a real organization id that is not the noted one
    monkeypatch.setattr(lr, "_library_org", lambda db, user: other)
    assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")


def test_a_put_that_raised_before_storing_is_failed(lib):
    note = outcomes.note_write("put_library_item", _put_args())
    assert outcomes.project_raised(note)["outcome"] == "failed"
    chat_tools.put_library_item(**_put_args())
    out = outcomes.project_raised(note)
    assert _got(out) == ("uncertain", "changed_before_error")


def test_an_unrelated_change_does_not_make_a_raised_call_uncertain(lib):
    note = outcomes.note_write("put_library_item", _put_args())
    _store("stray", OTHER)
    assert outcomes.project_raised(note) == {
        "version": outcomes.VERSION,
        "outcome": "failed",
        "reason": None,
    }


def test_a_raised_call_with_no_note_reads_uncertain(lib):
    assert _got(lr.project_raised({"tool": "put_library_item", "error": True})) == (
        "uncertain",
        "no_submission",
    )


def test_a_raised_call_with_an_unreadable_store_reads_uncertain(lib, monkeypatch):
    note = outcomes.note_write("put_library_item", _put_args())
    monkeypatch.setattr(lr, "_items", _boom)
    assert _got(lr.project_raised(note)) == ("uncertain", "readback_failed")


# ── the catch-alls ──────────────────────────────────────────────────────────


def _boom(*a, **k):
    raise RuntimeError("boom")


def _one_warning(caplog, text):
    recs = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(recs) == 1, [r.getMessage() for r in recs]
    assert text in recs[0].getMessage()
    assert recs[0].exc_info is not None


def test_a_note_that_cannot_be_taken_reads_uncertain_and_logs_once(
    lib, monkeypatch, caplog
):
    monkeypatch.setattr(lr, "_prepared", _boom)
    with caplog.at_level(logging.WARNING):
        note = outcomes.note_write("put_library_item", _put_args())
    assert note == {"tool": "put_library_item", "error": True}
    _one_warning(caplog, "no note for put_library_item")
    assert _got(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_read_that_fails_reads_uncertain_and_logs_once(lib, monkeypatch, caplog):
    note = outcomes.note_write("put_library_item", _put_args())
    monkeypatch.setattr(lr, "_items", _boom)
    with caplog.at_level(logging.WARNING):
        out = lr.project(note)
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "library item read-back failed")


def test_a_classify_that_fails_reads_uncertain_and_logs_once(lib, caplog):
    note = outcomes.note_write("put_library_item", _put_args())
    with caplog.at_level(logging.WARNING):
        out = lr.classify(note, {"after": {}, "own": {"state": "ok"}})
    assert _got(out) == ("uncertain", "readback_failed")
    _one_warning(caplog, "classify failed")


def test_a_note_without_a_note_and_a_read_without_a_dict_are_uncertain():
    assert _got(lr.classify(None, {"after": {}})) == ("uncertain", "no_submission")
    note = {"tool": "put_library_item", "org": "x"}
    assert _got(lr.classify(note, None)) == ("uncertain", "readback_failed")
    assert _got(lr.classify(note, {"error": "x"})) == ("uncertain", "readback_failed")
    assert lr.read(None) == {"error": "no_note"}
    assert lr.read({"error": True}) == {"error": "no_note"}


# ── import_urdb_tariff ──────────────────────────────────────────────────────


@pytest.fixture
def urdb(lib, install_network, tmp_projects_dir):
    from services import upload_service

    _project(install_network, tmp_projects_dir)
    scenario = (ORACLES / "r1_leap_year.reopt.json").read_bytes()
    meta = upload_service.add_upload("P", scenario, "leap.json", "application/json")
    return {"file_id": meta.file_id, "name": "r1", "valid_from": "2023-01-01"}


def test_an_urdb_import_stored_as_derived_is_completed(urdb):
    out = _go(urdb, tool="import_urdb_tariff")
    assert _got(out) == ("completed", None), out


def test_an_urdb_import_that_stored_nothing_is_failed(urdb):
    out = _go(urdb, mutate=lambda: None, tool="import_urdb_tariff")
    assert _got(out) == ("failed", "not_stored"), out


def test_an_urdb_import_holding_another_tariff_is_not_completed(urdb):
    out = _go(urdb, mutate=lambda: _store("r1", OTHER), tool="import_urdb_tariff")
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_an_urdb_import_under_another_name_is_not_completed(urdb):
    def other():
        chat_tools.import_urdb_tariff(**{**urdb, "name": "r9"})

    out = _go(urdb, mutate=other, tool="import_urdb_tariff")
    assert _got(out) == ("failed", "not_stored"), out
    assert out.get("outcome") != "completed"


def test_an_urdb_import_with_other_meta_is_not_completed(urdb):
    from services.library import items as I

    prepared = lr._prepared("import_urdb_tariff", urdb)[2]
    # the same tariff stored by hand carries the default "user" meta
    payload = json.loads(prepared.data)

    out = _go(urdb, mutate=lambda: _store("r1", payload), tool="import_urdb_tariff")
    assert I.prepare_item("tariff", "r1", payload).digest == prepared.digest
    assert _got(out) == ("uncertain", "not_as_requested"), out


@pytest.mark.parametrize(
    "mut",
    [
        {"file_id": "nope"},
        {"name": 5},
        {"valid_from": "not a date"},
    ],
    ids=["upload", "name", "date"],
)
def test_an_urdb_import_that_is_refused_stored_nothing(urdb, mut):
    args = {**urdb, **mut}
    note = outcomes.note_write("import_urdb_tariff", args)
    assert note.get("refused") is True, note
    assert _got(outcomes.project_write(note))[0] == "failed"


def test_an_urdb_rate_with_a_refused_field_is_refused(urdb):
    from services import upload_service

    rate = json.loads((ORACLES / "r2_tiered_tou_demand.urdb.json").read_text())
    bad = upload_service.add_upload(
        "P",
        json.dumps({"items": [{**rate, "mincharge": 5}]}).encode(),
        "openei.json",
        "application/json",
    )
    args = {"file_id": bad.file_id, "name": "r2", "valid_from": "2017-01-01"}
    note = outcomes.note_write("import_urdb_tariff", args)
    assert note.get("refused") is True


# ── attach_tariff ───────────────────────────────────────────────────────────


@pytest.fixture
def attach(lib, install_network, tmp_projects_dir):
    ref = _store("nl", TARIFF)
    _project(install_network, tmp_projects_dir)
    chat_tools.DISPATCHERS["update_solver_config"](
        partial={"commercial": {"poc_link": "import", "timezone": "Europe/Berlin"}}
    )
    return ref


def _attached(args, mutate=None):
    return _go(args, mutate=mutate, tool="attach_tariff")


def test_an_attach_read_back_is_completed_and_process_local(attach):
    out = _attached({"name": "nl"})
    assert _got(out) == ("completed", None), out
    assert out["check"] == "process_local"


def test_an_attach_that_changed_nothing_is_failed(attach):
    out = _attached({"name": "nl"}, mutate=lambda: None)
    assert _got(out) == ("failed", "not_as_requested"), out
    assert out["check"] == "process_local"


def test_an_attach_of_the_state_it_already_had_is_completed(attach):
    chat_tools.attach_tariff("nl")
    assert _got(_attached({"name": "nl"})) == ("completed", None)


def test_an_attach_to_another_version_is_not_completed(attach):
    from services import chat_tools as ct

    v2 = _store("nl", OTHER)  # nl is now version 2: the request means version 1
    assert v2.version == 2

    def other():
        ct.attach_tariff("nl", version=2)

    out = _attached({"name": "nl", "version": 1}, mutate=other)
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_an_attach_to_another_name_is_not_completed(attach):
    _store("other", OTHER)
    out = _attached({"name": "nl"}, mutate=lambda: chat_tools.attach_tariff("other"))
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_an_attach_whose_inline_copy_is_another_tariff_is_not_completed(attach):
    from routers import simulation

    def swapped():
        chat_tools.attach_tariff("nl")
        cfg = simulation._state["solver_config"]
        cfg.commercial["import_tariff"] = {
            **cfg.commercial["import_tariff"],
            "name": "x",
            "items": [],
        }

    out = _attached({"name": "nl"}, mutate=swapped)
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_an_attach_with_no_inline_copy_is_not_completed(attach):
    from routers import simulation

    def dropped():
        chat_tools.attach_tariff("nl")
        simulation._state["solver_config"].commercial.pop("import_tariff")

    assert _got(_attached({"name": "nl"}, mutate=dropped))[0] == "uncertain"


def test_an_attach_that_is_refused_stored_nothing(attach):
    note = outcomes.note_write("attach_tariff", {"name": "missing"})
    assert note["refused"] is True
    out = outcomes.project_write(note)
    assert (
        _got(out) == ("failed", "not_as_requested") and out["check"] == "process_local"
    )
    assert outcomes.note_write("attach_tariff", {"name": 7})["refused"] is True


def test_an_attach_over_an_inline_tariff_needs_the_replace_flag(attach):
    chat_tools.DISPATCHERS["update_solver_config"](
        partial={
            "commercial": {
                "poc_link": "import",
                "import_tariff": {**TARIFF, "id": "inline"},
            }
        }
    )
    assert outcomes.note_write("attach_tariff", {"name": "nl"})["refused"] is True
    note = outcomes.note_write("attach_tariff", {"name": "nl", "replace_inline": True})
    assert not note.get("refused")


def test_a_refused_attach_beside_a_changed_config_is_uncertain(attach):
    note = outcomes.note_write("attach_tariff", {"name": "missing"})
    chat_tools.attach_tariff("nl")
    assert _got(outcomes.project_write(note)) == ("uncertain", "not_as_requested")


def test_a_config_that_is_gone_reads_uncertain(attach, monkeypatch):
    note = outcomes.note_write("attach_tariff", {"name": "nl"})
    chat_tools.attach_tariff("nl")
    monkeypatch.setattr(lr, "_commercial", lambda: {"state": "gone"})
    out = outcomes.project_write(note)
    assert _got(out) == ("uncertain", "process_state_gone") and out["check"]


def test_a_config_that_was_gone_before_reads_uncertain(attach):
    note = outcomes.note_write("attach_tariff", {"name": "nl"})
    note["before"] = {"state": "gone"}
    chat_tools.attach_tariff("nl")
    assert _got(outcomes.project_write(note)) == ("uncertain", "process_state_gone")


def test_the_commercial_reader_states(attach, monkeypatch):
    from types import SimpleNamespace

    from routers import simulation

    chat_tools.attach_tariff("nl")
    assert lr._commercial()["ref"]["id"] == "nl"
    state = simulation._state
    for value, want in (
        (
            SimpleNamespace(commercial=None),
            {"state": "ok", "ref": None, "digest": None},
        ),
        (SimpleNamespace(commercial=[1]), {"state": "gone"}),
        (None, {"state": "gone"}),
        (
            SimpleNamespace(commercial={"import_tariff": {"bogus": 1}}),
            {"state": "ok", "ref": None, "digest": None},
        ),
    ):
        monkeypatch.setitem(state, "solver_config", value)
        assert lr._commercial() == want


def test_an_attach_that_raised_reads_failed_or_uncertain(attach):
    note = outcomes.note_write("attach_tariff", {"name": "nl"})
    out = outcomes.project_raised(note)
    assert (out["outcome"], out["check"]) == ("failed", "process_local")
    chat_tools.attach_tariff("nl")
    out = outcomes.project_raised(note)
    assert _got(out) == ("uncertain", "changed_before_error")
    assert out["check"] == "process_local"


def test_an_attach_read_that_fails_reads_uncertain_and_logs_once(
    attach, monkeypatch, caplog
):
    note = outcomes.note_write("attach_tariff", {"name": "nl"})
    monkeypatch.setattr(lr, "_commercial", _boom)
    with caplog.at_level(logging.WARNING):
        out = lr.project(note)
    assert _got(out) == ("uncertain", "readback_failed") and out["check"]
    _one_warning(caplog, "library item read-back failed")


def test_an_attach_note_that_fails_reads_uncertain_and_logs_once(
    attach, monkeypatch, caplog
):
    monkeypatch.setattr(chat_tools, "_attach_tariff_plan", _boom)
    with caplog.at_level(logging.WARNING):
        note = outcomes.note_write("attach_tariff", {"name": "nl"})
    assert note == {"tool": "attach_tariff", "error": True}
    _one_warning(caplog, "no note for attach_tariff")
    out = outcomes.project_write(note)
    assert _got(out) == ("uncertain", "no_submission") and out["check"]


def test_a_new_row_at_the_version_it_was_must_move_up(lib):
    _store("nl", TARIFF)
    note = outcomes.note_write("put_library_item", _put_args())
    note["before"]["tariff/nl"] = [1, "0" * 64]  # a row that changed but kept v1
    out = outcomes.project_write(note)
    assert _got(out) == ("uncertain", "not_as_requested"), out


def test_a_ref_whose_version_is_a_bool_is_not_the_request(attach):
    from routers import simulation

    def typed():
        chat_tools.attach_tariff("nl")
        simulation._state["solver_config"].commercial["import_tariff_ref"][
            "version"
        ] = True

    assert _got(_attached({"name": "nl"}, mutate=typed))[0] == "uncertain"


def test_the_latest_version_of_a_row_is_the_one_compared(lib):
    _store("nl", OTHER)  # v1
    note = outcomes.note_write("put_library_item", _put_args(meta={"source": "want"}))
    assert note["before"]["tariff/nl"][0] == 1
    _store("nl", TARIFF, {"source": "other"})  # v2, the wrong meta
    out = outcomes.project_write(note)
    assert _got(out) == ("uncertain", "not_as_requested"), out
