# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The campus run's harmonic filter stage and its freshness basis (DC review 08 PR2, GK A W1, W5, W6).

The stage designs after this run's own scan, stages its files in a unique directory and moves them in,
the record last; a failure is a named error and never fails the run. The reader's freshness is
three-valued: the effective inputs a design would read now against the recorded ones."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.schema.contracts import ContractError
from gridspine.static import harmonic_filter as hf
from services import campus_electrical_service as ce
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures
from tests.test_campus_scan_and_grid_code_since_run import CLEARANCE, _publish, _run
from tests.test_equipment_schedule_harmonic_filter import (
    INDICATIVE,
    NO_PASS,
    NONE_NEEDED,
    _seal,
    _site,
    _write,
)

FILES = (*ce.HARMONIC_FILTER_FILES, ce.HARMONIC_FILTER_META, ce.HARMONIC_FILTER_ERROR)


def _filter(project):
    return ce.get_state(project)["results"]["harmonic_filter"]


def _staged_left(run):
    return [p.name for p in run.iterdir() if p.name.startswith(".harmonic_filter.")]


def test_the_run_designs_after_its_scan_and_reads_back_fresh(hub):  # noqa: F811
    _publish(hub, harmonic_resonance_clearance_h=CLEARANCE)
    _run(hub)
    run = ce.campus_dir(hub) / "run"
    f = _filter(hub)
    # The hub campus declares no harmonic source and no resonance flags: not evaluated, naming each source.
    assert f["state"] == hf.NOT_EVALUATED and (f["freshness"], f["changed"]) == (
        "fresh",
        [],
    )
    (note,) = [r["note"] for r in f["rows"]]
    assert note.startswith("not evaluated: IEEE 519 is unknown (")
    assert note.endswith(") and no resonance flags")
    assert "no input for Load dc_load, Generator pv, Storage bess" in note
    assert f["label"] == hf.LABEL and f["branches"] == [] and f["envelope"] == []
    meta = json.loads((run / ce.HARMONIC_FILTER_META).read_text())
    assert set(meta["files"]) == set(ce.HARMONIC_FILTER_FILES)
    assert (
        meta["basis"]["limit_h"] == 0.5
        and meta["basis"]["settings"] == cs._filter_settings()
    )
    assert not (run / ce.HARMONIC_FILTER_ERROR).exists() and _staged_left(run) == []
    # PR2b (GK A (61) E1): the bundles follow the design and say why they carry no filter.
    # (The hub has no island hour, so both steps are skipped; test_campus_psse_declared_plant pins the status
    # an island run records.)
    for listing in (ce.psse_bundles, ce.powerfactory_bundles):
        assert (
            listing(hub)["filter_note"]
            == f"no harmonic filter exported: the design chose no set ({hf.NOT_EVALUATED})"
        )

    # W6: each recorded input, changed, reads stale and names itself; the same basis reads fresh.
    real = cs.harmonic_filter_basis
    for key in meta["basis"]:

        def changed(*a, key=key, **kw):
            b = real(*a, **kw)
            b[key] = ["changed", b[key]]
            return b

        ce._FILTER_BASIS_CACHE.clear()
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(cs, "harmonic_filter_basis", changed)
            assert ce.harmonic_filter_freshness(hub, run) == {
                "freshness": "stale",
                "changed": [key],
            }, key
    ce._FILTER_BASIS_CACHE.clear()
    assert ce.harmonic_filter_freshness(hub, run) == {
        "freshness": "fresh",
        "changed": [],
    }

    # E6-02: a design stored before the rule on stated fault levels did not record who stated them.
    record = run / ce.HARMONIC_FILTER_META
    now = record.read_bytes()
    old = json.loads(now)
    old["basis"].pop("sk_min_stated")
    record.write_text(json.dumps(old))
    assert _filter(hub)["freshness"] == "stale"
    assert _filter(hub)["changed"] == ["sk_min_stated"]
    record.write_bytes(now)

    # A real input: the grid code republished with another clearance (limit_h).
    _publish(hub, harmonic_resonance_clearance_h={**CLEARANCE, "value": 0.4})
    assert _filter(hub)["freshness"] == "stale" and "limit_h" in _filter(hub)["changed"]
    _publish(hub, harmonic_resonance_clearance_h=CLEARANCE)
    assert _filter(hub)["freshness"] == "fresh"
    # A candidate setting the engine reads (the detuning).
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(hf, "DETUNE", hf.DETUNE + 0.01)
        assert ce.harmonic_filter_freshness(hub, run) == {
            "freshness": "stale",
            "changed": ["settings"],
        }

    # The record and the files: missing, unparseable, the wrong shape or a changed CSV read stale.
    meta_text = (run / ce.HARMONIC_FILTER_META).read_text()
    csv = run / cs.HARMONIC_FILTER_CSV
    csv.write_text(csv.read_text() + "\n")
    assert ce.harmonic_filter_freshness(hub, run) == {
        "freshness": "stale",
        "changed": ["outputs"],
    }
    for broken in (
        "{",
        json.dumps({"basis": [], "files": {}}),
        json.dumps({"files": meta["files"]}),
        json.dumps({"basis": [], "files": meta["files"]}),
        json.dumps({"basis": meta["basis"], "files": list(meta["files"])}),
        json.dumps(
            {"basis": meta["basis"], "files": dict(list(meta["files"].items())[1:])}
        ),
    ):
        (run / ce.HARMONIC_FILTER_META).write_text(broken)
        assert ce.harmonic_filter_freshness(hub, run) == {
            "freshness": "stale",
            "changed": ["record"],
        }
    (run / ce.HARMONIC_FILTER_META).unlink()
    assert ce.harmonic_filter_freshness(hub, run) == {
        "freshness": "stale",
        "changed": ["record"],
    }
    (run / ce.HARMONIC_FILTER_META).write_text(meta_text)
    csv.write_text(csv.read_text()[:-1])
    assert ce.harmonic_filter_freshness(hub, run)["freshness"] == "fresh"
    csv_text = csv.read_text()
    csv.unlink()
    assert ce.harmonic_filter_freshness(hub, run) == {
        "freshness": "stale",
        "changed": ["outputs"],
    }
    csv.write_text(csv_text)

    # Through get_state (GK A (54) 2): a record that does not read is an error and reads stale.
    meta_text = (run / ce.HARMONIC_FILTER_META).read_text()
    (run / ce.HARMONIC_FILTER_META).write_text("{")
    f = _filter(hub)
    assert (f["state"], f["error"], f["freshness"], f["changed"]) == (
        "error",
        ce.FILTER_UNREADABLE,
        "stale",
        ["record"],
    )
    (run / ce.HARMONIC_FILTER_META).write_text(meta_text)
    # A grid code that no longer loads now: a side is gone, so unknown with its reason (GK A (49) 5).
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ce, "profile_fingerprint", lambda *a: None)
        assert ce.harmonic_filter_freshness(hub, run) == _unknown(ce.FILTER_CODE_GONE)

    # No grid-code record of the run, one that does not read, or one naming no profile: unknown.
    profile_used = (run / ce.PROFILE_USED_FILE).read_text()
    (run / ce.PROFILE_USED_FILE).unlink()
    assert ce.harmonic_filter_freshness(hub, run) == _unknown(ce.FILTER_NO_PROFILE)
    (run / ce.PROFILE_USED_FILE).write_text("{")
    assert ce.harmonic_filter_freshness(hub, run) == _unknown(
        ce.FILTER_PROFILE_UNREADABLE
    )
    (run / ce.PROFILE_USED_FILE).write_text(
        json.dumps({**json.loads(profile_used), "profile": ""})
    )
    assert ce.harmonic_filter_freshness(hub, run) == _unknown(ce.FILTER_CODE_GONE)
    (run / ce.PROFILE_USED_FILE).write_text(profile_used)
    # The project network the run was prepared from is gone now: unknown.
    manifest_path = run / cs.CAMPUS_MANIFEST
    manifest_text = manifest_path.read_text()
    network = Path(json.loads(manifest_text)["network_path"])
    manifest_path.write_text(
        json.dumps({**json.loads(manifest_text), "network_path": str(run / "gone.nc")})
    )
    assert ce.harmonic_filter_freshness(hub, run) == _unknown(ce.FILTER_NETWORK_GONE)
    manifest_path.write_text(manifest_text)

    # A run from before the design was a stage: no filter entry, never a crash.
    (run / ce.HARMONIC_FILTER_META).unlink()
    assert _filter(hub) is None
    (run / ce.HARMONIC_FILTER_META).write_text(meta_text)

    # H1: the network changes while the basis is read. Never cached, never fresh: unknown; and once it is
    # back, the basis is read again and reads fresh.
    ce._FILTER_BASIS_CACHE.clear()
    real = cs.harmonic_filter_basis
    saved = network.read_bytes()

    def swapping(*a, **k):
        b = real(*a, **k)
        network.write_bytes(saved + b"changed")
        return b

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cs, "harmonic_filter_basis", swapping)
        assert ce.harmonic_filter_freshness(hub, run) == _unknown(
            ce.FILTER_PROJECT_CHANGED
        )
    assert ce._FILTER_BASIS_CACHE == {}
    network.write_bytes(saved)
    assert ce.harmonic_filter_freshness(hub, run)["freshness"] == "fresh"

    # H3: rows read with another record than the one checked now: unknown, never fresh.
    record = ce.harmonic_filter_record_sha256(run)
    assert _filter(hub)["record_sha256"] == record
    assert ce.harmonic_filter_freshness(hub, run, record)["freshness"] == "fresh"
    assert ce.harmonic_filter_freshness(hub, run, "0" * 64) == _unknown(
        ce.FILTER_RUN_CHANGED
    )
    assert ce.harmonic_filter_freshness(hub, run, "") == _unknown(ce.FILTER_RUN_CHANGED)

    # H2: a basis that cannot be read now is unknown with its problem; an error that is not a read error
    # is not swallowed.
    ce._FILTER_BASIS_CACHE.clear()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            cs,
            "harmonic_filter_basis",
            lambda *a, **k: (_ for _ in ()).throw(KeyError("bus")),
        )
        assert ce.harmonic_filter_freshness(hub, run) == _unknown("'bus'")
        mp.setattr(
            cs,
            "harmonic_filter_basis",
            lambda *a, **k: (_ for _ in ()).throw(ArithmeticError()),
        )
        assert ce.harmonic_filter_freshness(hub, run) == _unknown("ArithmeticError")
        mp.setattr(
            cs,
            "harmonic_filter_basis",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("a bug")),
        )
        with pytest.raises(RuntimeError):
            ce.harmonic_filter_freshness(hub, run)
        # Refused now (the project changed since the run was prepared): stale.
        mp.setattr(
            cs,
            "harmonic_filter_basis",
            lambda *a, **k: (_ for _ in ()).throw(ContractError("x")),
        )
        assert ce.harmonic_filter_freshness(hub, run) == {
            "freshness": "stale",
            "changed": ["inputs"],
        }


