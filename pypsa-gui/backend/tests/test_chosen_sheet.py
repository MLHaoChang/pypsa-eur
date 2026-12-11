"""DC 10a: the picked intent-comparison row's control-settings sheet, kept in the project folder."""

from __future__ import annotations

import csv
import io
import json

import pytest

from services import control_settings as CS
from services.compare import chosen_sheet as C
from services.compare.intent_table import build_row
from models.design_intent import DesignIntentSpec
from tests.test_control_settings import _sheet
from tests.test_intent_table import _result

FP = {"network_sha256": "a" * 64, "grid_code": "sagc-2026", "inputs_sha256": "b" * 64}


def _row(intent="A", status="converged", sheet="real"):
    row = build_row(
        DesignIntentSpec(intent=intent),
        _result(status) | {"sheet": _sheet() if sheet == "real" else sheet},
        80.0,
        None,
    )
    return row


def _record(rows=None, status="done", job_id="job-1"):
    return {
        "job_id": job_id,
        "status": status,
        "rows": rows if rows is not None else [_row("A"), _row("B")],
        "fingerprint": dict(FP),
        "started_at": 1.0e9,
    }


# ── build_row keeps the converged sheet ──────────────────────────────────────


def test_build_row_keeps_the_sheet_only_of_a_converged_run():
    sheet = _sheet()
    assert (
        build_row(
            DesignIntentSpec(intent="A"), _result() | {"sheet": sheet}, 80.0, None
        )["sheet"]
        == sheet
    )
    assert (
        build_row(
            DesignIntentSpec(intent="A"),
            _result("not_converged") | {"sheet": sheet},
            80.0,
            None,
        )["sheet"]
        is None
    )
    assert (
        build_row(DesignIntentSpec(intent="A"), _result(), 80.0, None)["sheet"] is None
    )


# ── choose ───────────────────────────────────────────────────────────────────


def test_choose_keeps_the_picked_rows_sheet_with_the_fingerprint(tmp_path):
    rec = _record()
    chosen = C.choose(tmp_path, rec, "B")
    d = tmp_path / C.SUBDIR
    assert json.loads((d / C.SHEET_JSON).read_text()) == rec["rows"][1]["sheet"]
    rows = list(csv.DictReader(io.StringIO((d / C.SHEET_CSV).read_text())))
    assert tuple(rows[0].keys()) == CS.CSV_COLUMNS
    assert [r["id"] for r in rows] == [r["id"] for r in rec["rows"][1]["sheet"]["rows"]]
    assert {r["status"] for r in rows} <= {
        "set",
        "ok",
        "flagged",
        "not checked",
        "needs EMT",
    }
    assert (
        chosen["intent"] == "B"
        and chosen["job_id"] == "job-1"
        and chosen["fingerprint"] == FP
    )
    assert (
        chosen["status"] == "converged"
        and chosen["outcome"] == rec["rows"][1]["outcome"]
    )
    assert chosen["sheet_ok"] is rec["rows"][1]["sheet"]["ok"]
    assert chosen["sheet_flag_count"] == len(rec["rows"][1]["sheet"]["flags"])
    assert "sheet" not in chosen["row"] and chosen["row"]["intent"] == "B"
    assert chosen["comparison_started_at"] == 1.0e9 and chosen["format"] == C.FORMAT
    assert C.read_chosen(tmp_path) == chosen


def test_a_flagged_sheet_of_a_failing_converged_row_can_be_picked_and_says_so(tmp_path):
    sheet = _sheet()
    sheet = sheet | {"ok": False, "flags": ["x: y", "z: w"]}
    row = build_row(
        DesignIntentSpec(intent="A"),
        _result(failing=("escr",)) | {"sheet": sheet},
        80.0,
        None,
    )
    chosen = C.choose(tmp_path, _record([row]), "A")
    assert (
        chosen["outcome"] == "fail"
        and chosen["sheet_ok"] is False
        and chosen["sheet_flag_count"] == 2
    )


