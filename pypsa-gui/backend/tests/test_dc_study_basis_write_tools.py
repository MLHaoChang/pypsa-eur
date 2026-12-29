"""DC study chain 38 (PR B): the study basis's write tools.

``set_study_criterion``, ``reset_study_criterion`` and ``set_study_boundary``
driven through the real turn loop's dispatch (the card, the user's decision,
the handler, the receipt), on a data-centre project with viewer and editor
members (GK B (95) B1–B6).
"""

from __future__ import annotations

import inspect
import json
import pathlib
import shutil

import pytest

from harness import confirm, edit_card
from services import chat_service, chat_tools, harness_locks, study_chain
from services.study_chain import basis as B
from services.study_chain import chat_scope
from tests import test_viewer_role_gate as gate

as_user = gate.as_user
baseline = gate.baseline
helpers_state = gate.helpers_state
world = gate.world

TOOLS = ("set_study_criterion", "reset_study_criterion", "set_study_boundary")
TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "project_templates"


@pytest.fixture(autouse=True)
def unspilled(monkeypatch):
    """The model-facing spill of a long result is lifted so the whole result,
    with its receipt, is read here; the dispatch path is otherwise the real one."""
    from harness import spill

    from harness import loop

    monkeypatch.setattr(
        spill, "shape_for_model", lambda session, tool, tid, result: result
    )
    monkeypatch.setattr(loop, "_truncate_result", lambda result, *a, **k: result)
    monkeypatch.setattr(loop, "frame_result", lambda tool, result: result)


@pytest.fixture
def dc(world):
    for f in ("eh_template.json", "solver_config.json"):
        shutil.copy(TEMPLATES / "eh_datacenter" / f, world["path"] / f)
    return world


def _meta(world) -> bytes:
    p = world["path"] / "metadata.json"
    return p.read_bytes() if p.exists() else b""


def _stored(world) -> dict:
    return study_chain.study_basis(world["path"])["basis"]


def _run(world, tool, args, user=None, decision="approve", before_decision=None):
    """(error, cards, result) of one call through the loop's dispatch."""
    from services.pypsa_service import PyPSAService

    session = chat_service.ChatSession()
    chat_tools.set_chat_session(session)
    chat_tools.set_acting_user(user or world["editor"])
    binding = PyPSAService.bind_request_context(world["ctx"])
    frames, collector, cards = [], [], []
    try:
        gen = chat_service._dispatch_real_tool_call(
            session, {"id": "tu-1", "name": tool, "input": args}, collector
        )
        for event, data in gen:
            frames.append((event, data))
            if event == "tool_pending_confirmation":
                cards.append(data)
                if before_decision:
                    before_decision()
                session.record_decision(data["confirmation_token"], decision)
    finally:
        PyPSAService.reset_request_context(binding)
        chat_tools.set_chat_session(None)
    errors = [d for e, d in frames if e == "tool_error"]
    results = [d for e, d in frames if e == "tool_result"]
    result = None
    if results and not errors:
        result = results[-1].get("result", results[-1])
        result = json.loads(result) if isinstance(result, str) else result
    return (errors[0] if errors else None), cards, result


def _ok(world, tool, args, **kw):
    err, cards, result = _run(world, tool, args, **kw)
    assert err is None, err
    assert len(cards) == 1, "a card every time"
    return cards[0]["edit_card"], result


def _refused(world, tool, args, **kw):
    before = _meta(world)
    err, _, _ = _run(world, tool, args, **kw)
    assert err is not None, "expected a refusal"
    assert _meta(world) == before, "a refusal stored something"
    return err


THD = {"cid": "thd", "value": 2.0, "note": "the DSO's letter"}
BOUNDARY = {
    "poc": {"bus": "POC", "link": None},
    "assets_in": ["campus"],
    "assets_out": ["the public network"],
    "grid_role": "grid_connected",
    "note": "agreed at kick-off",
}


# --- schema, tier and card membership (B2, B5) -------------------------------


def test_the_schema_copies_are_their_sources():
    from harness.catalogue_tools import study_chain_basis as S

    assert S.CRITERION_ENUM == chat_scope.writable_criteria()
    (tool,) = [t for t in S.TOOLS if t["name"] == "reset_study_criterion"]
    assert (
        ", ".join(chat_scope.writable_criteria())
        in tool["input_schema"]["properties"]["cid"]["description"]
    )
    assert S.GRID_ROLE_ENUM == list(B.GRID_ROLES)
    assert set(chat_scope.SETTINGS_ACTIONS) == set(B.SETTINGS_CRITERIA.values())