def _unknown(reason):
    return {
        "freshness": "unknown",
        "changed": [],
        "reason": ce.FILTER_UNCHECKED.format(reason),
    }


def test_without_this_runs_scan_no_filter_is_designed_and_the_run_completes(
    hub,  # noqa: F811
    monkeypatch,
):
    _publish(hub)
    assert ce.get_state(hub)["results"] is None  # before any run

    def refuse(*a, **k):
        raise ContractError("no scan")

    monkeypatch.setattr(cs, "harmonic_scan_campus", refuse)
    _run(hub)
    f = _filter(hub)
    assert f == {"error": ce.FILTER_NO_SCAN, "state": "error"}
    # The bundles are still written, carry no filter and name the stage's error (GK A (61) E1).
    for listing in (ce.psse_bundles, ce.powerfactory_bundles):
        assert listing(hub)["filter_note"] == ce.FILTER_DESIGN_FAILED.format(
            why=ce.FILTER_NO_SCAN
        )
    run = ce.campus_dir(hub) / "run"
    assert [
        n
        for n in ce.HARMONIC_FILTER_FILES + (ce.HARMONIC_FILTER_META,)
        if (run / n).exists()
    ] == []


def test_a_failed_design_is_a_named_error_and_clears_the_previous_files(
    tmp_path, monkeypatch
):
    run = tmp_path
    for name in FILES[:-1]:
        (run / name).write_text("previous run")
    (run / ce.HARMONIC_SCAN_META).write_text("{}")

    def boom(*a, out_dir=None, **k):
        (out_dir / cs.HARMONIC_FILTER_CSV).write_text("half")
        raise ValueError("engine failed")

    monkeypatch.setattr(cs, "harmonic_filter_with_basis", boom)
    ce._harmonic_filter(run, "generic_assumed", ())
    assert [n for n in FILES if (run / n).exists()] == [ce.HARMONIC_FILTER_ERROR]
    assert json.loads((run / ce.HARMONIC_FILTER_ERROR).read_text()) == {
        "error": "engine failed"
    }
    assert _staged_left(run) == []
    assert ce._harmonic_filter_results(run) == {
        "error": "engine failed",
        "state": "error",
    }


