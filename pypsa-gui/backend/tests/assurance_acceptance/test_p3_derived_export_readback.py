# ruff: noqa: F811
"""A3.6 (AA 41b): the derived exports that save an agent_export upload are
read back from the uploads store. A success whose stored file is not the one
the arguments ask for is not completed; an unreadable store never reads
verified; the workbook, which cannot be recomputed, is never more than weak."""

import io
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from harness import derived_export_readback as dr
from harness import effect_map, outcomes, upload_export_readback as ur
from services import chat_tools, upload_service
from services import run_evidence as re_
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TOOLS = {
    "export_run_evidence",
    "export_experiment_comparison",
    "export_sensitivity_comparison",
    "export_asset_results",
    "export_results_workbook",
}
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SHA = "ab" * 32
EXP = {
    "experiment_id": "e1",
    "baseline_experiment_id": "e0",
    "comparison_sha256": SHA,
}
SENS = {"baseline_project_id": "p0", "comparison_sha256": SHA}
REPORT = {"comparison_sha256": SHA, "status": "completed", "n": 1}
REPORT_BYTES = json.dumps(REPORT, sort_keys=True, allow_nan=False, indent=2).encode()
ASSET = {"component_class": "Generator", "name": "G1"}


def _save(name, data, mime="application/json"):
    return chat_tools._save_agent_export(data, name, mime)


def _book(sheets=("About",), run="run-1", extra_rows=0) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for title in sheets:
        ws = wb.create_sheet(title)
        if title == "About":
            ws.append(["Workbook", "Results workbook"])
            ws.append(["Run", run])
        for i in range(extra_rows):
            ws.append([i])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _verdict(note, got):
    return (got["outcome"], got["reason"])


def test_the_derived_export_tools_are_exactly_these_and_verified():
    assert outcomes.DERIVED_EXPORT_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
    assert effect_map.EFFECTS["export_eh_report_docx"] == "unverified"
    assert "export_eh_report_docx" not in outcomes.DERIVED_EXPORT_TOOLS


# ── export_run_evidence ─────────────────────────────────────────────────────


@pytest.fixture
def evidence(monkeypatch):
    seen = []
    state = {"bytes": b'{"run": 1}', "name": "run_r1.json"}

    def export_bytes(run_id, section=None):
        seen.append((run_id, section))
        return state["bytes"], state["name"]

    monkeypatch.setattr(re_, "export_bytes", export_bytes)
    state["seen"] = seen
    return state


def test_a_stored_run_evidence_file_with_the_expected_bytes_is_completed(
    baseline, evidence
):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("run_r1.json", evidence["bytes"])
    assert outcomes.project_write(note) == {
        "version": outcomes.VERSION,
        "outcome": "completed",
        "reason": None,
    }


def test_run_evidence_with_other_bytes_is_not_completed(baseline, evidence):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("run_r1.json", b'{"run": 2}')
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "not_as_requested",
    )


def test_run_evidence_under_another_name_is_not_completed(baseline, evidence):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("other.json", evidence["bytes"])
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_run_evidence_stores_nothing_reads_failed(baseline, evidence):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_the_expected_bytes_are_snapshotted_when_the_call_is_noted(baseline, evidence):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    stored = evidence["bytes"]
    evidence["bytes"] = b"pruned"  # retention changes it after the note
    _save("run_r1.json", stored)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_the_section_and_the_named_run_reach_the_service(
    baseline, evidence, monkeypatch
):
    monkeypatch.setattr(
        chat_tools,
        "chat_session",
        lambda: SimpleNamespace(discussed_refs={"run_id": "d"}),
    )
    outcomes.note_write("export_run_evidence", {"run_id": "r1", "section": "summary"})
    assert evidence["seen"] == [("r1", "summary")]


def test_the_discussed_run_is_used_only_when_no_run_is_named(
    baseline, evidence, monkeypatch
):
    monkeypatch.setattr(
        chat_tools,
        "chat_session",
        lambda: SimpleNamespace(discussed_refs={"run_id": 77}),
    )
    outcomes.note_write("export_run_evidence", {})
    assert evidence["seen"] == [("77", None)]