@pytest.mark.parametrize("tool", TOOLS)
def test_each_is_a_write_carded_every_time(tool):
    from harness import catalogue
    from services.chat_dispatchers import study_chain_basis as D

    assert catalogue.safety_tier_for(tool) == "write"
    assert tool in confirm.ALWAYS_CARD_TOOLS
    assert tool in edit_card.SETTINGS_EDITS and tool in edit_card.ADAPTERS
    assert inspect.unwrap(chat_tools.DISPATCHERS[tool]) is D.DISPATCHERS[tool]
    (schema,) = [t for t in catalogue.TOOLS if t["name"] == tool]
    params = inspect.signature(chat_tools.DISPATCHERS[tool]).parameters
    assert set(params) == set(schema["input_schema"]["properties"])


def test_the_value_schema_offers_the_shapes_the_basis_takes():
    from harness.catalogue_tools import study_chain_basis as S

    (tool,) = [t for t in S.TOOLS if t["name"] == "set_study_criterion"]
    value = tool["input_schema"]["properties"]["value"]
    assert value["type"] == ["number", "array"] and value["minimum"] == 0
    assert (value["minItems"], value["maxItems"]) == (2, 2)
    assert {B.CRITERIA[c]["min"] for c in S.CRITERION_ENUM} == {0.0}
    assert tool["input_schema"]["properties"]["note"]["minLength"] == 1


# --- the write, its card and its receipt (B3, B4) ---------------------------


def test_an_override_is_carded_written_and_read_back(dc):
    old = _stored(dc)["criteria"]["thd"]
    card, result = _ok(dc, "set_study_criterion", THD)
    rows = {r["field"]: r for r in card["rows"]}
    value = rows["basis:thd:value"]
    assert value["label"] == B.CRITERIA["thd"]["label"]
    assert rows["basis:thd:note"]["label"].endswith(" · Why")
    assert value["unit"] == "%"
    assert value["old"] == old["value"] and value["new"] == 2.0
    assert rows["basis:thd:note"]["new"] == "the DSO's letter"
    # A part that does not change is no row (UX 47).
    assert ("basis:thd:source" in rows) == (old["source"] != B.USER_CHOICE)
    assert card["binding"]["stored_basis"]
    assert result["_edit_receipt"]["outcome"] == "verified"
    stored = _stored(dc)["criteria"]["thd"]
    assert (stored["value"], stored["note"], stored["source"]) == (
        2.0,
        "the DSO's letter",
        B.USER_CHOICE,
    )


def test_the_card_shows_only_the_parts_that_change(dc):
    _ok(dc, "set_study_criterion", THD)
    card, _ = _ok(dc, "set_study_criterion", {**THD, "value": 2.5})
    assert [r["field"] for r in card["rows"]] == ["basis:thd:value"]


def test_criterion_labels_are_unique_so_they_stand_in_for_the_id():
    labels = [B.CRITERIA[c]["label"] for c in chat_scope.writable_criteria()]
    assert len(set(labels)) == len(labels)


def test_a_reset_puts_the_template_default_back(dc):
    default = _stored(dc)["criteria"]["thd"]
    _ok(dc, "set_study_criterion", THD)
    card, result = _ok(dc, "reset_study_criterion", {"cid": "thd"})
    assert {r["field"]: r["new"] for r in card["rows"]}["basis:thd:value"] == default[
        "value"
    ]
    assert result["_edit_receipt"]["outcome"] == "verified"
    assert _stored(dc)["criteria"]["thd"] == default


def test_the_boundary_card_shows_each_field(dc):
    from harness import study_basis_card as cards

    before = _stored(dc)["boundary"]
    card, result = _ok(dc, "set_study_boundary", BOUNDARY)
    rows = {r["field"]: r for r in card["rows"]}
    assert set(rows) == {
        "boundary:poc",
        "boundary:assets_in",
        "boundary:assets_out",
        "boundary:grid_role",
        "boundary:note",
    }
    assert all(r["label"].startswith("System boundary · ") for r in rows.values())
    assert rows["boundary:assets_in"]["new"] == "campus"
    assert rows["boundary:poc"]["new"] == "bus POC"
    # The previous values are the stored boundary's, not blanks.
    assert rows["boundary:poc"]["old"] == cards._names(before["poc"]) != "not set"
    assert rows["boundary:assets_in"]["old"] == cards._names(before["assets_in"])
    assert rows["boundary:grid_role"]["new"] == "Grid-connected"
    assert result["_edit_receipt"]["outcome"] == "verified"
    stored = _stored(dc)["boundary"]
    assert stored["assets_in"] == ["campus"] and stored["note"] == "agreed at kick-off"