def test_a_rerun_with_a_scan_error_deletes_the_previous_design(tmp_path):
    run = tmp_path
    for name in FILES[:-1]:
        (run / name).write_text("previous run")
    (run / ce.HARMONIC_SCAN_ERROR).write_text("{}")
    ce._harmonic_filter(run, "generic_assumed", ())
    assert [n for n in FILES if (run / n).exists()] == [ce.HARMONIC_FILTER_ERROR]
    assert _staged_left(run) == []


def test_an_indicative_run_shows_every_row_with_its_note_only(tmp_path):
    """W1: a run whose best is unknown shows its rows, rejects too, with their notes only, and no
    branch, re-scan or envelope figures."""
    d = hf.design(_site(**INDICATIVE))
    assert {"unknown", "reject"} <= set(d.rows["verdict"])
    _write(tmp_path, d)
    out = ce._harmonic_filter_results(tmp_path)
    assert out["state"] == "indicative"
    assert len(out["rows"]) == len(d.rows)
    assert all(set(r) == set(ce.FILTER_INDICATIVE_SHOWN) for r in out["rows"])
    assert all(
        hf.INDICATIVE in r["note"] for r in out["rows"] if r["verdict"] == "unknown"
    )
    assert out["branches"] == out["scan"] == out["envelope"] == []


def test_a_chosen_run_shows_its_figures(tmp_path):
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    d = hf.design(_site(**CHOSEN))
    _write(tmp_path, d)
    out = ce._harmonic_filter_results(tmp_path)
    assert out["state"] == "chosen" and all(
        set(r) >= set(hf.COLUMNS) for r in out["rows"]
    )
    assert len(out["branches"]) == len(d.branches) and len(out["envelope"]) == len(
        d.envelope
    )


