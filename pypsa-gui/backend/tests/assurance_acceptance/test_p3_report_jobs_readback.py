# ruff: noqa: F811
"""A3.6 (AA 41d): the report-job tools are read back from the process-local job
registry, the reports store and the study files. A successful return whose
registry or store is not the one the request asks for is not completed."""

import hashlib
import importlib.util
import io
import json
import math
import pathlib
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from harness import effect_map, outcomes, report_jobs_readback as rj
from services import chat_tools, upload_service
from services.chat_dispatchers import report_templates as rt
from services.reports import store
from tests.test_chat_report_tools import (  # noqa: F401
    _draft,
    _Holding,
    _store_eh_report,
)
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TOOLS = {
    "generate_report",
    "regenerate_report_section",
    "propose_report_mapping",
    "abort_report_generation",
    "generate_study_report",
}
PROJECT = "Tool Baseline"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXEC, FMEA = "executive_summary", "fmea_top"
RID, OTHER = "0123456789abcdef", "fedcba9876543210"
SID = "a" * 32
_BUILD = (
    pathlib.Path(__file__).resolve().parents[1]
    / "fixtures"
    / "report_templates"
    / "_build.py"
)


def test_the_report_job_tools_are_exactly_these_and_verified():
    assert outcomes.REPORT_JOB_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
    # the chat summary is rendered inline from the live chat: no second renderer
    assert effect_map.EFFECTS["export_chat_summary"] == "unverified"
    assert "export_chat_summary" not in outcomes.WRITE_TOOLS


# ── a job that really runs on a held fake provider ───────────────────────────


_REGISTRY = rj._registry