@pytest.mark.parametrize(
    "session",
    [
        None,
        SimpleNamespace(),
        SimpleNamespace(discussed_refs="x"),
        SimpleNamespace(discussed_refs={}),
        SimpleNamespace(discussed_refs={"run_id": ""}),
    ],
    ids=["no-session", "no-refs", "refs-not-dict", "no-run", "empty-run"],
)
def test_no_run_and_no_discussed_run_is_refused(
    baseline, evidence, monkeypatch, session
):
    monkeypatch.setattr(chat_tools, "chat_session", lambda: session)
    note = outcomes.note_write("export_run_evidence", {})
    assert note["refused"] and evidence["seen"] == []
    assert outcomes.project_write(note)["outcome"] == "failed"


@pytest.mark.parametrize("status", [404, 409, 422])
def test_a_service_refusal_is_refused_before(baseline, monkeypatch, status):
    def refuse(*_a, **_k):
        raise HTTPException(status, {"error_kind": "x"})

    monkeypatch.setattr(re_, "export_bytes", refuse)
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    assert note["refused"]
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_a_service_error_that_is_not_http_is_no_note(baseline, monkeypatch):
    def boom(*_a, **_k):
        raise OSError("disk")

    monkeypatch.setattr(re_, "export_bytes", boom)
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    assert note.get("error") and not note.get("refused")
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "no_submission",
    )


def test_a_refused_call_that_stored_something_is_uncertain(baseline, monkeypatch):
    monkeypatch.setattr(
        re_, "export_bytes", lambda *_a, **_k: (_ for _ in ()).throw(HTTPException(404))
    )
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("x.json", b"{}")
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_an_oversize_export_is_refused_before(baseline, evidence, monkeypatch):
    monkeypatch.setattr(upload_service, "MAX_FILE_BYTES", 3)
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    assert note["refused"]


def test_a_foreign_lock_is_refused_before(baseline, evidence, monkeypatch):
    def locked(_tool, task_id=None):
        raise HTTPException(409, {"error_kind": "locked"})

    monkeypatch.setattr(chat_tools, "_check_foreign_lock", locked)
    assert outcomes.note_write("export_run_evidence", {"run_id": "r1"})["refused"]


def test_no_project_is_no_note(baseline, evidence, monkeypatch):
    def none():
        raise HTTPException(400, "no project")

    monkeypatch.setattr(dr, "_where", none)
    note = dr.note("export_run_evidence", {"run_id": "r1"})
    assert note == {"tool": "export_run_evidence", "error": True}


def test_a_handler_that_raised_with_nothing_stored_is_failed(baseline, evidence):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    assert dr.project_raised(note)["outcome"] == "failed"


def test_a_handler_that_raised_after_storing_is_uncertain(baseline, evidence):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("run_r1.json", evidence["bytes"])
    assert _verdict(note, dr.project_raised(note)) == (
        "uncertain",
        "changed_before_error",
    )


def test_project_raised_through_outcomes_is_failed_when_nothing_changed(
    baseline, evidence
):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    got = outcomes.project_raised(note)
    assert got == {"version": outcomes.VERSION, "outcome": "failed", "reason": None}


def test_an_identical_earlier_export_with_no_call_is_not_completed(baseline, evidence):
    _save("run_r1.json", evidence["bytes"])
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    assert _verdict(note, outcomes.project_write(note)) == (
        "failed",
        "not_as_requested",
    )


def test_an_identical_re_export_is_completed_by_its_moved_clock(baseline, evidence):
    _save("run_r1.json", evidence["bytes"])
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    for stamp in note["before"]["stamps"]:
        note["before"]["stamps"][stamp] -= 100
    _save("run_r1.json", evidence["bytes"])
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_a_second_new_file_is_extra(baseline, evidence):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("run_r1.json", evidence["bytes"])
    _save("z.json", b"{}")
    got = outcomes.project_write(note)
    assert (got["outcome"], got["reason"]) == ("partial", "extra_edits")


# ── the comparisons ─────────────────────────────────────────────────────────