@pytest.mark.parametrize(
    "damage",
    [
        "empty csv",
        "missing csv",
        "bad state",
        "error file",
        "table changed after the record",
        "chosen state with no chosen row",
        "rows without a candidate column",
        "chosen set with no branch",
        "chosen branch with no Mvar",
        "state in other case",
        "a valid state other than the rows'",
        "no rows",
        "record lists an extra table",
        "branches without a kind column",
    ],
)
def test_a_damaged_design_reads_as_an_error_never_a_crash(tmp_path, damage):
    """Review #4/#15 and GK A (60) H4/H5: a table or record that does not read is refused by name, in the
    results, the schedule (an unpriced row, never a 500 or a silent omission) and the export note (unless the
    design could not run, which exports nothing)."""
    from services import equipment_schedule as es
    from tests.test_equipment_schedule import _run
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    run = _run(tmp_path)
    d = hf.design(_site(**CHOSEN))
    _write(run, d)
    rows_csv = run / cs.HARMONIC_FILTER_CSV
    branches_csv = run / cs.HARMONIC_FILTER_BRANCHES_CSV
    chosen = d.rows.loc[d.rows["verdict"] == "chosen", "candidate"].iloc[0]
    if damage == "empty csv":
        branches_csv.write_text("")
    elif damage == "missing csv":
        (run / cs.HARMONIC_FILTER_SCAN_CSV).unlink()
    elif damage == "bad state":
        _seal(run, "maybe")
    elif damage == "error file":
        (run / ce.HARMONIC_FILTER_ERROR).write_text("{")
    elif damage == "table changed after the record":
        d.rows.assign(note="edited").to_csv(rows_csv, index=False)
    elif damage == "chosen state with no chosen row":
        d.rows.assign(verdict=d.rows["verdict"].replace("chosen", "pass")).to_csv(
            rows_csv, index=False
        )
        _seal(run, "chosen")
    elif damage == "rows without a candidate column":
        d.rows.drop(columns="candidate").to_csv(rows_csv, index=False)
        _seal(run, "chosen")
    elif damage == "chosen set with no branch":
        d.branches[d.branches["candidate"] != chosen].to_csv(branches_csv, index=False)
        _seal(run, "chosen")
    elif damage == "chosen branch with no Mvar":
        d.branches.assign(q_mvar=float("nan")).to_csv(branches_csv, index=False)
        _seal(run, "chosen")
    elif damage == "state in other case":
        _seal(run, "Chosen")
    elif damage == "a valid state other than the rows'":
        _seal(run, "no filter needed")
    elif damage == "no rows":
        d.rows.iloc[0:0].to_csv(rows_csv, index=False)
        _seal(run, "no passing set")
    elif damage == "record lists an extra table":
        meta = json.loads((run / ce.HARMONIC_FILTER_META).read_text())
        meta["files"]["extra.csv"] = "0" * 64
        (run / ce.HARMONIC_FILTER_META).write_text(json.dumps(meta))
    else:
        d.branches.drop(columns="kind").to_csv(branches_csv, index=False)
        _seal(run, "chosen")
    out = ce._harmonic_filter_results(run)
    assert out == {"error": ce.FILTER_UNREADABLE, "state": "error"}
    (r,) = [r for r in es.build(run)["rows"] if r["kind"] == "filter"]
    assert r["capex_eur"] is None and r["source"] == "not sized"
    assert r["governing"] == f"not sized: {ce.FILTER_UNREADABLE}"
    note = ce.harmonic_filter_export_note(run)
    # GK A (61) E1: a stage error names its reason; a record that does not read is unknown.
    assert note == (
        ce.FILTER_DESIGN_FAILED.format(why=ce.FILTER_UNREADABLE)
        if damage == "error file"
        else ce.FILTER_EXPORT_UNKNOWN
    )


def test_a_record_that_does_not_read_exports_the_unreadable_note_verbatim():
    """GK A (60) H5/H6: the literal text the exports carry."""
    assert ce.FILTER_EXPORT_UNKNOWN == "harmonic filter record unreadable; not exported"


def test_a_table_published_while_it_is_read_is_read_again_once(tmp_path, monkeypatch):
    """H3: a run published between the record and its tables reads the new pair, never a mix."""
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    d = hf.design(_site(**CHOSEN))
    _write(tmp_path, d)
    real, calls = ce._read_filter_design, []

    def racing(run):
        calls.append(1)
        if len(calls) == 1:
            raise ce._FilterRace(cs.HARMONIC_FILTER_CSV)
        return real(run)

    monkeypatch.setattr(ce, "_read_filter_design", racing)
    assert (
        ce._harmonic_filter_results(tmp_path)["state"] == "chosen" and len(calls) == 2
    )
    calls.clear()
    monkeypatch.setattr(
        ce,
        "_read_filter_design",
        lambda run: (_ for _ in ()).throw(ce._FilterRace("x")),
    )
    assert ce._harmonic_filter_results(tmp_path) == {
        "error": ce.FILTER_UNREADABLE,
        "state": "error",
    }


def test_an_export_note_for_a_record_that_does_not_read_says_the_filter_may_be_left_out(
    tmp_path,
):
    """Review #5: never a 500 from the bundle listings, never a silent omission."""
    (tmp_path / ce.HARMONIC_FILTER_META).write_text("{")
    assert ce.harmonic_filter_export_note(tmp_path) == ce.FILTER_EXPORT_UNKNOWN
    (tmp_path / ce.HARMONIC_FILTER_META).write_text(json.dumps({"state": "chosen"}))
    assert ce.harmonic_filter_export_note(tmp_path) == ce.FILTER_EXPORT_UNKNOWN
    (tmp_path / ce.HARMONIC_FILTER_META).write_text(json.dumps(["chosen"]))
    assert ce.harmonic_filter_export_note(tmp_path) == ce.FILTER_EXPORT_UNKNOWN


def test_an_unreadable_record_is_an_error_with_its_reason(tmp_path):
    (tmp_path / ce.HARMONIC_FILTER_META).write_text("{")
    assert ce._harmonic_filter_results(tmp_path)["state"] == "error"


@pytest.mark.parametrize(
    "verdicts, state",
    [
        (["reject", "chosen", "pass"], "chosen"),
        (["reject", "unknown"], "indicative"),
        ([hf.NO_FILTER_NEEDED], "no filter needed"),
        ([hf.NOT_EVALUATED], "not evaluated"),
        (["reject", "reject"], "no passing set"),
    ],
)
def test_each_verdict_set_has_its_named_state(verdicts, state):
    assert ce.filter_state(pd.DataFrame({"verdict": verdicts})) == state
    assert state in ce.FILTER_STATES


def test_the_filter_never_enters_the_network_input_fingerprint():
    """W6 (GK A (41)): the LP does not read the filter, so its fingerprint names none of it."""
    from services import workflow_tools

    src = inspect.getsource(workflow_tools._network_input_fingerprint)
    assert "harmonic_filter" not in src and "HARMONIC_FILTER" not in src