def _wait(timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        view = rj._view(_REGISTRY())
        if view is None or not view["running"]:
            return view
        time.sleep(0.02)
    raise AssertionError("the report job never finished")


def _threads_end():
    """The worker clears its marker after its record says done."""
    from services.reports.report_job import THREAD_NAME

    for thread in threading.enumerate():
        if thread.name == THREAD_NAME:
            thread.join(timeout=10)
            assert not thread.is_alive()


@pytest.fixture
def env(baseline, monkeypatch):
    import routers.report_jobs as jobs

    _store_eh_report()
    hold = threading.Event()

    def install(*ids, held=True):
        provider = _Holding([_draft(i, "It holds.") for i in ids], hold)
        monkeypatch.setattr(jobs, "_provider_for_profile", lambda p: (provider, None))
        if not held:
            hold.set()
        else:
            hold.clear()

    yield SimpleNamespace(hold=hold, install=install, root=baseline[2])
    hold.set()
    _wait()


def _fn(tool):
    return getattr(chat_tools, tool, None) or getattr(rt, tool)


def _go(tool, noted, called=None):
    note = outcomes.note_write(tool, noted)
    _fn(tool)(**(called or noted))
    return note, outcomes.project_write(note)


def _report(env, sections=(EXEC, FMEA), **kw):
    """A finished generated report."""
    env.install(*sections, held=False)
    rid = chat_tools.generate_report(sections=list(sections), **kw)["report_id"]
    assert _wait() is not None
    return rid


@pytest.fixture
def templates(tmp_path):
    spec = importlib.util.spec_from_file_location("report_template_fixtures", _BUILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = {k: v.read_bytes() for k, v in module.build_all(tmp_path).items()}
    out.update({k: v.read_bytes() for k, v in module.build_all(tmp_path, "de").items()})
    return out


def _upload(root, data):
    return upload_service.add_upload(
        PROJECT, data, "t.docx", DOCX, kind="report_template", project_dir=root
    ).file_id


def _check(verdict, outcome, reason=None):
    assert (verdict["outcome"], verdict["reason"]) == (outcome, reason), verdict
    assert verdict["check"] == "process_local"


# ── generate_report ──────────────────────────────────────────────────────────


def test_generate_is_completed_while_running_and_when_done(env):
    env.install(EXEC, FMEA)
    args = {"title": "Client", "sections": [EXEC, FMEA]}
    note = outcomes.note_write("generate_report", args)
    rid = chat_tools.generate_report(**args)["report_id"]
    running = outcomes.project_write(note)
    _check(running, "completed")
    assert rj.read(note)["view"]["report_id"] == rid
    env.hold.set()
    _wait()
    _check(outcomes.project_write(note), "completed")  # now read from the store


def test_generate_reads_the_template_and_its_language_when_done(env, templates):
    tid = _upload(env.root, templates["corporate_untagged_de.docx"])
    env.install(EXEC, held=False)
    args = {"sections": [EXEC], "template_file_id": tid}
    note = outcomes.note_write("generate_report", args)
    assert note["want"]["language"] == "de" and note["want"]["template_mode"]
    chat_tools.generate_report(**args)
    _wait()
    _check(outcomes.project_write(note), "completed")


@pytest.mark.parametrize(
    "noted",
    [
        {"title": "Asked for"},
        {"language": "de"},
        {"sections": [EXEC]},
        {"template_file_id": "no-such-upload"},
    ],
)
def test_generate_with_other_arguments_than_asked_is_not_completed(env, noted):
    env.install(EXEC, FMEA, held=False)
    called = {"title": "Called with", "sections": [EXEC, FMEA]}
    note = outcomes.note_write("generate_report", {"sections": [EXEC, FMEA], **noted})
    chat_tools.generate_report(**called)
    _wait()
    verdict = outcomes.project_write(note)
    assert verdict["outcome"] in ("uncertain", "failed"), verdict


def test_generate_that_started_nothing_is_failed(env):
    note = outcomes.note_write("generate_report", {"sections": [EXEC]})
    verdict = outcomes.project_write(note)
    _check(verdict, "failed", "not_as_requested")


def test_a_refused_template_reads_failed(env):
    note = outcomes.note_write("generate_report", {"template_file_id": "nope"})
    assert note["refused"] is True
    _check(outcomes.project_write(note), "failed", "not_as_requested")


def test_the_old_job_record_under_a_plausible_name_is_not_a_new_start(env):
    rid = _report(env)
    note = outcomes.note_write("generate_report", {"sections": [EXEC, FMEA]})
    # the call is refused (unknown section): the registry still holds the old job
    with pytest.raises(HTTPException):
        chat_tools.generate_report(sections=["nope"])
    assert rj.read(note)["view"]["report_id"] == rid
    _check(outcomes.project_write(note), "failed", "not_as_requested")


# ── regenerate_report_section ────────────────────────────────────────────────


def test_regenerate_is_completed_while_running_and_when_done(env):
    rid = _report(env)
    env.install(FMEA)
    args = {"report_id": rid, "section_id": FMEA}
    note = outcomes.note_write("regenerate_report_section", args)
    chat_tools.regenerate_report_section(**args)
    _check(outcomes.project_write(note), "completed")
    env.hold.set()
    _wait()
    assert store.load_report(env.root, rid).version == 2
    _check(outcomes.project_write(note), "completed")


@pytest.mark.parametrize("which", ["section", "report", "language"])
def test_regenerate_of_another_part_than_asked_is_not_completed(env, which):
    rid = _report(env)
    other = _report(env, sections=(EXEC,)) if which == "report" else rid
    env.install(EXEC if which == "section" else FMEA, held=False)
    noted = {"report_id": rid, "section_id": FMEA}
    called = {
        "report_id": other,
        "section_id": EXEC if which == "section" else FMEA,
        **({"language": "de"} if which == "language" else {}),
    }
    note = outcomes.note_write("regenerate_report_section", noted)
    chat_tools.regenerate_report_section(**called)
    _wait()
    verdict = outcomes.project_write(note)
    assert verdict["outcome"] in ("uncertain", "failed"), verdict


def test_a_regenerate_of_an_unknown_section_or_report_is_refused(env):
    rid = _report(env)
    for args in (
        {"report_id": rid, "section_id": "nope"},
        {"report_id": OTHER, "section_id": FMEA},
        {"report_id": "../x", "section_id": FMEA},
    ):
        note = outcomes.note_write("regenerate_report_section", args)
        assert note["refused"] is True, args
        _check(outcomes.project_write(note), "failed", "not_as_requested")


def test_a_regenerate_that_touched_an_earlier_version_is_partial(env):
    rid = _report(env)
    env.install(FMEA, held=False)
    args = {"report_id": rid, "section_id": FMEA}
    note = outcomes.note_write("regenerate_report_section", args)
    chat_tools.regenerate_report_section(**args)
    _wait()
    (store.report_dir(env.root, rid) / "v1.json").write_text("{}")
    verdict = outcomes.project_write(note)
    _check(verdict, "partial", "extra_edits")
    assert verdict["paths_extra"] == [f"{rid}/v1"]


# ── propose_report_mapping ───────────────────────────────────────────────────


@pytest.fixture
def mapping(env, templates, monkeypatch):
    from services.reports import templates as tpl

    def propose(provider, **kw):
        assert env.hold.wait(timeout=10)
        return tpl._default_mapping()(kw["outline"], kw["doc"])

    rid = _report(env, sections=(EXEC,))
    tid = _upload(env.root, templates["corporate_untagged.docx"])
    rt.set_report_template(rid, tid)
    monkeypatch.setattr(
        tpl,
        "_propose_mapping",
        lambda: propose,
    )
    env.install()
    return rid


def test_a_mapping_job_is_completed_while_running_and_when_done(env, mapping):
    args = {"report_id": mapping}
    note = outcomes.note_write("propose_report_mapping", args)
    rt.propose_report_mapping(**args)
    assert rj._view(_REGISTRY())["running"]
    _check(outcomes.project_write(note), "completed")
    env.hold.set()
    _wait()
    assert store.load_meta(env.root, mapping).mapping_plan is not None
    _check(outcomes.project_write(note), "completed")


@pytest.mark.parametrize(
    "tool",
    ["generate_report", "regenerate_report_section", "propose_report_mapping"],
)
def test_a_job_that_ends_during_the_read_is_completed(env, mapping, monkeypatch, tool):
    """The read takes the job's status first and its marker later; the job may
    end in between."""
    args = {"report_id": mapping}
    if tool == "generate_report":
        env.install(EXEC)
        args = {"sections": [EXEC]}
    elif tool == "regenerate_report_section":
        env.install(EXEC)
        args["section_id"] = EXEC
    note = outcomes.note_write(tool, args)
    _fn(tool)(**args)
    real, seen = rj._light, []

    def light(root):
        if not seen:
            seen.append(rj._view(_REGISTRY())["running"])
            env.hold.set()
            _wait()
            _threads_end()
        return real(root)

    monkeypatch.setattr(rj, "_light", light)
    verdict = outcomes.project_write(note)
    assert seen == [True]
    _check(verdict, "completed")


def test_a_mapping_job_for_another_report_is_not_completed(env, mapping, templates):
    other = _report(env, sections=(EXEC,))
    rt.set_report_template(
        other, _upload(env.root, templates["corporate_untagged.docx"])
    )
    env.install()
    note = outcomes.note_write("propose_report_mapping", {"report_id": mapping})
    rt.propose_report_mapping(report_id=other)
    env.hold.set()
    _wait()
    verdict = outcomes.project_write(note)
    assert verdict["outcome"] in ("uncertain", "failed"), verdict


def test_a_mapping_for_a_report_that_does_not_exist_is_refused(env):
    note = outcomes.note_write("propose_report_mapping", {"report_id": OTHER})
    assert note["refused"] is True
    _check(outcomes.project_write(note), "failed", "not_as_requested")


# ── abort_report_generation ──────────────────────────────────────────────────


def test_an_abort_is_cancel_requested_then_cancelled(env):
    env.install(EXEC, FMEA)
    chat_tools.generate_report(sections=[EXEC, FMEA])
    note = outcomes.note_write("abort_report_generation", {})
    assert note["bound"] is True
    chat_tools.abort_report_generation()
    _check(outcomes.project_write(note), "cancel_requested", "stop_unconfirmed")
    env.hold.set()
    _wait()
    _check(outcomes.project_write(note), "cancelled")


def test_an_abort_with_no_job_is_failed(env):
    note = outcomes.note_write("abort_report_generation", {})
    with pytest.raises(HTTPException):
        chat_tools.abort_report_generation()
    _check(outcomes.project_write(note), "failed", "not_as_requested")


def test_an_abort_of_a_job_that_had_ended_is_failed(env):
    _report(env)
    note = outcomes.note_write("abort_report_generation", {})
    chat_tools.abort_report_generation()
    _check(outcomes.project_write(note), "failed", "not_as_requested")


def test_an_abort_of_another_projects_job_is_uncertain(env):
    env.install(EXEC)
    chat_tools.generate_report(sections=[EXEC])
    store.reports_dir(env.root).joinpath(store.JOB_MARKER).unlink()  # no marker
    note = outcomes.note_write("abort_report_generation", {})
    assert note["bound"] is False
    chat_tools.abort_report_generation()
    _check(outcomes.project_write(note), "uncertain", "not_as_requested")


def test_an_abort_after_the_registry_lost_the_job_is_uncertain(env):
    env.install(EXEC)
    chat_tools.generate_report(sections=[EXEC])
    note = outcomes.note_write("abort_report_generation", {})
    chat_tools.abort_report_generation()
    from routers import report_jobs as jobs

    jobs._state()[jobs.JOB_KEY] = None  # a restart
    _check(outcomes.project_write(note), "uncertain", "readback_failed")


# ── hand-built notes and reads: every guard of the job verdict ───────────────


def _view(**kw):
    return {
        "status": "done",
        "report_id": RID,
        "mode": "generate",
        "section": None,
        "started_at": 100.0,
        "version": 1,
        "variant": None,
        "total": 2,
        "stop": False,
        "running": False,
    } | kw


def _doc(**kw):
    return {
        "mode": "generated",
        "title": "T",
        "language": "en",
        "template_file_id": None,
        "sections": {EXEC: "1", FMEA: "2"},
    } | kw


def _stored(**kw):
    return {
        "latest": 1,
        "versions": [1],
        "shas": {1: "h"},
        "plan": None,
        "template_mode": None,
        "template_language": None,
        "generation": {"language": "en", "sections": [EXEC, FMEA]},
        "doc": _doc(),
    } | kw


def _g(view=None, stored=None, want=None, before=None, bound=False, after=None):
    """A generate note and the read after it (done by default)."""
    note = {
        "tool": "generate_report",
        "record": object(),
        "view": None,
        "bound": False,
        "at": 100.0,
        "before": {} if before is None else before,
        "want": {
            "mode": "generate",
            "title": "T",
            "template": None,
            "template_mode": None,
            "template_language": None,
            "language": "en",
            "sections": [EXEC, FMEA],
            "variant": False,
        }
        | (want or {}),
    }
    read = {
        "record": object(),
        "view": view if view is not None else _view(),
        "after": {RID: {"state": "ok"}} if after is None else after,
        "bound": bound,
        "stored": {RID: stored if stored is not None else _stored()},
    }
    return note, read


def _verdict(note, read):
    return rj.classify(note, read)


def test_the_hand_built_generate_is_completed():
    assert _verdict(*_g()) == {
        "outcome": "completed",
        "reason": None,
        "check": "process_local",
    }


UNC = ("uncertain", "not_as_requested")
FAIL = ("failed", "not_as_requested")
GEN_MISSES = {
    # the record
    "no record": (dict(view=None, after={}), FAIL),
    "same record": (dict(after={}), FAIL),
    "started before the call": (dict(view=_view(started_at=99.9)), UNC),
    "other mode": (dict(view=_view(mode="regenerate")), UNC),
    "an existing report id": (dict(before={RID: {"state": "ok", "n": 0}}), UNC),
    "other section count": (dict(view=_view(total=3)), UNC),
    "a variant the request did not ask for": (
        dict(view=_view(variant={"variant": "top_npv"})),
        UNC,
    ),
    "a variant asked for that the record lacks": (dict(want={"variant": True}), UNC),
    "failed job": (dict(view=_view(status="failed")), UNC),
    "aborted job": (dict(view=_view(status="aborted")), UNC),
    "unknown status": (dict(view=_view(status="weird")), UNC),
    "running, not bound": (dict(view=_view(status="running", running=True)), UNC),
    "done, nothing stored": (dict(stored=None, after={}), None),
    # the stored report
    "other version": (dict(view=_view(version=2)), UNC),
    "no document": (dict(stored=_stored(doc=None)), UNC),
    "not generated": (dict(stored=_stored(doc=_doc(mode="evidence_only"))), UNC),
    "other title": (dict(stored=_stored(doc=_doc(title="X"))), UNC),
    "other template": (dict(stored=_stored(doc=_doc(template_file_id="f"))), UNC),
    "other language": (dict(stored=_stored(doc=_doc(language="de"))), UNC),
    "other template mode": (dict(stored=_stored(template_mode="tagged")), UNC),
    "other template language": (dict(stored=_stored(template_language="de")), UNC),
    "no receipt": (dict(stored=_stored(generation=None)), UNC),
    "receipt of other language": (
        dict(stored=_stored(generation={"language": "de", "sections": [EXEC, FMEA]})),
        UNC,
    ),
    "receipt of other sections": (
        dict(stored=_stored(generation={"language": "en", "sections": [EXEC]})),
        UNC,
    ),
}


@pytest.mark.parametrize("name", sorted(GEN_MISSES))
def test_every_part_of_a_generate_is_read(name):
    kw, expected = GEN_MISSES[name]
    note, read = _g(**(kw if isinstance(kw, dict) else {}))
    if name == "same record":
        read["record"] = note["record"]
    if name == "no record":
        read["view"] = None
    if name == "done, nothing stored":
        read.pop("stored")
    verdict = _verdict(note, read)
    if expected is None:
        expected = UNC
    assert (verdict["outcome"], verdict["reason"]) == expected, verdict


def test_a_generate_with_no_requested_sections_does_not_read_the_receipts_list():
    note, read = _g(
        want={"sections": None},
        stored=_stored(generation={"language": "en", "sections": ["any"]}),
        view=_view(total=7),
    )
    assert _verdict(note, read)["outcome"] == "completed"


def test_a_generate_that_started_at_the_call_instant_counts():
    assert _verdict(*_g(view=_view(started_at=100.0)))["outcome"] == "completed"


def test_a_running_generate_is_completed_only_when_bound_to_the_project():
    note, read = _g(view=_view(status="running", running=True), bound=True)
    assert _verdict(note, read)["outcome"] == "completed"
    read["bound"] = False
    assert _verdict(note, read)["outcome"] == "uncertain"


def test_a_store_change_beyond_the_new_report_is_partial():
    note, read = _g(after={RID: {"state": "ok"}, OTHER: {"state": "ok"}})
    verdict = _verdict(note, read)
    assert (verdict["outcome"], verdict["reason"]) == ("partial", "extra_edits")
    assert verdict["paths_extra"] == [OTHER]


def test_a_failed_job_with_a_saved_version_is_uncertain_and_without_one_failed():
    note, read = _g(view=_view(status="failed"), after={})
    assert _verdict(note, read)["outcome"] == "failed"
    note, read = _g(view=_view(status="failed"))
    assert _verdict(note, read)["outcome"] == "uncertain"


def _r(view=None, stored=None, want=None, after=None, bound=False):
    base = _stored()
    note, read = _g(view=view, stored=stored or base, after=after)
    note["tool"] = "regenerate_report_section"
    note["before"] = {RID: {"state": "ok"}}
    note["want"] = {
        "mode": "regenerate",
        "report_id": RID,
        "section": FMEA,
        "base_version": 1,
        "others": {EXEC: "1"},
        "language": "en",
        "before": _stored(),
    } | (want or {})
    return note, read


def _rview(**kw):
    return _view(mode="regenerate", section=FMEA, version=2) | kw


def _rstored(**kw):
    return (
        _stored(
            latest=2,
            versions=[1, 2],
            shas={1: "h", 2: "i"},
            generation={"language": "en", "sections": [FMEA]},
        )
        | kw
    )


REGEN_MISSES = {
    "other report": dict(view=_rview(report_id=OTHER)),
    "other section": dict(view=_rview(section=EXEC)),
    "version not bumped": dict(view=_rview(version=1), stored=_rstored(latest=1)),
    "stored version not the record's": dict(stored=_rstored(latest=3)),
    "no document": dict(stored=_rstored(doc=None)),
    "section gone": dict(stored=_rstored(doc=_doc(sections={EXEC: "1"}))),
    "another section changed": dict(
        stored=_rstored(doc=_doc(sections={EXEC: "x", FMEA: "3"}))
    ),
    "a section added": dict(
        stored=_rstored(doc=_doc(sections={EXEC: "1", FMEA: "3", "z": "9"}))
    ),
    "other language": dict(stored=_rstored(doc=_doc(language="de"))),
    "record version not the stored one": dict(view=_rview(version=3)),
    "no receipt": dict(stored=_rstored(generation=None)),
    "receipt of other language": dict(
        stored=_rstored(generation={"language": "de", "sections": [FMEA]})
    ),
    "receipt of other sections": dict(
        stored=_rstored(generation={"language": "en", "sections": [EXEC, FMEA]})
    ),
}


def _regen(**kw):
    kw.setdefault("view", _rview())
    kw.setdefault("stored", _rstored(doc=_doc(sections={EXEC: "1", FMEA: "3"})))
    return _r(**kw)


def test_the_hand_built_regenerate_is_completed():
    assert _verdict(*_regen())["outcome"] == "completed"


@pytest.mark.parametrize("name", sorted(REGEN_MISSES))
def test_every_part_of_a_regenerate_is_read(name):
    kw = REGEN_MISSES[name]
    if "stored" not in kw:
        kw = {**kw, "stored": _rstored(doc=_doc(sections={EXEC: "1", FMEA: "3"}))}
    verdict = _verdict(*_regen(**kw))
    assert verdict["outcome"] in ("uncertain", "failed"), verdict
    assert verdict["reason"] == "not_as_requested", verdict


def test_a_regenerate_that_changed_an_earlier_version_is_partial():
    stored = _rstored(
        shas={1: "CHANGED", 2: "i"}, doc=_doc(sections={EXEC: "1", FMEA: "3"})
    )
    verdict = _verdict(*_regen(stored=stored))
    assert (verdict["outcome"], verdict["reason"]) == ("partial", "extra_edits")
    assert verdict["paths_extra"] == [f"{RID}/v1"]


def _m(view=None, stored=None, moved=True):
    after = {RID: {"state": "ok", "updated_at": 2 if moved else 1}}
    note, read = _g(
        view=view or _view(mode="mapping", total=1),
        stored=stored or _stored(plan={"entries": []}),
        after=after,
    )
    note["tool"] = "propose_report_mapping"
    note["before"] = {RID: {"state": "ok", "updated_at": 1}}
    note["want"] = {"mode": "mapping", "report_id": RID, "before": _stored()}
    return note, read


def test_a_mapping_is_read_from_the_stored_plan():
    assert _verdict(*_m())["outcome"] == "completed"
    assert _verdict(*_m(stored=_stored(plan=None)))["outcome"] == "uncertain"
    assert _verdict(*_m(view=_view(mode="mapping", report_id=OTHER)))["outcome"] in (
        "uncertain",
        "failed",
    )
    extra = _stored(plan={}, versions=[1, 2], shas={1: "h", 2: "i"})
    verdict = _verdict(*_m(stored=extra))
    assert (verdict["outcome"], verdict["reason"]) == ("partial", "extra_edits")


# ── the abort verdict, hand-built ────────────────────────────────────────────


def _a(was, view, bound=True, same=True):
    record = object()
    note = {"tool": rj.ABORT, "record": record, "view": was, "bound": bound}
    read = {"record": record if same else object(), "view": view}
    return rj.classify(note, read)


def _v(**kw):
    return _view(**({"status": "running", "running": True} | kw))


@pytest.mark.parametrize(
    "args, outcome, reason",
    [
        (dict(was=None, view=None), "failed", "not_as_requested"),
        (dict(was=None, view=_v(), same=False), "uncertain", "readback_failed"),
        (dict(was=_v(), view=None), "uncertain", "readback_failed"),
        (dict(was=_v(), view=_v(), same=False), "uncertain", "readback_failed"),
        (dict(was=_view(), view=_view()), "failed", "not_as_requested"),
        (dict(was=_v(), view=_v(), bound=False), "uncertain", "not_as_requested"),
        (dict(was=_v(), view=_view(status="aborted")), "cancelled", None),
        (
            dict(was=_v(), view=_v(status="aborted")),
            "cancel_requested",
            "stop_unconfirmed",
        ),
        (dict(was=_v(), view=_v(stop=True)), "cancel_requested", "stop_unconfirmed"),
        (dict(was=_v(), view=_view(status="done")), "partial", "not_as_requested"),
        (dict(was=_v(), view=_v()), "failed", "not_as_requested"),
    ],
)
def test_the_abort_verdict(args, outcome, reason):
    _check(_a(**args), outcome, reason)


# ── registry records that cannot be read ─────────────────────────────────────


@pytest.mark.parametrize(
    "record",
    [
        {"started_at": math.nan},
        {"started_at": math.inf},
        {"started_at": "now"},
        {"started_at": True},
        {},  # no stamp
        "a string",
    ],
)
def test_a_record_with_no_finite_stamp_is_unreadable(record):
    if record == {}:
        assert rj._view(record) is None  # the route calls an empty record "never run"
        return
    with pytest.raises(rj._Unreadable):
        rj._view(record)


def test_a_record_the_note_cannot_read_makes_an_error_note(env):
    from routers import report_jobs as jobs

    jobs._state()[jobs.JOB_KEY] = {"started_at": math.nan}
    note = outcomes.note_write("abort_report_generation", {})
    assert note["error"] is True
    jobs._state()[jobs.JOB_KEY] = None
    verdict = outcomes.project_write(note)
    assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "no_submission")


@pytest.mark.parametrize(
    "marker",
    [
        None,
        {"status": "ended", "report_id": RID, "started_at": 100.0},
        {"status": "running", "report_id": OTHER, "started_at": 100.0},
        {"status": "running", "report_id": RID, "started_at": 101.0},
    ],
)
def test_only_the_marker_of_this_job_binds_it(env, marker, monkeypatch):
    from services.reports import report_job

    monkeypatch.setattr(report_job, "_read_job_marker", lambda root: marker)
    assert rj._bound(_v(), env.root) is False
    good = {"status": "running", "report_id": RID, "started_at": 100.0}
    monkeypatch.setattr(report_job, "_read_job_marker", lambda root: good)
    assert rj._bound(_v(), env.root) is True
    assert rj._bound(None, env.root) is False


# ── catch-alls and narrowed excepts ──────────────────────────────────────────


def _one_warning(caplog):
    records = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(records) == 1 and records[0].exc_info, caplog.text
    return records[0]


def test_no_note_is_logged_once_with_exc_info(env, monkeypatch, caplog):
    monkeypatch.setattr(rj, "_registry", lambda: 1 / 0)
    assert outcomes.note_write("abort_report_generation", {}) == {
        "tool": "abort_report_generation",
        "error": True,
    }
    _one_warning(caplog)


def test_the_read_catch_all_is_logged_once_with_exc_info(env, monkeypatch, caplog):
    note = outcomes.note_write("abort_report_generation", {})
    monkeypatch.setattr(rj, "_registry", lambda: 1 / 0)
    assert rj.read(note) == {"error": "readback_failed"}
    _one_warning(caplog)
    verdict = rj.classify(note, {"error": "readback_failed"})
    assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "readback_failed")