@pytest.fixture
def reports(monkeypatch):
    import harness.experiment_comparison as ec
    import harness.sensitivity_comparison as sc

    calls = []

    def exp(*args):
        calls.append(("exp", args))
        return dict(REPORT)

    def sens(*args):
        calls.append(("sens", args))
        return dict(REPORT)

    monkeypatch.setattr(ec, "compare_experiments", exp)
    monkeypatch.setattr(sc, "compare_sensitivities", sens)
    return calls


CASES = [
    (
        "export_experiment_comparison",
        EXP,
        "experiment_comparison_" + SHA[:16] + ".json",
    ),
    (
        "export_sensitivity_comparison",
        SENS,
        "sensitivity_comparison_" + SHA[:16] + ".json",
    ),
]


@pytest.mark.parametrize("tool,args,name", CASES)
def test_a_stored_comparison_that_is_the_report_is_completed(
    baseline, reports, tool, args, name
):
    note = outcomes.note_write(tool, args)
    _save(name, REPORT_BYTES)
    assert outcomes.project_write(note)["outcome"] == "completed"


@pytest.mark.parametrize("tool,args,name", CASES)
def test_a_stored_comparison_with_other_content_is_not_completed(
    baseline, reports, tool, args, name
):
    note = outcomes.note_write(tool, args)
    _save(name, json.dumps({**REPORT, "n": 2}, sort_keys=True, indent=2).encode())
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "not_as_requested",
    )


@pytest.mark.parametrize("tool,args,name", CASES)
def test_a_comparison_under_another_digest_prefix_is_not_completed(
    baseline, reports, tool, args, name
):
    note = outcomes.note_write(tool, args)
    _save(name.replace(SHA[:16], "0" * 16), REPORT_BYTES)
    assert outcomes.project_write(note)["outcome"] != "completed"


@pytest.mark.parametrize("tool,args,name", CASES)
@pytest.mark.parametrize("bad", ["0" * 64, None, 5])
def test_a_wrong_digest_argument_is_refused_before(
    baseline, reports, tool, args, name, bad
):
    note = outcomes.note_write(tool, {**args, "comparison_sha256": bad})
    assert note["refused"]
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_the_experiment_arguments_reach_the_comparison(baseline, reports):
    outcomes.note_write(
        "export_experiment_comparison",
        {**EXP, "case_id": "c1", "baseline_case_id": "b1"},
    )
    assert reports == [("exp", ("e1", "e0", "c1", "b1"))]


def test_the_sensitivity_arguments_reach_the_comparison(baseline, reports):
    args = {
        **SENS,
        "case_project_ids": ["c"],
        "metrics": ["m"],
        "rank_by": "m",
        "rank_order": "highest_first",
        "compare_case": "c",
    }
    outcomes.note_write("export_sensitivity_comparison", args)
    assert reports == [("sens", ("p0", ["c"], ["m"], "m", "highest_first", "c"))]


def test_the_sensitivity_rank_order_defaults_to_lowest_first(baseline, reports):
    outcomes.note_write("export_sensitivity_comparison", SENS)
    assert reports == [("sens", ("p0", None, None, None, "lowest_first", None))]


@pytest.mark.parametrize("tool,args,name", CASES)
def test_a_comparison_the_service_refuses_is_refused_before(
    baseline, monkeypatch, tool, args, name
):
    import harness.experiment_comparison as ec
    import harness.sensitivity_comparison as sc

    def refuse(*_a, **_k):
        raise HTTPException(404, {"error_kind": "x"})

    monkeypatch.setattr(ec, "compare_experiments", refuse)
    monkeypatch.setattr(sc, "compare_sensitivities", refuse)
    assert outcomes.note_write(tool, args)["refused"]


def test_a_busy_network_lock_is_no_note_not_a_refusal(baseline, monkeypatch):
    import harness.experiment_comparison as ec

    def busy(*_a, **_k):
        raise HTTPException(409, {"error_kind": "assurance_context_changed"})

    monkeypatch.setattr(ec, "compare_experiments", busy)
    note = outcomes.note_write("export_experiment_comparison", EXP)
    assert note.get("error") and not note.get("refused")