def test_the_same_value_and_note_again_is_refused_not_completed(dc):
    _ok(dc, "set_study_criterion", THD)
    err = _refused(dc, "set_study_criterion", THD)
    assert err["error_kind"] == "empty_edit"


def test_a_reset_at_the_default_is_refused(dc):
    assert (
        _refused(dc, "reset_study_criterion", {"cid": "thd"})["error_kind"]
        == "empty_edit"
    )


def test_no_write_reads_back_not_completed(dc, monkeypatch):
    """The handler answers as if it wrote, but the store keeps the old value:
    the receipt reads the store, so the call is not verified."""
    monkeypatch.setattr(
        study_chain,
        "override_criterion",
        lambda d, *a, **k: study_chain.study_basis(d)["basis"],
    )
    _, result = _ok(dc, "set_study_criterion", THD)
    assert result["_edit_receipt"]["outcome"] != "verified"


@pytest.mark.parametrize("keeps", ["value", "note"])
def test_a_store_that_keeps_one_part_reads_not_completed(dc, monkeypatch, keeps):
    """The store takes one requested part but keeps the other: each part of
    the read-back is compared on its own (B4)."""
    old = _stored(dc)["criteria"]["thd"]
    real = study_chain.override_criterion

    def half(d, cid, value, note):
        if keeps == "value":
            return real(d, cid, old["value"], note)
        return real(d, cid, value, old.get("note") or "kept note")

    monkeypatch.setattr(study_chain, "override_criterion", half)
    _, result = _ok(dc, "set_study_criterion", THD)
    assert result["_edit_receipt"]["outcome"] != "verified"


@pytest.mark.parametrize(
    "tool,args,fn",
    [
        ("set_study_criterion", THD, "override_criterion"),
        ("set_study_boundary", BOUNDARY, "set_boundary"),
    ],
)
def test_a_store_unreadable_at_read_back_reads_uncertain(
    dc, monkeypatch, tool, args, fn
):
    from harness import study_basis_card as card

    real = getattr(study_chain, fn)

    def write_then_break(d, *a, **k):
        out = real(d, *a, **k)
        meta = dc["path"] / "metadata.json"
        stored = json.loads(meta.read_text())
        stored[study_chain.META_KEY] = {"schema_version": 1, "basis": "garbage"}
        meta.write_text(json.dumps(stored))
        return out

    monkeypatch.setattr(study_chain, fn, write_then_break)
    _, result = _ok(dc, tool, args)
    receipt = result["_edit_receipt"]
    assert receipt["outcome"] == "uncertain"
    assert {r["readback"] for r in receipt["rows"]} == {card.UNREADABLE}


def test_a_basis_that_moved_after_the_card_is_stale(dc):
    def move():
        study_chain.override_criterion(dc["path"], "thd", 3.0, "someone else")

    err, cards, _ = _run(dc, "set_study_criterion", THD, before_decision=move)
    assert cards and err is not None
    assert err["error_kind"] == "edit_preview_stale"
    assert _stored(dc)["criteria"]["thd"]["value"] == 3.0


def test_a_change_elsewhere_in_the_basis_is_stale_too(dc):
    """The card binds the whole stored basis it previewed against (B3)."""

    def move():
        study_chain.override_criterion(dc["path"], "pst", 0.9, "someone else")

    err, _, _ = _run(dc, "set_study_criterion", THD, before_decision=move)
    assert err["error_kind"] == "edit_preview_stale"
    assert _stored(dc)["criteria"]["thd"]["value"] != 2.0


# --- gates (B1, B2) ----------------------------------------------------------


@pytest.mark.parametrize(
    "tool,args",
    [
        ("set_study_criterion", THD),
        ("set_study_boundary", BOUNDARY),
    ],
)
def test_a_viewer_is_refused_where_an_editor_writes(dc, tool, args):
    err = _refused(dc, tool, args, user=dc["viewer"])
    assert err["error_kind"] == "project_view_only"
    _ok(dc, tool, args)