def test_the_classify_catch_all_is_logged_once_with_exc_info(caplog):
    verdict = rj.classify({"tool": rj.ABORT, "view": 1}, {"record": 1, "view": 1})
    assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "readback_failed")
    _one_warning(caplog)


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_classify_never_raises(tool):
    for read_ in (None, {}, {"error": "x"}, {"view": 3, "after": 4}, "x"):
        for note_ in (
            None,
            {},
            {"error": True},
            {"tool": tool},
            {"tool": tool, "want": 1},
        ):
            out = rj.classify(note_, read_)
            assert out["outcome"] == "uncertain"


def test_a_note_error_and_a_missing_note_read_no_submission():
    for note_ in (None, {"tool": rj.GENERATE, "error": True}):
        verdict = rj.classify(note_, None)
        assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "no_submission")
        assert rj.read(note_) == {"error": "no_note"}


@pytest.mark.parametrize(
    "status, refused", [(400, True), (404, True), (422, True), (500, False)]
)
def test_only_the_routes_own_refusals_of_a_template_read_as_refused(
    env, monkeypatch, status, refused
):
    from routers import reports as routes

    def boom(project, tid):
        raise HTTPException(status, "x")

    monkeypatch.setattr(routes, "_resolve_template", boom)
    note = outcomes.note_write("generate_report", {"template_file_id": "t"})
    assert note.get("refused", False) is refused
    assert note.get("error", False) is (not refused)