def test_a_refusal_without_a_detail_dict_is_still_a_refusal(baseline, monkeypatch):
    import harness.experiment_comparison as ec

    def refuse(*_a, **_k):
        raise HTTPException(409)

    monkeypatch.setattr(ec, "compare_experiments", refuse)
    assert outcomes.note_write("export_experiment_comparison", EXP)["refused"]


def test_the_comparison_digest_excludes_its_own_key_and_the_payload_holds_it():
    from services import experiments as ex

    body = {"a": 1, "b": [2]}
    report = {**body, "comparison_sha256": ex._digest(body)}
    assert ex._digest(body) == report["comparison_sha256"]
    assert ex._digest(report) != report["comparison_sha256"]


# ── export_asset_results ────────────────────────────────────────────────────


def test_a_stored_asset_workbook_with_the_expected_key_is_completed(baseline):
    note = outcomes.note_write("export_asset_results", ASSET)
    assert note["want"]["filename"] == "G1_summary.xlsx"
    chat_tools.DISPATCHERS["export_asset_results"](**ASSET)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_the_filename_argument_is_used_as_given(baseline):
    args = {**ASSET, "filename": "mine"}
    note = outcomes.note_write("export_asset_results", args)
    assert note["want"]["filename"] == "mine"
    chat_tools.DISPATCHERS["export_asset_results"](**args)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_the_default_name_is_safe_and_uses_the_category(baseline):
    note = dr.note("export_asset_results", {**ASSET, "category": "dispatch"})
    assert note["want"]["filename"] == "G1_dispatch.xlsx"
    assert note["want"]["key"]["sheets"][:1] == ["About"]


def test_the_asset_workbook_key_counts_rows_and_sheets(baseline):
    key = dr.note("export_asset_results", ASSET)["want"]["key"]
    assert key["sheets"] == ["About", "Key results", "Summary"]
    assert set(key["rows"]) == {"Key results", "Summary"}
    assert all(n > 0 for n in key["rows"].values())


@pytest.mark.parametrize(
    "mutate",
    [
        lambda: _book(("About", "Key results", "Summary", "Extra")),
        lambda: _book(("About", "Key results")),
        lambda: _book(("About", "Key results", "Summary"), extra_rows=3),
    ],
    ids=["extra-sheet", "missing-sheet", "row-counts"],
)
def test_an_asset_workbook_with_another_key_is_not_completed(baseline, mutate):
    note = outcomes.note_write("export_asset_results", ASSET)
    _save("G1_summary.xlsx", mutate(), XLSX_MIME)
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "not_as_requested",
    )


def _asset_book(key, *, asset="G1", cls="Generator", sheets=None, bump=None) -> bytes:
    """A workbook shaped like the key; asset/class None leave their About row out."""
    wb = Workbook()
    wb.remove(wb.active)
    for title in sheets or key["sheets"]:
        ws = wb.create_sheet(title)
        if title == "About":
            if asset is not None:
                ws.append(["Asset", asset])
            if cls is not None:
                ws.append(["Component class", cls])
        for _ in range(key["rows"].get(title, 1) + (title == bump)):
            ws.append([1])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_the_asset_workbook_built_like_the_key_is_completed(baseline):
    note = outcomes.note_write("export_asset_results", ASSET)
    _save("G1_summary.xlsx", _asset_book(note["want"]["key"]), XLSX_MIME)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_each_row_count_matters_on_its_own(baseline):
    note = outcomes.note_write("export_asset_results", ASSET)
    for sheet in ("Key results", "Summary"):
        _save(
            "G1_summary.xlsx",
            _asset_book(note["want"]["key"], bump=sheet),
            XLSX_MIME,
        )
        assert outcomes.project_write(note)["outcome"] == "uncertain", sheet


@pytest.mark.parametrize(
    "kw",
    [
        {"asset": "G9"},
        {"asset": None},
        {"cls": "Load"},
        {"cls": None},
    ],
    ids=["other-asset", "no-asset-row", "other-class", "no-class-row"],
)
def test_a_workbook_of_another_asset_or_class_is_not_it(baseline, kw):
    note = outcomes.note_write(
        "export_asset_results", {**ASSET, "filename": "probe.xlsx"}
    )
    _save("probe.xlsx", _asset_book(note["want"]["key"], **kw), XLSX_MIME)
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "not_as_requested",
    )