# ── W9: a chosen set no bundle carries yet says so in every export ─────────────


def _chosen_run(tmp_path, monkeypatch, design):
    run = tmp_path / "run"
    run.mkdir()
    (run / cs.CAMPUS_MANIFEST).write_text("{}")
    _write(run, design)
    for sub, status in (
        (cs.PSSE_DIR, ce.PSSE_STATUS_FILE),
        (cs.POWERFACTORY_DIR, ce.POWERFACTORY_STATUS_FILE),
    ):
        (run / sub / "p2030_h9").mkdir(parents=True)
        (run / sub / "p2030_h9" / "case.txt").write_text("x")
        (run / status).write_text(json.dumps({"bundles": ["p2030_h9"]}))
    monkeypatch.setattr(ce, "require_capacity_expansion", lambda p: None)
    monkeypatch.setattr(ce, "campus_dir", lambda p: tmp_path)
    monkeypatch.setattr(ce, "_stale", lambda p, d: False)
    return run


def _zip_names(data: bytes) -> dict:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n).decode() for n in zf.namelist()}


def test_bundles_written_before_the_filter_was_exported_note_it_is_not_exported(
    tmp_path, monkeypatch
):
    """A status without ``FILTER_STATUS_KEY`` (bundles from before PR2b) carries no filter."""
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    d = hf.design(_site(**CHOSEN))
    _chosen_run(tmp_path, monkeypatch, d)
    chosen = d.rows.loc[d.rows["verdict"] == "chosen", "candidate"].iloc[0]
    mine = d.branches[d.branches["candidate"] == chosen]
    note = (
        f"harmonic filter (chosen set, {len(mine)} branches, {round(float(mine['q_mvar'].sum()), 3):g} Mvar) "
        "not exported in this format"
    )
    for listing, zipped in (
        (ce.psse_bundles, ce.psse_bundle_zip),
        (ce.powerfactory_bundles, ce.powerfactory_bundle_zip),
    ):
        assert listing("p")["filter_note"] == note
        files = _zip_names(zipped("p", "p2030_h9")[0])
        text = files[f"p2030_h9/{ce.FILTER_NOTE_FILE}"]
        assert text.startswith(note + ".") and ce.FILTER_NOTE_BASIS in text
        assert (
            "GK" not in text and "W9" not in text
        )  # exported text cites the engineering basis only


def _written(run, branches=("F1",), record=None):
    """The two bundle steps' status as PR2b writes it: the filter branches and the record they read."""
    sha = ce.harmonic_filter_record_sha256(run) if record is None else record
    for status in (ce.PSSE_STATUS_FILE, ce.POWERFACTORY_STATUS_FILE):
        (run / status).write_text(
            json.dumps(
                {
                    "bundles": ["p2030_h9"],
                    ce.FILTER_STATUS_KEY: {
                        "branches": list(branches),
                        "record_sha256": sha,
                    },
                }
            )
        )


def test_bundles_that_carry_the_chosen_set_note_only_the_format_that_does_not(
    tmp_path, monkeypatch
):
    """GK A (61) E7: the PSS/E bundle's RAW carries the set and its PSCAD (EMT) pack does not, so it notes
    that; the PowerFactory listing carries the pending-verification line and its zip no note file."""
    from gridspine.handoff.dgs_writer import FILTER_PENDING
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    d = hf.design(_site(**CHOSEN))
    run = _chosen_run(tmp_path, monkeypatch, d)
    _written(run)
    chosen = d.rows.loc[d.rows["verdict"] == "chosen", "candidate"].iloc[0]
    mine = d.branches[d.branches["candidate"] == chosen]
    pscad = (
        f"harmonic filter (chosen set, {len(mine)} branches, {round(float(mine['q_mvar'].sum()), 3):g} "
        "Mvar) not exported to the PSCAD (EMT) pack; the RAW carries it as fixed shunts, fundamental only"
    )
    listing = ce.psse_bundles("p")
    assert listing["filter_note"] == pscad and listing["stale"] is False
    text = _zip_names(ce.psse_bundle_zip("p", "p2030_h9")[0])[
        f"p2030_h9/{ce.FILTER_NOTE_FILE}"
    ]
    assert text.startswith(pscad + ".") and ce.FILTER_NOTE_BASIS in text
    listing = ce.powerfactory_bundles("p")
    assert listing["filter_note"] == FILTER_PENDING and listing["stale"] is False
    assert f"p2030_h9/{ce.FILTER_NOTE_FILE}" not in _zip_names(
        ce.powerfactory_bundle_zip("p", "p2030_h9")[0]
    )


def test_bundles_written_with_another_filter_record_read_stale(tmp_path, monkeypatch):
    """GK A (61) E2, P2: the status keeps the record's sha256; once the real filter record is rewritten
    with another design, the bundles written against the first read stale."""
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    run = _chosen_run(tmp_path, monkeypatch, hf.design(_site(**CHOSEN)))
    _written(run)
    for listing in (ce.psse_bundles, ce.powerfactory_bundles):
        assert listing("p")["stale"] is False
    before = ce.harmonic_filter_record_sha256(run)
    _write(run, hf.design(_site(**INDICATIVE)))
    assert ce.harmonic_filter_record_sha256(run) != before
    for listing, zipped in (
        (ce.psse_bundles, ce.psse_bundle_zip),
        (ce.powerfactory_bundles, ce.powerfactory_bundle_zip),
    ):
        out = listing("p")
        assert out["filter_note"] == ce.FILTER_EXPORT_STALE and out["stale"] is True
        assert zipped("p", "p2030_h9")[1] is True
        assert _zip_names(zipped("p", "p2030_h9")[0])[
            f"p2030_h9/{ce.FILTER_NOTE_FILE}"
        ].startswith(ce.FILTER_EXPORT_STALE + ".")