def test_an_unreadable_report_makes_the_note_an_error_not_a_refusal(env):
    rid = _report(env)
    meta = store.report_dir(env.root, rid) / "meta.json"
    meta.unlink()
    meta.mkdir()
    for tool, args in (
        ("regenerate_report_section", {"report_id": rid, "section_id": FMEA}),
        ("propose_report_mapping", {"report_id": rid}),
    ):
        note = outcomes.note_write(tool, args)
        assert note["error"] is True and "refused" not in note, tool
        assert outcomes.project_write(note)["outcome"] == "uncertain"


# ── raised calls ─────────────────────────────────────────────────────────────


def test_a_second_generate_that_raised_with_nothing_changed_reads_failed(env):
    env.install(EXEC)
    chat_tools.generate_report(sections=[EXEC])
    note = outcomes.note_write("generate_report", {"sections": [EXEC]})
    with pytest.raises(HTTPException):
        chat_tools.generate_report(sections=[EXEC])  # 409 in flight
    verdict = outcomes.project_raised(note)
    assert (verdict["outcome"], verdict["reason"]) == ("failed", None)
    assert verdict["check"] == "process_local"


def test_a_raise_after_a_new_job_started_is_uncertain(env):
    note = outcomes.note_write("generate_report", {"sections": [EXEC]})
    env.install(EXEC)
    chat_tools.generate_report(sections=[EXEC])
    verdict = outcomes.project_raised(note)
    _check(verdict, "uncertain", "changed_before_error")