def test_a_real_export_of_another_asset_under_the_filename_is_not_completed(baseline):
    baseline[0].network.add("Generator", "G9", bus="B1", p_nom=20, marginal_cost=10)
    note = outcomes.note_write(
        "export_asset_results", {**ASSET, "filename": "probe.xlsx"}
    )
    chat_tools.DISPATCHERS["export_asset_results"](
        "Generator", "G9", filename="probe.xlsx"
    )
    assert outcomes.project_write(note)["outcome"] != "completed"


@pytest.mark.parametrize(
    "args,error",
    [
        ({"component_class": "Generator", "name": "nope"}, ValueError),
        ({"component_class": "Nonsense", "name": "G1"}, KeyError),
    ],
)
def test_an_unknown_asset_or_class_is_refused_before(baseline, args, error):
    with pytest.raises(error):
        chat_tools.DISPATCHERS["export_asset_results"](**args)
    note = outcomes.note_write("export_asset_results", args)
    assert note["refused"]
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_a_build_http_error_is_refused_and_another_error_is_no_note(
    baseline, monkeypatch
):
    from services.asset_results import export as xls

    def http(*_a, **_k):
        raise HTTPException(500, "every category raised")

    monkeypatch.setattr(xls, "build_workbook", http)
    assert outcomes.note_write("export_asset_results", ASSET)["refused"]

    def other(*_a, **_k):
        raise RuntimeError("x")

    monkeypatch.setattr(xls, "build_workbook", other)
    note = outcomes.note_write("export_asset_results", ASSET)
    assert note.get("error") and not note.get("refused")


def test_an_oversize_asset_workbook_is_refused_before(baseline, monkeypatch):
    monkeypatch.setattr(upload_service, "MAX_FILE_BYTES", 10)
    assert outcomes.note_write("export_asset_results", ASSET)["refused"]


@pytest.mark.parametrize(
    "error_name", ["BadZipFile", "KeyError", "ValueError", "InvalidFileException"]
)
def test_each_workbook_parse_failure_class_reads_uncertain_not_as_requested(
    baseline, monkeypatch, caplog, error_name
):
    import zipfile

    import openpyxl
    from openpyxl.utils.exceptions import InvalidFileException

    error = {
        "BadZipFile": zipfile.BadZipFile,
        "KeyError": KeyError,
        "ValueError": ValueError,
        "InvalidFileException": InvalidFileException,
    }[error_name]
    note = outcomes.note_write("export_asset_results", ASSET)
    _save("G1_summary.xlsx", b"not a workbook", XLSX_MIME)

    def bad(*_a, **_k):
        raise error("bad")

    monkeypatch.setattr(openpyxl, "load_workbook", bad)
    with caplog.at_level("WARNING", logger=dr.logger.name):
        got = outcomes.project_write(note)
    assert _verdict(note, got) == ("uncertain", "not_as_requested")
    recs = [r for r in caplog.records if r.name == dr.logger.name]
    assert len(recs) == 1 and recs[0].exc_info


def test_garbage_bytes_are_not_the_workbook(baseline):
    note = outcomes.note_write("export_asset_results", ASSET)
    _save("G1_summary.xlsx", b"garbage", XLSX_MIME)
    assert outcomes.project_write(note)["reason"] == "not_as_requested"


def test_a_parse_error_outside_the_known_set_is_uncertain_not_a_mismatch(
    baseline, monkeypatch
):
    import openpyxl

    note = outcomes.note_write("export_asset_results", ASSET)
    _save("G1_summary.xlsx", b"x", XLSX_MIME)

    def bad(*_a, **_k):
        raise RuntimeError("other")

    monkeypatch.setattr(openpyxl, "load_workbook", bad)
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "readback_failed",
    )


# ── export_results_workbook (weak) ──────────────────────────────────────────