@pytest.mark.parametrize(
    "site,why",
    [
        (INDICATIVE, "indicative"),
        (NONE_NEEDED, "no filter needed"),
        (NO_PASS, "no passing set"),
    ],
)
def test_a_run_with_no_chosen_set_says_so_in_every_bundle(
    tmp_path, monkeypatch, site, why
):
    """GK A (61) E1, P3: no filter is written, and the note names the design's exact state."""
    d = hf.design(_site(**site))
    run = _chosen_run(tmp_path, monkeypatch, d)
    _written(run, branches=())
    assert ce.filter_state(d.rows) == why
    # with sources that have no inputs, or a limit not judged, the note names them, not the state alone
    said = f"{hf.NONE_KNOWN}drive. {hf.NO_SK_MAX}" if why == "indicative" else why
    note = f"no harmonic filter exported: the design chose no set ({said})"
    for listing, zipped in (
        (ce.psse_bundles, ce.psse_bundle_zip),
        (ce.powerfactory_bundles, ce.powerfactory_bundle_zip),
    ):
        assert listing("p")["filter_note"] == note
        assert _zip_names(zipped("p", "p2030_h9")[0])[
            f"p2030_h9/{ce.FILTER_NOTE_FILE}"
        ].startswith(note + ".")


def test_a_failed_design_says_so_with_its_reason_and_a_run_without_one_says_nothing(
    tmp_path,
):
    (tmp_path / ce.HARMONIC_FILTER_ERROR).write_text(
        json.dumps({"error": ce.FILTER_NO_SCAN})
    )
    assert ce.harmonic_filter_export_note(tmp_path) == (
        f"no harmonic filter exported: the filter design did not complete ({ce.FILTER_NO_SCAN})"
    )
    assert ce._filter_export_branches(tmp_path) == ((), "")
    assert ce.harmonic_filter_export_note(tmp_path / "missing") is None
    assert ce._filter_export_branches(tmp_path / "missing") == ((), "")


def test_the_bundles_read_the_chosen_set_with_the_record_it_was_read_with(tmp_path):
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    d = hf.design(_site(**CHOSEN))
    _write(tmp_path, d)
    branches, record = ce._filter_export_branches(tmp_path)
    chosen = d.rows.loc[d.rows["verdict"] == "chosen", "candidate"].iloc[0]
    mine = d.branches[d.branches["candidate"] == chosen]
    assert record == ce.harmonic_filter_record_sha256(tmp_path) != ""
    assert [b.name for b in branches] == [f"F{int(k)}" for k in mine["branch"]]
    assert [b.q_mvar for b in branches] == pytest.approx(list(mine["q_mvar"]))
    assert {b.bus for b in branches} == {
        d.rows.loc[d.rows["verdict"] == "chosen", "bus"].iloc[0]
    }


def test_a_priced_filter_whose_design_is_not_fresh_marks_the_schedule_stale(
    hub,  # noqa: F811
    monkeypatch,
):
    """Review #11: the schedule prices a chosen set only while its design reads fresh."""
    from services import equipment_schedule as es

    _publish(hub)
    _run(hub)
    real = es.build
    priced = es._row(kind="filter", asset="single-tuned filter, h 5", capex_eur=1.0)
    monkeypatch.setattr(
        es, "build", lambda *a, **k: {**real(*a, **k), "rows": [priced]}
    )
    assert es.for_project(hub)["stale"] is False
    for freshness in ("stale", "unknown"):
        monkeypatch.setattr(
            ce, "harmonic_filter_freshness", lambda *a, f=freshness: {"freshness": f}
        )
        assert es.for_project(hub)["stale"] is True, freshness
    # A filter that is not priced (no chosen set) never marks the schedule stale on its own.
    unpriced = es._row(kind="filter", asset="harmonic filters", quantity=0)
    other = es._row(kind="transformer", asset="TR1", capex_eur=1.0)
    monkeypatch.setattr(
        es, "build", lambda *a, **k: {**real(*a, **k), "rows": [unpriced, other]}
    )
    assert es.for_project(hub)["stale"] is False


def _republish_before_freshness(monkeypatch, run, seen):
    """GK A (61) H3-T: the filter record is rewritten (same content, other bytes) after the caller read its
    rows and before the real freshness check runs; ``seen`` collects what that check returns."""
    real = ce.harmonic_filter_freshness

    def republished(*a, **k):
        meta = run / ce.HARMONIC_FILTER_META
        meta.write_text(json.dumps(json.loads(meta.read_text()), indent=1))
        seen.append(real(*a, **k))
        return seen[-1]

    monkeypatch.setattr(ce, "harmonic_filter_freshness", republished)


def test_the_state_reads_unknown_when_the_run_changes_while_it_is_read(
    hub,  # noqa: F811
    monkeypatch,
):
    _publish(hub, harmonic_resonance_clearance_h=CLEARANCE)
    _run(hub)
    run = ce.campus_dir(hub) / "run"
    assert _filter(hub)["freshness"] == "fresh"
    seen = []
    _republish_before_freshness(monkeypatch, run, seen)
    f = _filter(hub)
    assert seen == [_unknown(ce.FILTER_RUN_CHANGED)]
    assert (f["freshness"], f["reason"]) == (
        "unknown",
        ce.FILTER_UNCHECKED.format("the run changed while it was read"),
    )