def test_a_raised_call_with_no_note_reads_the_no_note_verdict():
    verdict = rj.project_raised({"tool": rj.GENERATE, "error": True})
    assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "no_submission")


def test_a_raised_call_whose_read_failed_reads_that(env, monkeypatch):
    note = outcomes.note_write("abort_report_generation", {})
    monkeypatch.setattr(rj, "_registry", lambda: 1 / 0)
    verdict = rj.project_raised(note)
    assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "readback_failed")


# ── generate_study_report ────────────────────────────────────────────────────


def _study(env, **kw):
    from datetime import UTC, datetime

    from models.study import DecisionStudy
    from services.study import store as studies

    now = datetime(2026, 1, 1, tzinfo=UTC)
    study = DecisionStudy(
        study_id=SID,
        name="S",
        question_id="bess_at_site",
        base_project=PROJECT,
        created_at=now,
        updated_at=now,
        **kw,
    )
    studies.save_study(env.root, study)
    return study


def _xlsx():
    import openpyxl

    out = io.BytesIO()
    wb = openpyxl.Workbook()
    wb.save(out)
    return out.getvalue()


def _docx():
    from docx import Document

    out = io.BytesIO()
    Document().save(out)
    return out.getvalue()


_BYTES = {
    "docx": (_docx, DOCX),
    "xlsx": (
        _xlsx,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
    "html": (lambda: b"<!DOCTYPE html><html></html>", "text/html"),
}


def _assemble(env, study_id=SID, stamp="1", ref=True):
    from services.study import store as studies

    studies.save_aux(
        env.root, SID, "report", {"report": {"study_id": study_id, "stamp": stamp}}
    )
    if ref:
        study = studies.load_study(env.root, SID)
        studies.save_study(
            env.root,
            study.model_copy(update={"report_ref": studies.aux_ref(SID, "report")}),
        )


def _export(fmt="docx", name=None, data=None):
    make, mime = _BYTES[fmt]
    chat_tools._save_agent_export(
        data if data is not None else make(),
        name or f"decision_report_{SID[:8]}.{fmt}",
        mime,
    )


def _study_call(env, fmt="docx", **kw):
    """Note, then the pieces of the tool the test lets run, then the verdict."""
    args = {"project": PROJECT, "study_id": SID, "format": fmt}
    note = outcomes.note_write("generate_study_report", args)
    return note


def _fresh(env, fmt="docx", **kw):
    _study(env)
    note = _study_call(env, fmt)
    _assemble(env, **kw)
    _export(fmt)
    return note


@pytest.mark.parametrize("fmt", ["docx", "xlsx", "html"])
def test_a_study_report_is_completed_for_each_format(env, fmt):
    note = _fresh(env, fmt)
    assert outcomes.project_write(note) == {
        "version": outcomes.VERSION,
        "outcome": "completed",
        "reason": None,
    }


def test_a_study_report_with_no_export_is_partial(env):
    _study(env)
    note = _study_call(env)
    _assemble(env)
    assert outcomes.project_write(note)["outcome"] == "partial"


def test_a_study_export_with_no_assembled_report_is_not_completed(env):
    _study(env)
    note = _study_call(env)
    _export()
    verdict = outcomes.project_write(note)
    assert (verdict["outcome"], verdict["reason"]) == UNC


@pytest.mark.parametrize(
    "kw",
    [
        {"study_id": "b" * 32},  # a report of another study
        {"ref": False},  # the study does not point at it
    ],
)
def test_a_study_report_of_another_study_or_unreferenced_is_not_completed(env, kw):
    note = _fresh(env, **kw)
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_an_assembled_report_identical_to_the_one_before_is_not_new(env):
    _study(env)
    _assemble(env)
    note = _study_call(env)
    _assemble(env)  # the same bytes: nothing was written again
    _export()
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_an_export_of_another_name_or_format_is_not_completed(env):
    for name, fmt in (("decision_report_bbbbbbbb.docx", "docx"), (None, "html")):
        _study(env)
        note = _study_call(env)
        _assemble(env, stamp=name or "2")
        _export(fmt, name=name or f"decision_report_{SID[:8]}.docx")
        verdict = outcomes.project_write(note)
        assert verdict["outcome"] == "uncertain", (name, fmt)


def test_an_export_that_stored_nothing_and_a_report_that_changed_nothing_is_failed(env):
    _study(env)
    note = _study_call(env)
    _check_failed = outcomes.project_write(note)
    assert (_check_failed["outcome"], _check_failed["reason"]) == FAIL


def test_a_dedup_hit_that_is_not_the_request_is_not_nothing_stored(env):
    _study(env)
    _export("docx", name="elsewhere.docx", data=_docx())
    note = _study_call(env)
    time.sleep(0.01)
    _export("docx", name="elsewhere.docx", data=_docx())  # moves its clock
    verdict = outcomes.project_write(note)
    assert (verdict["outcome"], verdict["reason"]) == UNC


def test_a_dedup_hit_of_the_requested_export_counts_as_stored(env):
    _study(env)
    _export()
    note = _study_call(env)
    time.sleep(0.01)
    _assemble(env)
    _export()
    assert outcomes.project_write(note)["outcome"] == "completed"


@pytest.mark.parametrize(
    "fmt, data",
    [
        ("docx", b"not a zip"),
        ("xlsx", b"not a zip"),
        ("html", b"plain text"),
    ],
)
def test_bytes_that_are_not_the_format_are_not_completed(env, fmt, data):
    _study(env)
    note = _study_call(env, fmt)
    _assemble(env)
    _export(fmt, data=data)
    verdict = outcomes.project_write(note)
    assert (verdict["outcome"], verdict["reason"]) == UNC


def test_a_docx_that_does_not_read_is_logged_once(env, caplog):
    assert rj._format_ok("docx", b"junk") is False
    _one_warning(caplog)


@pytest.mark.parametrize("bad", [b"junk", "docx", "ValueError", "OSError", "KeyError"])
def test_each_workbook_read_error_class_reads_not_a_workbook(bad, monkeypatch, caplog):
    import openpyxl

    # The docx bytes carry a ZIP timestamp: build them here, not at collection,
    # so every xdist worker collects the same test ids.
    if bad == "docx":
        bad = _docx()
    elif isinstance(bad, str):
        error = {"ValueError": ValueError, "OSError": OSError, "KeyError": KeyError}[
            bad
        ]

        def boom(*a, **k):
            raise error("x")

        monkeypatch.setattr(openpyxl, "load_workbook", boom)
        bad = _xlsx()
    assert rj._format_ok("xlsx", bad) is False
    _one_warning(caplog)


def test_an_unexpected_workbook_error_is_not_swallowed(monkeypatch):
    import openpyxl

    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        rj._format_ok("xlsx", b"x")


def test_a_workbook_and_html_with_or_without_doctype_read_ok():
    assert rj._format_ok("xlsx", _xlsx()) is True
    assert rj._format_ok("html", b"  <html><body>") is True
    assert rj._format_ok("html", b"<div>") is False
    assert rj._format_ok("html", b"<!DOCTYPE xhtml><html>") is False


@pytest.mark.parametrize(
    "args",
    [
        {"project": PROJECT, "study_id": SID, "format": "pdf"},
        {"project": PROJECT, "study_id": "b" * 32, "format": "docx"},
        {"project": PROJECT, "study_id": 3, "format": "docx"},
        {"project": "no such project", "study_id": SID, "format": "docx"},
    ],
)
def test_a_study_report_the_service_refuses_is_refused(env, args):
    _study(env)
    note = outcomes.note_write("generate_study_report", args)
    assert note["refused"] is True
    assert (outcomes.project_write(note)["outcome"]) == "failed"
    _export()
    assert outcomes.project_write(note)["outcome"] == "uncertain"


@pytest.mark.parametrize(
    "status, refused",
    [(400, True), (403, True), (404, True), (422, True), (500, False)],
)
def test_only_the_routes_own_refusals_of_a_project_read_as_refused(
    env, monkeypatch, status, refused
):
    _study(env)

    def boom(name):
        raise HTTPException(status, "x")

    monkeypatch.setattr(chat_tools, "_authorized_project", boom)
    note = outcomes.note_write(
        "generate_study_report", {"project": PROJECT, "study_id": SID}
    )
    assert note.get("refused", False) is refused
    assert note.get("error", False) is (not refused)


def test_a_study_or_aux_that_is_a_directory_is_not_absent(env):
    from services.study import store as studies

    _study(env)
    aux = studies._aux_path(env.root, SID, "report")
    aux.mkdir(parents=True)
    note = outcomes.note_write(
        "generate_study_report", {"project": PROJECT, "study_id": SID}
    )
    assert note["error"] is True and "refused" not in note
    aux.rmdir()
    path = studies._path(env.root, SID)
    path.unlink()
    path.mkdir()
    note = outcomes.note_write(
        "generate_study_report", {"project": PROJECT, "study_id": SID}
    )
    assert note["error"] is True and "refused" not in note


def test_an_aux_that_is_not_json_makes_the_note_an_error(env):
    from services.study import store as studies

    _study(env)
    studies._aux_path(env.root, SID, "report").write_text("{nope")
    note = outcomes.note_write(
        "generate_study_report", {"project": PROJECT, "study_id": SID}
    )
    assert note["error"] is True


def test_a_study_call_that_raised_reads_failed_only_when_nothing_moved(env):
    _study(env)
    note = _study_call(env)
    assert outcomes.project_raised(note)["outcome"] == "failed"
    assert "check" not in outcomes.project_raised(note)
    _assemble(env)
    verdict = outcomes.project_raised(note)
    assert (verdict["outcome"], verdict["reason"]) == (
        "uncertain",
        "changed_before_error",
    )


def test_a_study_read_that_fails_is_uncertain(env, monkeypatch):
    _study(env)
    note = _study_call(env)
    monkeypatch.setattr(rj, "_study_state", lambda *a: 1 / 0)
    assert rj.read(note) == {"error": "readback_failed"}
    assert rj.project_raised(note)["reason"] == "readback_failed"


# ── the expected values, the record view and the remaining guards ────────────


def test_the_generate_request_is_read_with_the_routes_own_defaults(env):
    note = outcomes.note_write(
        "generate_report", {"title": "  X ", "language": "fr", "sections": []}
    )
    assert (note["want"]["title"], note["want"]["language"]) == ("X", "fr")
    assert note["want"]["sections"] is None
    want = outcomes.note_write("generate_report", {"title": " ", "sections": ["a", 2]})[
        "want"
    ]
    assert want["title"] == f"Study report — {PROJECT}"
    assert (want["language"], want["sections"]) == ("en", ["a", "2"])


def test_a_regenerate_inherits_the_reports_language(env):
    rid = _report(env, language="de")
    env.install(FMEA, held=False)
    args = {"report_id": rid, "section_id": FMEA}
    note = outcomes.note_write("regenerate_report_section", args)
    assert note["want"]["language"] == "de"
    chat_tools.regenerate_report_section(**args)
    _wait()
    _check(outcomes.project_write(note), "completed")


def test_a_running_job_is_not_read_from_the_store_and_a_done_one_is(env, monkeypatch):
    env.install(EXEC)
    note = outcomes.note_write("generate_report", {"sections": [EXEC]})
    chat_tools.generate_report(sections=[EXEC])
    monkeypatch.setattr(rj, "_stored", lambda *a: 1 / 0)
    _check(outcomes.project_write(note), "completed")
    env.hold.set()
    _wait()
    _check(outcomes.project_write(note), "uncertain", "readback_failed")


def test_a_done_job_whose_report_is_unreadable_is_uncertain(env):
    env.install(EXEC, held=False)
    note = outcomes.note_write("generate_report", {"sections": [EXEC]})
    rid = chat_tools.generate_report(sections=[EXEC])["report_id"]
    _wait()
    meta = store.report_dir(env.root, rid) / "meta.json"
    meta.unlink()
    meta.mkdir()
    _check(outcomes.project_write(note), "uncertain", "not_as_requested")


def test_the_record_view_reads_the_progress_and_the_stop_event():
    class Rec(dict):
        pass

    base = {"started_at": 1.0, "status": "running"}
    assert rj._view(base)["total"] is None and rj._view(base)["stop"] is False
    view = rj._view({**base, "progress": {"total": 3}, "stop_event": threading.Event()})
    assert (view["total"], view["stop"]) == (3, False)
    event = threading.Event()
    event.set()
    assert rj._view({**base, "stop_event": event})["stop"] is True
    assert rj._view({**base, "progress": "x"})["total"] is None


def test_a_raised_job_call_is_unchanged_only_when_record_view_and_store_agree():
    record = object()
    note = {"tool": rj.ABORT, "record": record, "view": {"a": 1}, "before": {"r": 1}}
    same = {"record": record, "view": {"a": 1}, "after": {"r": 1}}
    assert rj._unchanged(note, same) is True
    for key, value in (("record", object()), ("view", {"a": 2}), ("after", {})):
        assert rj._unchanged(note, {**same, key: value}) is False


@pytest.mark.parametrize("raw", [[], {"report": "x"}, {"report": {}}])
def test_an_aux_that_does_not_name_a_study_is_not_the_report(env, raw):
    from services.study import store as studies

    _study(env)
    note = _study_call(env)
    studies.save_aux(env.root, SID, "report", raw)
    _export()
    verdict = outcomes.project_write(note)
    assert (verdict["outcome"], verdict["reason"]) == UNC


def test_a_study_report_of_another_study_with_no_export_is_uncertain(env):
    _study(env)
    note = _study_call(env)
    _assemble(env, study_id="b" * 32)
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_the_study_format_defaults_to_docx(env):
    _study(env)
    note = outcomes.note_write(
        "generate_study_report", {"project": PROJECT, "study_id": SID}
    )
    assert note["want"]["fmt"] == "docx"
    assert note["want"]["filename"] == f"decision_report_{SID[:8]}.docx"


# ── survivors of the first mutant run (AA 41d) ───────────────────────────────


def _edit_v1(env, rid, **fields):
    path = store.report_dir(env.root, rid) / "v1.json"
    doc = json.loads(path.read_text())
    doc.update(fields)
    path.write_text(json.dumps(doc))
    return doc


def test_a_latest_version_with_no_file_reads_no_document(env):
    rid = _report(env)
    (store.report_dir(env.root, rid) / "v1.json").unlink()
    assert rj._stored(env.root, rid)["doc"] is None


def test_a_changed_section_changes_its_digest_and_only_its_own(env):
    rid = _report(env)
    before = rj._stored(env.root, rid)["doc"]["sections"]
    doc = json.loads((store.report_dir(env.root, rid) / "v1.json").read_text())
    for section in doc["sections"]:
        if section["section_id"] == EXEC:
            section["heading"] = "Changed"
    _edit_v1(env, rid, sections=doc["sections"])
    after = rj._stored(env.root, rid)["doc"]["sections"]
    assert after[EXEC] != before[EXEC] and after[FMEA] == before[FMEA]


def test_the_generate_request_edge_cases(env, templates):
    def want(**args):
        return outcomes.note_write("generate_report", args)["want"]

    assert want(template_file_id="")["template"] is None
    assert want(title=None)["title"] == f"Study report — {PROJECT}"
    tid = _upload(env.root, templates["corporate_untagged_de.docx"])
    assert want(template_file_id=tid)["language"] == "de"
    assert want(template_file_id=tid, language="fr")["language"] == "fr"


def test_the_regenerate_language_is_the_argument_then_the_reports_then_en(env):
    rid = _report(env, language="de")

    def want(**args):
        note = outcomes.note_write(
            "regenerate_report_section",
            {"report_id": rid, "section_id": FMEA, **args},
        )
        return note["want"]["language"]

    assert want() == "de"
    assert want(language="fr") == "fr"
    _edit_v1(env, rid, language="")
    assert want() == "en"


def test_a_note_with_no_arguments_is_a_normal_note(env):
    note = rj.note(rj.ABORT, None)
    assert note["tool"] == rj.ABORT and "error" not in note


def test_only_an_abort_note_is_bound_to_the_running_job(env):
    env.install(EXEC)
    chat_tools.generate_report(sections=[EXEC])
    assert rj.note(rj.ABORT, {})["bound"] is True
    assert rj.note(rj.GENERATE, {"sections": [EXEC]})["bound"] is False


def test_a_record_that_started_before_the_call_is_not_new(env):
    from routers import report_jobs as jobs

    env.install(EXEC)
    chat_tools.generate_report(sections=[EXEC])
    note = rj.note(rj.GENERATE, {"sections": [EXEC]})
    jobs._state()[jobs.JOB_KEY] = dict(rj._registry())  # another object, same start
    verdict = rj.project(note)
    _check(verdict, "failed", "not_as_requested")


def test_an_abort_reads_no_report_of_the_store(env, monkeypatch):
    _report(env)
    note = rj.note(rj.ABORT, {})
    chat_tools.abort_report_generation()
    monkeypatch.setattr(rj, "_stored", lambda *a: 1 / 0)
    _check(rj.project(note), "failed", "not_as_requested")


def test_a_refused_note_reads_no_report_of_the_store(env, monkeypatch):
    rid = _report(env)
    note = rj.note(rj.REGENERATE, {"report_id": rid, "section_id": "nope"})
    assert note["refused"] is True
    monkeypatch.setattr(rj, "_stored", lambda *a: 1 / 0)
    _check(rj.project(note), "failed", "not_as_requested")


def test_a_running_regenerate_is_not_read_from_the_store(env, monkeypatch):
    rid = _report(env)
    env.install(FMEA)
    args = {"report_id": rid, "section_id": FMEA}
    note = rj.note(rj.REGENERATE, args)
    chat_tools.regenerate_report_section(**args)
    monkeypatch.setattr(rj, "_stored", lambda *a: 1 / 0)
    _check(rj.project(note), "completed")


def test_a_mapping_plan_that_is_not_an_object_is_not_a_plan():
    assert _verdict(*_m(stored=_stored(plan=["x"])))["outcome"] == "uncertain"


def test_a_refused_note_with_a_fresh_record_reads_failed():
    note, read = _g(after={})
    note["refused"] = True
    verdict = _verdict(note, read)
    assert (verdict["outcome"], verdict["reason"]) == FAIL


@pytest.mark.parametrize("n", [1, 4, 5, 6, 9])
def test_the_extra_paths_are_sorted_and_capped(n):
    ids = [f"{i:016x}" for i in range(n, 0, -1)]
    after = {RID: {"state": "ok"}, **{i: {"state": "ok"} for i in ids}}
    verdict = _verdict(*_g(after=after))
    assert verdict["outcome"] == "partial"
    assert verdict["paths_extra"] == sorted(ids)[:5]


def test_an_abort_of_a_job_that_ended_with_its_stop_set_is_partial():
    _check(
        _a(was=_v(), view=_view(status="done", stop=True)),
        "partial",
        "not_as_requested",
    )


@pytest.mark.parametrize("read_", [None, {"error": "x"}, "x"])
def test_an_unreadable_read_is_no_classify_failure(read_, caplog):
    verdict = rj.classify({"tool": rj.GENERATE}, read_)
    assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "readback_failed")
    assert not caplog.records