def _wb_name(baseline):
    return dr.note("export_results_workbook", {})["want"]["filename"]


def test_the_workbook_name_defaults_to_the_project_and_appends_the_extension(baseline):
    assert _wb_name(baseline) == "results_Tool Baseline.xlsx"
    assert (
        dr.note("export_results_workbook", {"filename": "a"})["want"]["filename"]
        == "a.xlsx"
    )
    assert (
        dr.note("export_results_workbook", {"filename": "a.XLSX"})["want"]["filename"]
        == "a.XLSX"
    )


def test_a_workbook_for_the_named_run_is_completed(baseline):
    args = {"run_id": "run-9"}
    note = outcomes.note_write("export_results_workbook", args)
    _save(_wb_name(baseline), _book(run="run-9"), XLSX_MIME)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_a_workbook_for_another_run_is_not_completed(baseline):
    note = outcomes.note_write("export_results_workbook", {"run_id": "run-9"})
    _save(_wb_name(baseline), _book(run="run-1"), XLSX_MIME)
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "not_as_requested",
    )


def test_a_numeric_run_id_argument_is_compared_as_text(baseline):
    note = outcomes.note_write("export_results_workbook", {"run_id": 9})
    _save(_wb_name(baseline), _book(run="9"), XLSX_MIME)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_a_workbook_without_a_run_id_argument_is_never_completed(baseline):
    note = outcomes.note_write("export_results_workbook", {})
    _save(_wb_name(baseline), _book(run="run-1"), XLSX_MIME)
    assert _verdict(note, outcomes.project_write(note)) == (
        "uncertain",
        "not_evidenced",
    )


def test_a_weak_workbook_with_an_extra_file_is_partial_not_uncertain(baseline):
    note = outcomes.note_write("export_results_workbook", {})
    _save(_wb_name(baseline), _book(), XLSX_MIME)
    _save("z.json", b"{}")
    assert outcomes.project_write(note)["outcome"] == "partial"


def test_a_workbook_without_an_about_sheet_is_not_it(baseline):
    note = outcomes.note_write("export_results_workbook", {})
    _save(_wb_name(baseline), _book(("Overview",)), XLSX_MIME)
    assert outcomes.project_write(note)["reason"] == "not_as_requested"


def test_an_about_sheet_without_a_run_row_does_not_match_a_run(baseline):
    note = outcomes.note_write("export_results_workbook", {"run_id": "r"})
    wb = Workbook()
    wb.active.title = "About"
    wb.active.append(["Project", "r"])
    wb.active.append([])
    out = io.BytesIO()
    wb.save(out)
    _save(_wb_name(baseline), out.getvalue(), XLSX_MIME)
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_a_workbook_under_another_name_is_not_it(baseline):
    note = outcomes.note_write("export_results_workbook", {"run_id": "run-1"})
    _save("other.xlsx", _book(), XLSX_MIME)
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_a_workbook_call_that_stored_nothing_is_failed(baseline):
    note = outcomes.note_write("export_results_workbook", {"run_id": "run-1"})
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_the_workbook_preflight_refuses_a_foreign_lock(baseline, monkeypatch):
    def locked(_tool, task_id=None):
        raise HTTPException(409, {"error_kind": "locked"})

    monkeypatch.setattr(chat_tools, "_check_foreign_lock", locked)
    assert outcomes.note_write("export_results_workbook", {})["refused"]


# ── the read, the classify, the logs ────────────────────────────────────────


def test_an_unreadable_store_is_uncertain_and_logged_once(
    baseline, evidence, monkeypatch, caplog
):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("run_r1.json", evidence["bytes"])

    def denied(*_a, **_k):
        raise PermissionError("denied")

    monkeypatch.setattr(upload_service, "list_uploads", denied)
    with caplog.at_level("WARNING", logger=dr.logger.name):
        got = outcomes.project_write(note)
    assert _verdict(note, got) == ("uncertain", "readback_failed")
    recs = [r for r in caplog.records if r.name == dr.logger.name]
    assert len(recs) == 1 and recs[0].exc_info


