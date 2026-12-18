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

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.schema.contracts import ContractError
from gridspine.static import harmonic_filter as hf
from services import campus_electrical_service as ce
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures
from tests.test_campus_scan_and_grid_code_since_run import CLEARANCE, _publish, _run
from tests.test_equipment_schedule_harmonic_filter import INDICATIVE, _site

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
    # The hub campus declares no harmonic source and no resonance flags: not evaluated, with the reason.
    assert f["state"] == hf.NOT_EVALUATED and (f["freshness"], f["changed"]) == (
        "fresh",
        [],
    )
    assert [r["note"] for r in f["rows"]] == [
        f"not evaluated: IEEE 519 is unknown ({hf.NO_SOURCE}) and no resonance flags"
    ]
    assert f["label"] == hf.LABEL and f["branches"] == [] and f["envelope"] == []
    meta = json.loads((run / ce.HARMONIC_FILTER_META).read_text())
    assert set(meta["files"]) == set(ce.HARMONIC_FILTER_FILES)
    assert (
        meta["basis"]["limit_h"] == 0.5
        and meta["basis"]["settings"] == cs._filter_settings()
    )
    assert not (run / ce.HARMONIC_FILTER_ERROR).exists() and _staged_left(run) == []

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

    # No grid-code record of the run, or a basis that cannot be read now: unknown, never fresh.
    profile_used = (run / ce.PROFILE_USED_FILE).read_text()
    (run / ce.PROFILE_USED_FILE).unlink()
    assert ce.harmonic_filter_freshness(hub, run) == {
        "freshness": "unknown",
        "changed": [],
    }
    (run / ce.PROFILE_USED_FILE).write_text(profile_used)
    ce._FILTER_BASIS_CACHE.clear()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            cs,
            "harmonic_filter_basis",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")),
        )
        assert ce.harmonic_filter_freshness(hub, run) == {
            "freshness": "unknown",
            "changed": [],
        }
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


def test_without_this_runs_scan_no_filter_is_designed_and_the_run_completes(
    hub,  # noqa: F811
    monkeypatch,
):
    _publish(hub)

    def refuse(*a, **k):
        raise ContractError("no scan")

    monkeypatch.setattr(cs, "harmonic_scan_campus", refuse)
    _run(hub)
    f = _filter(hub)
    assert f == {"error": ce.FILTER_NO_SCAN, "state": "error"}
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
        raise RuntimeError("engine failed")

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


def test_an_indicative_set_is_shown_with_its_note_only(tmp_path):
    """W1: no branch, re-scan or envelope figures of an unknown set reach the results."""
    d = hf.design(_site(**INDICATIVE))
    run = tmp_path
    for name, df in zip(
        ce.HARMONIC_FILTER_FILES, (d.rows, d.branches, d.scan, d.envelope)
    ):
        df.to_csv(run / name, index=False)
    (run / ce.HARMONIC_FILTER_META).write_text(
        json.dumps({"state": ce.filter_state(d.rows), "label": hf.LABEL})
    )
    out = ce._harmonic_filter_results(run)
    assert out["state"] == "indicative"
    unknown = set(d.rows.loc[d.rows["verdict"] == "unknown", "candidate"])
    shown = [r for r in out["rows"] if r["candidate"] in unknown]
    assert shown and all(set(r) == set(ce.FILTER_INDICATIVE_SHOWN) for r in shown)
    assert all(hf.INDICATIVE in r["note"] for r in shown)
    assert not [r for r in out["branches"] + out["scan"] if r["candidate"] in unknown]
    others = [r for r in out["rows"] if r["candidate"] not in unknown]
    assert others and all(set(r) >= set(hf.COLUMNS) for r in others)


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
    for name, df in zip(
        ce.HARMONIC_FILTER_FILES,
        (design.rows, design.branches, design.scan, design.envelope),
    ):
        df.to_csv(run / name, index=False)
    (run / ce.HARMONIC_FILTER_META).write_text(
        json.dumps({"state": ce.filter_state(design.rows)})
    )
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


def test_every_export_of_a_run_with_a_chosen_set_notes_the_filter_is_not_exported(
    tmp_path, monkeypatch
):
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


@pytest.mark.parametrize("site", [INDICATIVE, dict(spectrum="5: 8, 7: 6")])
def test_a_run_with_no_chosen_set_exports_no_filter_note(tmp_path, monkeypatch, site):
    _chosen_run(tmp_path, monkeypatch, hf.design(_site(**site)))
    for listing, zipped in (
        (ce.psse_bundles, ce.psse_bundle_zip),
        (ce.powerfactory_bundles, ce.powerfactory_bundle_zip),
    ):
        assert "filter_note" not in listing("p")
        assert f"p2030_h9/{ce.FILTER_NOTE_FILE}" not in _zip_names(
            zipped("p", "p2030_h9")[0]
        )


def test_a_failed_design_exports_no_filter_note(tmp_path):
    (tmp_path / ce.HARMONIC_FILTER_ERROR).write_text("{}")
    assert ce.harmonic_filter_export_note(tmp_path) is None
    assert ce.harmonic_filter_export_note(tmp_path / "missing") is None