def test_a_study_call_that_raised_after_storing_an_export_is_uncertain(env):
    _study(env)
    note = _study_call(env)
    _export()
    verdict = outcomes.project_raised(note)
    assert (verdict["outcome"], verdict["reason"]) == (
        "uncertain",
        "changed_before_error",
    )
    assert verdict["version"] == outcomes.VERSION


def test_a_refused_study_call_that_raised_reads_failed(env):
    _study(env)
    args = {"project": PROJECT, "study_id": SID, "format": "pdf"}
    note = outcomes.note_write("generate_study_report", args)
    assert note["refused"] is True
    verdict = outcomes.project_raised(note)
    assert (verdict["outcome"], verdict["version"]) == ("failed", outcomes.VERSION)


def test_no_note_reads_the_no_submission_verdict():
    expected = {"outcome": "uncertain", "reason": "no_submission"}
    assert rj.project_raised(None) == expected
    assert rj.project(None) == expected
    assert outcomes.project_write(None)["outcome"] == "uncertain"


def test_the_aux_hash_is_the_files_and_a_rewrite_with_other_content_is_new(env):
    from services.study import store as studies

    _study(env)
    _assemble(env, stamp="1")
    note = _study_call(env)
    _assemble(env, stamp="2")
    _export()
    path = studies._aux_path(env.root, SID, "report")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert rj._study_state(env.root, SID)["sha"] == sha
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_an_extra_export_beside_the_requested_one_is_partial(env):
    note = _fresh(env)
    _export("html", name="other.html")
    verdict = outcomes.project_write(note)
    assert (verdict["outcome"], verdict["reason"]) == ("partial", "extra_edits")