def test_a_viewer_reset_is_refused(dc):
    _ok(dc, "set_study_criterion", THD)
    err = _refused(dc, "reset_study_criterion", {"cid": "thd"}, user=dc["viewer"])
    assert err["error_kind"] == "project_view_only"


def test_the_role_gate_runs_before_the_criterion_refusal(dc):
    bad = {"cid": "no_such_criterion", "value": 1.0, "note": "n"}
    assert _refused(dc, "set_study_criterion", bad)["error_kind"] == (
        "unknown_study_criterion"
    )
    err = _refused(dc, "set_study_criterion", bad, user=dc["viewer"])
    assert err["error_kind"] == "project_view_only"


LOCKED_CALLS = [
    ("set_study_criterion", {**THD, "value": 2.5}),
    ("set_study_boundary", BOUNDARY),
    ("reset_study_criterion", {"cid": "thd"}),
]


@pytest.mark.parametrize("tool,args", LOCKED_CALLS)
def test_another_users_lock_is_refused(dc, as_user, tool, args):
    _ok(dc, "set_study_criterion", THD)
    other = gate._member(dc["session_local"], gate._org_of(dc))
    gate._grant(dc["session_local"], dc["project"], other, "editor", by=dc["editor"])
    held = as_user(other).post(f"/api/projects/{dc['project']}/lock")
    assert held.status_code in (200, 201), held.text
    err = _refused(dc, tool, args)
    assert err["error_kind"] == "project_locked"


@pytest.mark.parametrize("tool,args", LOCKED_CALLS)
def test_a_lock_taken_after_the_card_refuses_the_apply(dc, as_user, tool, args):
    """The card's preview saw no lock; another user takes it before the apply.
    Only the write gate stands between the apply and the store (GK B (96))."""
    _ok(dc, "set_study_criterion", THD)
    other = gate._member(dc["session_local"], gate._org_of(dc))
    gate._grant(dc["session_local"], dc["project"], other, "editor", by=dc["editor"])
    before = _meta(dc)

    def take_lock():
        held = as_user(other).post(f"/api/projects/{dc['project']}/lock")
        assert held.status_code in (200, 201), held.text

    err, cards, _ = _run(dc, tool, args, before_decision=take_lock)
    assert cards, "the preview, before the lock, shows its card"
    assert err is not None and err["error_kind"] == "project_locked"
    assert _meta(dc) == before


@pytest.mark.parametrize("tool,args", LOCKED_CALLS)
def test_a_lock_taken_after_the_last_card_check_refuses_the_write(
    dc, as_user, monkeypatch, tool, args
):
    """The apply re-checks the card (preview, foreign lock, digest) and the
    chat dispatch checks the lock; a lock taken after those, as the dispatcher
    reaches its write, meets only the route's write gate, which refuses."""
    _ok(dc, "set_study_criterion", THD)
    other = gate._member(dc["session_local"], gate._org_of(dc))
    gate._grant(dc["session_local"], dc["project"], other, "editor", by=dc["editor"])
    before = _meta(dc)
    import sys

    real = chat_scope.chain_project

    def lock_at_the_write(*a, **k):
        if sys._getframe(1).f_code.co_name == "basis_write":
            held = as_user(other).post(f"/api/projects/{dc['project']}/lock")
            assert held.status_code in (200, 201), held.text
        return real(*a, **k)

    monkeypatch.setattr(chat_scope, "chain_project", lock_at_the_write)
    err, cards, _ = _run(dc, tool, args)
    assert cards
    assert err is not None and err["error_kind"] == "project_locked"
    assert _meta(dc) == before


@pytest.mark.parametrize("tool,args", LOCKED_CALLS)
def test_a_harness_runs_lock_is_refused(dc, tool, args):
    from services.study_chain.chat_scope import chain_project

    chat_tools.set_acting_user(dc["editor"])
    from services.pypsa_service import PyPSAService

    binding = PyPSAService.bind_request_context(dc["ctx"])
    try:
        project_uuid = chain_project().uuid
    finally:
        PyPSAService.reset_request_context(binding)
    _ok(dc, "set_study_criterion", THD)
    harness_locks.hold(project_uuid, "another-run")
    try:
        err = _refused(dc, tool, args)
    finally:
        harness_locks.release(project_uuid, "another-run")
    assert err["error_kind"] == "project_locked"