def test_an_unreadable_blob_is_uncertain(baseline, evidence, monkeypatch):
    note = outcomes.note_write("export_run_evidence", {"run_id": "r1"})
    _save("run_r1.json", evidence["bytes"])
    monkeypatch.setattr(
        upload_service,
        "get_upload_bytes",
        lambda *a, **k: (_ for _ in ()).throw(OSError("io")),
    )
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_no_note_is_logged_once_with_exc_info(baseline, monkeypatch, caplog):
    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(dr, "_where", boom)
    with caplog.at_level("WARNING", logger=dr.logger.name):
        got = dr.note("export_run_evidence", {})
    assert got == {"tool": "export_run_evidence", "error": True}
    recs = [r for r in caplog.records if r.name == dr.logger.name]
    assert len(recs) == 1 and recs[0].exc_info


def test_classify_catch_all_reads_uncertain_with_one_logged_record(caplog):
    note = {"tool": "export_run_evidence", "before": {"ids": []}, "want": {}}
    with caplog.at_level("WARNING", logger=dr.logger.name):
        got = dr.classify(note, {"after": {"ids": []}, "found": None})
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")
    # the reused 41a classify logs under its own logger; this module logs none
    assert not [r for r in caplog.records if r.name == dr.logger.name]


def test_classify_of_a_malformed_note_never_raises_here_and_logs_once(
    monkeypatch, caplog
):
    def boom(*_a, **_k):
        raise RuntimeError("x")

    monkeypatch.setattr(dr.base, "classify", boom)
    with caplog.at_level("WARNING", logger=dr.logger.name):
        got = dr.classify({"tool": "export_run_evidence"}, {})
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")
    recs = [r for r in caplog.records if r.name == dr.logger.name]
    assert len(recs) == 1 and recs[0].exc_info


@pytest.mark.parametrize("tool", sorted(TOOLS))
@pytest.mark.parametrize("read_", [None, {}, {"error": "x"}, {"after": 1}])
def test_classify_never_raises(tool, read_):
    for note_ in (None, {"tool": tool}, {"tool": tool, "error": True}):
        dr.classify(note_, read_)


def test_read_and_classify_answer_a_note_that_errored():
    assert dr.read({"error": True}) == {"error": "no_note"}
    assert dr.read(None) == {"error": "no_note"}
    got = dr.classify(
        {"tool": "export_run_evidence", "error": True}, {"error": "no_note"}
    )
    assert (got["outcome"], got["reason"]) == ("uncertain", "no_submission")


def test_project_raised_never_raises_and_names_its_reason(monkeypatch):
    assert dr.project_raised(None)["reason"] == "no_submission"
    assert dr.project_raised({"tool": "x", "error": True})["reason"] == "no_submission"
    monkeypatch.setattr(dr, "read", lambda _n: {"error": "readback_failed"})
    got = dr.project_raised({"tool": "x", "before": {"ids": []}, "want": {}})
    assert got["reason"] == "readback_failed"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "1.0", None, True])
def test_a_stamp_that_is_not_a_finite_number_reads_uncertain(
    baseline, evidence, monkeypatch, bad
):
    _save("run_r1.json", evidence["bytes"])
    real = ur._exports
    monkeypatch.setattr(
        ur,
        "_exports",
        lambda p, r: {i: SimpleNamespace(uploaded_at=bad) for i in real(p, r)},
    )
    note = dr.note("export_run_evidence", {"run_id": "r1"})
    assert note.get("error")
    assert dr.classify(note, dr.read(note))["outcome"] == "uncertain"


def test_the_project_dispatch_takes_no_note():
    got = dr.project(None)
    assert (got["outcome"], got["reason"]) == ("uncertain", "no_submission")


# ── survivors of the first mutant run ───────────────────────────────────────


def test_a_note_for_no_arguments_at_all_is_a_normal_note(
    baseline, evidence, monkeypatch
):
    monkeypatch.setattr(
        chat_tools,
        "chat_session",
        lambda: SimpleNamespace(discussed_refs={"run_id": "d"}),
    )
    note = dr.note("export_run_evidence", None)
    assert "want" in note and not note.get("error")