@pytest.mark.parametrize("refused", [False, True])
def test_a_moved_clock_of_another_export_reads_uncertain_with_its_reason(env, refused):
    _study(env)
    _export("docx", name="elsewhere.docx", data=_docx())
    args = {"project": PROJECT, "study_id": SID, "format": "pdf" if refused else "docx"}
    note = outcomes.note_write("generate_study_report", args)
    assert bool(note.get("refused")) is refused
    time.sleep(0.01)
    if not refused:
        _assemble(env)  # a fresh report, so the uploads verdict is the answer
    _export("docx", name="elsewhere.docx", data=_docx())  # moves its clock
    verdict = outcomes.project_write(note)
    assert (verdict["outcome"], verdict["reason"]) == UNC


def test_a_mapping_that_moved_nothing_is_not_completed():
    # a new done record, a plan in the meta, but the report's entry did not move
    verdict = _verdict(*_m(moved=False))
    assert (verdict["outcome"], verdict["reason"]) == UNC
    assert _verdict(*_m(moved=True))["outcome"] == "completed"


def test_a_mapping_record_of_another_report_version_is_not_this_request():
    verdict = _verdict(*_m(view=_view(mode="mapping", version=2)))
    assert verdict["outcome"] in ("uncertain", "failed")
    assert verdict["reason"] == "not_as_requested"