def test_the_schedule_never_reads_fresh_when_the_run_changes_while_it_is_read(
    hub,  # noqa: F811
    monkeypatch,
):
    from services import equipment_schedule as es

    _publish(hub, harmonic_resonance_clearance_h=CLEARANCE)
    _run(hub)
    run = ce.campus_dir(hub) / "run"
    real = es.build
    priced = es._row(kind="filter", asset="single-tuned filter, h 5", capex_eur=1.0)
    monkeypatch.setattr(
        es, "build", lambda *a, **k: {**real(*a, **k), "rows": [priced]}
    )
    assert es.for_project(hub)["stale"] is False
    seen = []
    _republish_before_freshness(monkeypatch, run, seen)
    assert es.for_project(hub)["stale"] is True
    assert seen == [_unknown(ce.FILTER_RUN_CHANGED)]


@pytest.mark.parametrize(
    "scan", [("error", "meta"), ()], ids=["scan error beside its record", "no scan"]
)
def test_a_scan_that_errored_or_left_no_record_designs_no_filter(
    tmp_path, monkeypatch, scan
):
    for name in scan:
        f = ce.HARMONIC_SCAN_ERROR if name == "error" else ce.HARMONIC_SCAN_META
        (tmp_path / f).write_text("{}")
    called = []
    monkeypatch.setattr(
        cs, "harmonic_filter_with_basis", lambda *a, **k: called.append(1)
    )
    ce._harmonic_filter(tmp_path, "generic_assumed", ())
    assert called == [] and ce._filter_error(tmp_path) == {"error": ce.FILTER_NO_SCAN}


def test_a_failure_is_logged_unless_refused_and_a_bare_one_is_named_by_its_type(
    tmp_path, monkeypatch, caplog
):
    (tmp_path / ce.HARMONIC_SCAN_META).write_text("{}")
    for exc, logged in ((ContractError("refused"), False), (ArithmeticError(), True)):

        def boom(*a, exc=exc, **k):
            raise exc

        monkeypatch.setattr(cs, "harmonic_filter_with_basis", boom)
        caplog.clear()
        with caplog.at_level("ERROR", logger=ce.logger.name):
            ce._harmonic_filter(tmp_path, "generic_assumed", ())
        assert bool(caplog.records) is logged
    assert ce._filter_error(tmp_path) == {"error": "ArithmeticError"}


def test_an_error_that_is_not_a_design_failure_is_not_swallowed(tmp_path, monkeypatch):
    """GK A (60) H2: the stage catches the named design and read errors only; a bug fails loudly, and
    leaves no staged directory."""
    (tmp_path / ce.HARMONIC_SCAN_META).write_text("{}")

    def bug(*a, **k):
        raise RuntimeError("a bug")

    monkeypatch.setattr(cs, "harmonic_filter_with_basis", bug)
    with pytest.raises(RuntimeError):
        ce._harmonic_filter(tmp_path, "generic_assumed", ())
    assert _staged_left(tmp_path) == []


@pytest.mark.parametrize("record", [{"error": 5}, {}, [1], "text"])
def test_an_error_file_of_the_wrong_shape_reads_as_unreadable(tmp_path, record):
    (tmp_path / ce.HARMONIC_FILTER_ERROR).write_text(json.dumps(record))
    assert ce._harmonic_filter_results(tmp_path) == {
        "error": ce.FILTER_UNREADABLE,
        "state": "error",
    }


def test_a_run_with_no_design_record_has_no_filter_results(tmp_path):
    assert ce._harmonic_filter_results(tmp_path) is None


def test_the_export_note_names_the_chosen_set_and_says_unknown_when_it_does_not_read(
    tmp_path,
):
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    _write(tmp_path, hf.design(_site(**CHOSEN)))
    branches_csv = tmp_path / cs.HARMONIC_FILTER_BRANCHES_CSV
    branches = pd.read_csv(branches_csv)
    rows = pd.read_csv(tmp_path / cs.HARMONIC_FILTER_CSV)
    chosen = rows.loc[rows["verdict"] == "chosen", "candidate"].iloc[0]
    mine = branches[branches["candidate"] == chosen]
    assert ce.harmonic_filter_export_note(tmp_path) == ce.FILTER_NOT_EXPORTED.format(
        n=len(mine), q=round(float(mine["q_mvar"].sum()), 3)
    )
    # A design that could not run names its error, whatever tables are left (GK A (61) E1).
    (tmp_path / ce.HARMONIC_FILTER_ERROR).write_text(json.dumps({"error": "x"}))
    assert ce.harmonic_filter_export_note(tmp_path) == (
        "no harmonic filter exported: the filter design did not complete (x)"
    )
    (tmp_path / ce.HARMONIC_FILTER_ERROR).unlink()
    # The chosen set has no branch, or a branch whose Mvar is not finite: unknown.
    branches[branches["candidate"] != chosen].to_csv(branches_csv, index=False)
    assert ce.harmonic_filter_export_note(tmp_path) == ce.FILTER_EXPORT_UNKNOWN
    inf = branches.copy()
    inf.loc[inf["candidate"] == chosen, "q_mvar"] = float("inf")
    inf.to_csv(branches_csv, index=False)
    assert ce.harmonic_filter_export_note(tmp_path) == ce.FILTER_EXPORT_UNKNOWN