def test_the_expected_run_file_name_is_made_safe(baseline, evidence):
    evidence["name"] = "run_a/../b.json"
    note = dr.note("export_run_evidence", {"run_id": "a/../b"})
    assert note["want"]["filename"] == dr._safe("run_a/../b.json")
    assert "/" not in note["want"]["filename"]


def test_a_nan_in_a_report_is_no_note_because_the_export_cannot_write_it(
    baseline, reports, monkeypatch
):
    import harness.experiment_comparison as ec

    monkeypatch.setattr(
        ec,
        "compare_experiments",
        lambda *a: {"comparison_sha256": SHA, "x": float("nan")},
    )
    note = dr.note("export_experiment_comparison", EXP)
    assert note == {"tool": "export_experiment_comparison", "error": True}


def test_the_about_run_row_search_takes_the_first_run_row():
    wb = Workbook()
    ws = wb.active
    ws.title = "About"
    ws.append(["Run", "first"])
    ws.append(["Run", "second"])
    out = io.BytesIO()
    wb.save(out)
    assert dr._xlsx_parse(out.getvalue())[2]["Run"] == "first"


@pytest.fixture
def asset_spy(monkeypatch):
    from services.asset_results import export as xls

    calls = []

    def build(n, cls, name, **kw):
        calls.append(kw)
        return _book(("About", "Key results", "Summary"))

    monkeypatch.setattr(xls, "build_workbook", build)
    return calls


def test_the_asset_defaults_and_metrics_reach_the_builder(baseline, asset_spy):
    dr.note("export_asset_results", ASSET)
    assert asset_spy[-1]["source"] == "lopf"
    assert asset_spy[-1]["mode"] == "chronological"
    assert asset_spy[-1]["scope"] == "view"
    assert asset_spy[-1]["metric_ids"] == []
    dr.note(
        "export_asset_results",
        {**ASSET, "metrics": ["p", 2], "source": "s", "mode": "m", "scope": "all"},
    )
    assert asset_spy[-1] == {
        "scope": "all",
        "category": "summary",
        "metric_ids": ["p", "2"],
        "source": "s",
        "mode": "m",
        "from_iso": None,
        "to_iso": None,
        "period": None,
        "project": asset_spy[-1]["project"],
    }


def test_the_default_asset_file_name_keeps_dash_and_underscore_only(
    baseline, asset_spy
):
    ctx = baseline[0]
    ctx.network.add("Generator", "a b.c-d_e", bus="B1")
    note = dr.note(
        "export_asset_results", {"component_class": "Generator", "name": "a b.c-d_e"}
    )
    assert note["want"]["filename"] == "a_b_c-d_e_summary.xlsx"


def test_the_default_workbook_name_without_a_project_is_network(monkeypatch):
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(chat_tools, "_export_preflight", lambda _d: "")
    monkeypatch.setattr(PyPSAService, "get_loaded_project", staticmethod(lambda: None))
    assert dr._want_workbook({})["filename"] == "results_network.xlsx"


def test_an_asset_workbook_with_the_same_row_counts_but_other_sheets_is_not_it(
    baseline,
):
    note = outcomes.note_write("export_asset_results", ASSET)
    key = note["want"]["key"]
    _save(
        "G1_summary.xlsx",
        _asset_book(key, sheets=[*key["sheets"], "Renamed"]),
        XLSX_MIME,
    )
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_an_unreadable_store_read_answers_readback_failed(
    baseline, evidence, monkeypatch
):
    note = dr.note("export_run_evidence", {"run_id": "r1"})
    monkeypatch.setattr(
        upload_service,
        "list_uploads",
        lambda *a, **k: (_ for _ in ()).throw(OSError("x")),
    )
    assert dr.read(note) == {"error": "readback_failed"}


def test_an_about_sheet_of_one_cell_rows_parses_to_no_fields():
    wb = Workbook()
    ws = wb.active
    ws.title = "About"
    ws.append(["Title only"])  # every row one cell wide: rows are not padded
    out = io.BytesIO()
    wb.save(out)
    assert dr._xlsx_parse(out.getvalue())[2] == {}