@pytest.mark.parametrize(
    "record, intent, status",
    [
        (None, "A", 409),
        ("running", "A", 409),
        ("aborted", "A", 409),
        ("failed", "A", 409),
        ("done", "C", 404),
    ],
)
def test_choose_refuses_a_comparison_that_is_not_held_or_not_done(
    tmp_path, record, intent, status
):
    rec = None if record is None else _record(status=record)
    with pytest.raises(C.ChooseRefusal) as exc:
        C.choose(tmp_path, rec, intent)
    assert exc.value.status == status
    assert not (tmp_path / C.SUBDIR).exists()


@pytest.mark.parametrize(
    "row",
    [
        _row("A", status="not_converged"),
        _row("A", sheet=None),
        _row("A", status="failed"),
    ],
)
def test_choose_refuses_a_row_with_no_sheet(tmp_path, row):
    with pytest.raises(C.ChooseRefusal) as exc:
        C.choose(tmp_path, _record([row]), "A")
    assert exc.value.status == 422 and "did not converge" in str(exc.value)
    assert not (tmp_path / C.SUBDIR).exists()


def _fail_csv_writes(monkeypatch):
    import services.atomic_io as io_

    real = io_.atomic_write_bytes

    def boom(path, data):
        if path.suffix == ".csv":
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(io_, "atomic_write_bytes", boom)


def test_a_failed_csv_write_leaves_no_new_chosen_json(tmp_path, monkeypatch):
    _fail_csv_writes(monkeypatch)
    with pytest.raises(OSError):
        C.choose(tmp_path, _record(), "A")
    assert not (tmp_path / C.SUBDIR / C.CHOSEN_FILE).exists()
    assert C.read_chosen(tmp_path) is None


def test_a_pick_interrupted_after_the_sheet_reads_unreadable_never_the_old_pick(
    tmp_path, monkeypatch
):
    C.choose(tmp_path, _record(), "A")
    before = (tmp_path / C.SUBDIR / C.CHOSEN_FILE).read_text()
    other = _record([_row("B", sheet=_sheet() | {"ramp_mw_per_min": 99.0})])

    _fail_csv_writes(monkeypatch)
    with pytest.raises(OSError):
        C.choose(tmp_path, other, "B")
    assert (tmp_path / C.SUBDIR / C.CHOSEN_FILE).read_text() == before
    with pytest.raises(C.ChosenUnreadable):
        C.read_chosen(tmp_path)


# ── read_chosen ──────────────────────────────────────────────────────────────


def test_read_chosen_is_none_without_a_pick(tmp_path):
    assert C.read_chosen(tmp_path) is None


@pytest.mark.parametrize(
    "damage", ["garbage", "csv", "json", "missing", "format", "fingerprint", "list"]
)
def test_read_chosen_refuses_a_damaged_pick(tmp_path, damage):
    C.choose(tmp_path, _record(), "A")
    d = tmp_path / C.SUBDIR
    if damage == "garbage":
        (d / C.CHOSEN_FILE).write_text("{not json")
    elif damage == "csv":
        (d / C.SHEET_CSV).write_text((d / C.SHEET_CSV).read_text() + "extra\n")
    elif damage in ("format", "fingerprint"):
        chosen = json.loads((d / C.CHOSEN_FILE).read_text())
        chosen[damage] = "v0" if damage == "format" else ["not", "a", "dict"]
        (d / C.CHOSEN_FILE).write_text(json.dumps(chosen))
    elif damage == "list":
        (d / C.CHOSEN_FILE).write_text("[]")
    elif damage == "json":
        (d / C.SHEET_JSON).write_text("{}")
    else:
        (d / C.SHEET_CSV).unlink()
    with pytest.raises(C.ChosenUnreadable):
        C.read_chosen(tmp_path)
    assert (
        C.state(
            tmp_path, network_sha256=FP["network_sha256"], grid_code=FP["grid_code"]
        )
        == C.UNKNOWN
    )


def test_state_reads_the_pick_from_disk(tmp_path):
    assert (
        C.state(
            tmp_path, network_sha256=FP["network_sha256"], grid_code=FP["grid_code"]
        )
        == C.UNKNOWN
    )
    C.choose(tmp_path, _record(), "A")
    assert (
        C.state(
            tmp_path, network_sha256=FP["network_sha256"], grid_code=FP["grid_code"]
        )
        == C.FRESH
    )
    assert (
        C.state(tmp_path, network_sha256="f" * 64, grid_code=FP["grid_code"]) == C.STALE
    )