def test_require_writable_runs_on_the_project_named(dc, monkeypatch):
    from services import project_write_gate

    seen = []
    real = project_write_gate.require_writable

    def spy(db, user, project, *a, **k):
        # An authorized project has `uuid`, a database row `id`.
        seen.append(str(getattr(project, "uuid", None) or project.id))
        return real(db, user, project, *a, **k)

    monkeypatch.setattr(project_write_gate, "require_writable", spy)
    _ok(dc, "set_study_criterion", THD)
    from services.pypsa_service import PyPSAService
    from services.study_chain.chat_scope import chain_project

    binding = PyPSAService.bind_request_context(dc["ctx"])
    try:
        named = chain_project().uuid
    finally:
        PyPSAService.reset_request_context(binding)
    assert seen and all(u == named for u in seen)


# --- refusals name real actions (B6) -----------------------------------------


@pytest.mark.parametrize("cid", sorted(B.SETTINGS_CRITERIA))
def test_a_settings_criterion_names_the_tool_that_sets_it(dc, cid):
    err = _refused(dc, "set_study_criterion", {"cid": cid, "value": 1.0, "note": "x"})
    assert err["error_kind"] == "criterion_set_in_settings"
    assert chat_scope.SETTINGS_ACTIONS[B.SETTINGS_CRITERIA[cid]] in err["message"]
    assert (
        f"({cid}) is set in {B.SETTINGS_CRITERIA[cid]}, not in the study basis: set it in "
        in (err["message"])
    )
    assert {
        "the goal": "set it in the reliability goal with update_solver_config.",
        "the finance settings": "set it in the finance settings with set_finance_inputs.",
    }[B.SETTINGS_CRITERIA[cid]] in err["message"]
    err = _refused(dc, "reset_study_criterion", {"cid": cid})
    assert err["error_kind"] == "criterion_set_in_settings"


def test_the_goal_and_finance_actions_are_real_tools():
    from harness import catalogue

    names = {t["name"] for t in catalogue.TOOLS}
    assert "update_solver_config" in names and "set_finance_inputs" in names


def test_an_unknown_criterion_lists_the_ones_the_basis_holds(dc):
    err = _refused(
        dc, "set_study_criterion", {"cid": "nope", "value": 1.0, "note": "x"}
    )
    assert err["error_kind"] == "unknown_study_criterion"
    import re

    listed = re.search(r"the study basis holds ([a-z_, ]+)\.", err["message"]).group(1)
    # A literal, not a mirror of the source (GK B (96)): the six criteria the
    # study basis holds, availability, CO2, CFE and the cost basis left out.
    assert listed.split(", ") == [
        "poc_ramp",
        "thd",
        "pst",
        "unbalance",
        "frequency_band",
        "voltage_band",
    ]


def test_a_project_of_another_template_is_not_refused(dc):
    (dc["path"] / "eh_template.json").write_text(json.dumps({"id": "eh_site"}))
    err, cards, _ = _run(dc, "set_study_boundary", BOUNDARY)
    assert err is None and cards  # written, after its confirmation card


@pytest.mark.parametrize(
    "args",
    [
        {"cid": "thd", "value": 150.0, "note": "x"},
        {"cid": "voltage_band", "value": 1.0, "note": "x"},
    ],
)
def test_a_value_the_basis_refuses_is_typed(dc, args):
    assert (
        _refused(dc, "set_study_criterion", args)["error_kind"] == "invalid_study_basis"
    )


@pytest.mark.parametrize(
    "tool,args",
    [
        ("set_study_criterion", {**THD, "note": ""}),
        ("set_study_criterion", {**THD, "value": -1.0}),
        ("set_study_boundary", {**BOUNDARY, "grid_role": "moon"}),
        ("set_study_boundary", {**BOUNDARY, "note": ""}),
    ],
)
def test_what_the_offered_schema_bounds_is_refused_before_the_card(dc, tool, args):
    """B5: the required schema guard refuses it, so no card is shown."""
    err, cards, _ = _run(dc, tool, args)
    assert not cards and err["error_kind"] == "required_guard_failed"