def _project(folder):
    """A project row stored in ``folder``: no template marker and no study chain, so nothing for the EMT packs."""
    return SimpleNamespace(name="p", storage_path=str(folder))


def test_both_bundle_steps_write_the_chosen_set_and_record_it(tmp_path, monkeypatch):
    """The real PSS/E and PowerFactory steps pass the chosen set to their writers and record it, with the
    filter record they read, in their status (GK A (61) E2)."""
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    d = hf.design(_site(**CHOSEN))
    run = tmp_path / "run"
    run.mkdir()
    _write(run, d)
    record = ce.harmonic_filter_record_sha256(run)
    got = {}

    class _Bundle:
        def __init__(self, name):
            self.path = run / name

    def psse(run_dir, hours, *, filter_branches=(), **kw):
        got["psse"] = filter_branches
        return [_Bundle("p2030_h9")]

    def pf(run_dir, hours, *, filter_branches=()):
        got["pf"] = filter_branches
        return [run / "p2030_h9"]

    monkeypatch.setattr(ce.cs, "island_hours", lambda r: [(2030, 9)])
    monkeypatch.setattr(
        ce.cs, "load_run_campus", lambda r: type("C", (), {"plant": None})()
    )
    monkeypatch.setattr(ce.cs, "psse_campus", psse)
    monkeypatch.setattr(ce.cs, "powerfactory_campus", pf)
    ce._psse_bundles(run, _project(tmp_path))
    ce._powerfactory_bundles(run)
    branches, _ = ce._filter_export_branches(run)
    assert got["psse"] == got["pf"] == branches and branches
    for status in (ce.PSSE_STATUS_FILE, ce.POWERFACTORY_STATUS_FILE):
        written = json.loads((run / status).read_text())
        assert written["bundles"] == ["p2030_h9"]
        assert written[ce.FILTER_STATUS_KEY] == {
            "branches": [b.name for b in branches],
            "record_sha256": record,
        }


def test_a_bundle_of_a_run_without_a_filter_design_zips_with_no_note(
    tmp_path, monkeypatch
):
    """A run from before the design was a stage lists no note, and its zip holds only the bundle's files."""
    run = _chosen_run(tmp_path, monkeypatch, hf.design(_site(**INDICATIVE)))
    for name in (*ce.HARMONIC_FILTER_FILES, ce.HARMONIC_FILTER_META):
        (run / name).unlink()
    for listing, zipped in (
        (ce.psse_bundles, ce.psse_bundle_zip),
        (ce.powerfactory_bundles, ce.powerfactory_bundle_zip),
    ):
        assert "filter_note" not in listing("p")
        assert _zip_names(zipped("p", "p2030_h9")[0]) == {"p2030_h9/case.txt": "x"}


@pytest.mark.parametrize("field", ["branch", "q_mvar"])
def test_a_chosen_set_that_does_not_read_is_recorded_by_both_bundle_steps(
    tmp_path, monkeypatch, field
):
    """GK A (61) P1: a malformed branch record in the chosen design is a recorded error naming the field in
    each bundle step's status, never an exception that fails the run."""
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    d = hf.design(_site(**CHOSEN))
    run = tmp_path / "run"
    run.mkdir()
    _write(run, d)
    real = ce._harmonic_filter_results(run)
    assert real["state"] == "chosen"
    chosen = real["rows"][[r.get("verdict") for r in real["rows"]].index("chosen")]
    bad = [dict(b) for b in real["branches"]]
    for b in bad:
        if b.get("candidate") == chosen["candidate"]:
            del b[field]
            break
    monkeypatch.setattr(
        ce, "_harmonic_filter_results", lambda r: {**real, "branches": bad}
    )
    monkeypatch.setattr(ce.cs, "island_hours", lambda r: [(2030, 9)])
    monkeypatch.setattr(
        ce.cs, "load_run_campus", lambda r: type("C", (), {"plant": None})()
    )
    monkeypatch.setattr(ce.cs, "psse_campus", lambda *a, **k: pytest.fail("written"))
    monkeypatch.setattr(
        ce.cs, "powerfactory_campus", lambda *a, **k: pytest.fail("written")
    )
    ce._psse_bundles(run, _project(tmp_path))
    ce._powerfactory_bundles(run)
    for status in (ce.PSSE_STATUS_FILE, ce.POWERFACTORY_STATUS_FILE):
        (error,) = json.loads((run / status).read_text()).values()
        assert error.startswith("harmonic filter export: ") and field in error
        assert set(json.loads((run / status).read_text())) == {"error"}


def test_a_chosen_set_that_does_not_read_lists_as_unknown(tmp_path, monkeypatch):
    """GK A (61) P1: the bundle listings' note reads the set as the steps do, so a malformed branch record
    lists as not known instead of failing the listing."""
    from tests.test_equipment_schedule_harmonic_filter import CHOSEN

    run = _chosen_run(tmp_path, monkeypatch, hf.design(_site(**CHOSEN)))
    _written(run)
    real = ce._harmonic_filter_results(run)
    bad = [{k: v for k, v in b.items() if k != "q_mvar"} for b in real["branches"]]
    monkeypatch.setattr(
        ce, "_harmonic_filter_results", lambda r: {**real, "branches": bad}
    )
    for listing in (ce.psse_bundles, ce.powerfactory_bundles):
        assert listing("p")["filter_note"] == ce.FILTER_EXPORT_UNKNOWN