def test_the_files_are_written_as_bytes_and_hashed_as_written(tmp_path):
    chosen = C.choose(tmp_path, _record(), "A")
    d = tmp_path / C.SUBDIR
    import hashlib

    for name in (C.SHEET_JSON, C.SHEET_CSV):
        assert (
            chosen["files"][name] == hashlib.sha256((d / name).read_bytes()).hexdigest()
        )
    assert (
        b"\r\n" in (d / C.SHEET_CSV).read_bytes()
        and b"\r" not in (d / C.SHEET_JSON).read_bytes()
    )


# ── fingerprint and stale ────────────────────────────────────────────────────


def test_fingerprint_hashes_the_request_canonically():
    a = C.fingerprint(network_sha256="n", grid_code="g", request={"x": 1, "y": [1, 2]})
    b = C.fingerprint(network_sha256="n", grid_code="g", request={"y": [1, 2], "x": 1})
    c = C.fingerprint(network_sha256="n", grid_code="g", request={"x": 2, "y": [1, 2]})
    assert a == b and a["inputs_sha256"] != c["inputs_sha256"]
    assert (
        a["network_sha256"] == "n"
        and a["grid_code"] == "g"
        and len(a["inputs_sha256"]) == 64
    )


def _chosen(network="a" * 64, grid="sagc-2026"):
    return {
        "fingerprint": {
            "network_sha256": network,
            "grid_code": grid,
            "inputs_sha256": "c" * 64,
        }
    }


@pytest.mark.parametrize(
    "chosen, net, grid, want",
    [
        (_chosen(), "a" * 64, "sagc-2026", C.FRESH),
        (_chosen(), "d" * 64, "sagc-2026", C.STALE),
        (_chosen(), "a" * 64, "other", C.STALE),
        (_chosen(), "d" * 64, None, C.STALE),  # a known mismatch outranks an unknown
        (_chosen(network=None), "a" * 64, "other", C.STALE),
        (None, "a" * 64, "sagc-2026", C.UNKNOWN),
        ({}, "a" * 64, "sagc-2026", C.UNKNOWN),
        (
            _chosen(network=None),
            "a" * 64,
            "sagc-2026",
            C.UNKNOWN,
        ),  # network not pinned: never fresh
        (_chosen(), None, "sagc-2026", C.UNKNOWN),  # no campus manifest hash
        (_chosen(grid=None), "a" * 64, "sagc-2026", C.UNKNOWN),
        (_chosen(), "a" * 64, None, C.UNKNOWN),
        ({"fingerprint": ["a" * 64, "sagc-2026"]}, "a" * 64, "sagc-2026", C.UNKNOWN),
        ({"fingerprint": "a" * 64}, "d" * 64, "sagc-2026", C.UNKNOWN),
        ([], "a" * 64, "sagc-2026", C.UNKNOWN),
    ],
)
def test_stale_is_fresh_stale_or_unknown(chosen, net, grid, want):
    assert C.stale(chosen, network_sha256=net, grid_code=grid) == want


def test_choose_refuses_a_row_not_converged_even_if_it_carries_a_sheet(tmp_path):
    row = _row("A") | {"status": "not_converged"}
    with pytest.raises(C.ChooseRefusal) as exc:
        C.choose(tmp_path, _record([row]), "A")
    assert exc.value.status == 422


def test_choose_reads_a_record_with_no_rows_or_a_sheet_with_no_flags(tmp_path):
    with pytest.raises(C.ChooseRefusal) as exc:
        C.choose(tmp_path, _record() | {"rows": None}, "A")
    assert exc.value.status == 404
    row = _row("A")
    row["sheet"] = {k: v for k, v in row["sheet"].items() if k != "flags"}
    chosen = C.choose(tmp_path, _record([row]), "A")
    assert chosen["sheet_flag_count"] == 0 and isinstance(chosen["chosen_at"], float)