def test_a_done_mapping_record_with_nothing_stored_is_not_completed(env, mapping):
    from routers import report_jobs as jobs

    rt.propose_report_mapping(report_id=mapping)
    env.hold.set()
    _wait()  # the meta now holds a plan
    note = rj.note(rj.MAPPING, {"report_id": mapping})
    jobs._state()[jobs.JOB_KEY] = {
        "status": "done",
        "report_id": mapping,
        "mode": "mapping",
        "section": None,
        "version": store.load_meta(env.root, mapping).latest_version,
        "progress": {"done": 1, "total": 1, "current": None},
        "started_at": time.time() + 1,
        "stop_event": None,
        "thread": None,
    }
    verdict = rj.project(note)
    _check(verdict, "uncertain", "not_as_requested")


def test_an_identical_re_proposal_is_completed(env, mapping):
    rt.propose_report_mapping(report_id=mapping)
    env.hold.set()
    _wait()
    first = store.load_meta(env.root, mapping).mapping_plan
    env.install()
    env.hold.set()
    note = rj.note(rj.MAPPING, {"report_id": mapping})
    rt.propose_report_mapping(report_id=mapping)
    _wait()
    assert store.load_meta(env.root, mapping).mapping_plan == first
    _check(rj.project(note), "completed")


@pytest.mark.parametrize(
    "asked, carried, outcome, reason",
    [
        (True, True, "completed", None),
        (True, False, "failed", "not_as_requested"),
        (False, True, "failed", "not_as_requested"),
        (False, False, "completed", None),
    ],
)
def test_a_running_generate_is_read_for_the_variant_asked_and_carried(
    env, asked, carried, outcome, reason
):
    env.install(EXEC)
    args = {"sections": [EXEC], **({"variant": "top_npv"} if asked else {})}
    note = rj.note(rj.GENERATE, args)
    assert note["want"]["variant"] is asked
    chat_tools.generate_report(sections=[EXEC])  # the job itself runs no variant
    if carried:
        rj._registry()["variant"] = {"variant": "top_npv", "n": 3}
    assert rj.read(note)["view"]["variant"] == (
        {"variant": "top_npv", "n": 3} if carried else None
    )
    _check(rj.project(note), outcome, reason)


def test_no_parameter_of_this_file_is_a_zip_built_at_collection():
    """Xdist needs the same ids on every worker. A param built at collection
    from freshly zipped bytes (the ZIP header holds the time of the second)
    gave each worker another id and failed shard collection: build such bytes
    inside the test."""
    seen = 0
    for obj in list(globals().values()):
        for mark in getattr(obj, "pytestmark", []) or []:
            if mark.name != "parametrize":
                continue
            for values in mark.args[1]:
                for v in values if isinstance(values, (tuple, list)) else [values]:
                    v = getattr(v, "values", [v])[0] if hasattr(v, "marks") else v
                    seen += 1
                    assert not (isinstance(v, bytes) and v[:2] == b"PK"), mark.args[0]
    assert seen