def test_a_criterion_the_grid_code_holds_is_typed(dc, monkeypatch):
    monkeypatch.setattr(study_chain, "held_for", lambda d, cid: {cid: "EN 50160"})
    err = _refused(dc, "set_study_criterion", THD)
    assert err["error_kind"] == "criterion_held_by_grid_code"
    assert "Grid connection" in err["message"]


def test_an_unreadable_basis_is_typed(dc):
    meta = dc["path"] / "metadata.json"
    stored = json.loads(meta.read_text()) if meta.exists() else {}
    stored[study_chain.META_KEY] = {"schema_version": 1, "basis": "garbage"}
    meta.write_text(json.dumps(stored))
    err = _refused(dc, "set_study_criterion", THD)
    assert err["error_kind"] == "study_basis_unreadable"


# --- gates the mutant run (B9) found untested ---------------------------------


def _basis_write(dc, handler, approved=None, tool="set_study_criterion", args=THD):
    from services.pypsa_service import PyPSAService

    chat_tools.set_acting_user(dc["editor"])
    binding = PyPSAService.bind_request_context(dc["ctx"])
    token = edit_card._APPROVED.set(approved)
    try:
        return chat_scope.basis_write(tool, args, handler, cid=args.get("cid"))
    finally:
        edit_card._APPROVED.reset(token)
        PyPSAService.reset_request_context(binding)


def _raising(exc):
    def handler(*a, **k):
        raise exc

    return handler


@pytest.mark.parametrize(
    "status,detail,kind",
    [
        (422, "bad value", "invalid_study_basis"),
        (409, "unreadable", "study_basis_unreadable"),
    ],
)
def test_an_untyped_route_refusal_is_typed(dc, status, detail, kind):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as got:
        _basis_write(dc, _raising(HTTPException(status, detail)))
    assert got.value.status_code == status
    assert got.value.detail == {"error_kind": kind, "message": detail}


@pytest.mark.parametrize(
    "status,detail",
    [
        (404, "Project not found"),
        (422, {"error_kind": "invalid_tool_args", "message": "m"}),
    ],
)
def test_other_route_refusals_pass_unchanged(dc, status, detail):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as got:
        _basis_write(dc, _raising(HTTPException(status, detail)))
    assert (got.value.status_code, got.value.detail) == (status, detail)


def test_a_stale_approved_digest_never_reaches_the_route(dc):
    from fastapi import HTTPException

    reached = []
    with pytest.raises(HTTPException) as got:
        _basis_write(dc, lambda *a, **k: reached.append(1), approved="0" * 64)
    assert got.value.status_code == 409 and not reached
    assert _basis_write(dc, lambda *a, **k: "written") == "written"


def test_an_unreadable_metadata_file_is_typed(dc):
    (dc["path"] / "metadata.json").write_text("{not json")
    err = _refused(dc, "set_study_criterion", THD)
    assert err["error_kind"] == "study_basis_unreadable"


def test_an_empty_criterion_id_is_named_as_empty():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as got:
        chat_scope.refuse_criterion("")
    assert got.value.detail["message"].startswith("An empty id is not")


def test_boundary_cells_read_as_words():
    from harness import study_basis_card as card

    assert card._names(None) == card._names({}) == "not set"
    assert card._names([]) == "none"
    exact = "x" * card.CELL_CHARS
    assert card._names(exact) == exact
    assert card._names(exact + "y").endswith("…")


def test_an_untyped_dict_refusal_is_typed_with_its_message(dc):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as got:
        _basis_write(dc, _raising(HTTPException(422, {"message": "too high"})))
    assert got.value.detail == {
        "error_kind": "invalid_study_basis",
        "message": "too high",
    }


def test_an_unknown_criterion_id_is_named():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as got:
        chat_scope.refuse_criterion("no_such_criterion")
    assert got.value.detail["message"].startswith("no_such_criterion is not")


def test_a_reset_with_an_unreadable_template_default_is_typed(dc, monkeypatch):
    real = study_chain._basis_of

    def no_default(project_dir, stored, **k):
        if stored is None:
            return None, "the template default cannot be read", None
        return real(project_dir, stored, **k)

    _ok(dc, "set_study_criterion", THD)
    monkeypatch.setattr(study_chain, "_basis_of", no_default)
    err = _refused(dc, "reset_study_criterion", {"cid": "thd"})
    assert err["error_kind"] == "study_basis_unreadable"
