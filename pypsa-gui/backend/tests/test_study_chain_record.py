"""The study-chain stage record (DC chain 01): schema and fingerprint freshness.

Spec: `.scratch/dc-template-study-chain/spec.md` §2.2. Pure: no project on disk.
"""
from __future__ import annotations

import datetime as dt

import pytest

from services.study_chain import record as R

T0 = dt.datetime(2026, 12, 3, tzinfo=dt.timezone.utc)
LEDGER = [
    {"item": "it_load_mw", "value": 10, "unit": "MW", "source": "assumed"},
    {"item": "pue", "value": 1.3, "source": "template"},
]


def _run(records, stage, ledger=LEDGER, **kw):
    kw.setdefault("status", R.DONE)
    records[stage] = R.build_record(stage, ledger=ledger, records=records, now=T0, **kw)
    return records[stage]


def _chain(ledger=LEDGER):
    """Every stage done; `inputs` read the IT load, `load` read the PUE."""
    recs: dict = {}
    _run(recs, "inputs", ledger, ledger_items=["it_load_mw"],
         artefacts=[{"kind": "table", "id": "gaps-1"}])
    _run(recs, "load", ledger, ledger_items=["pue"],
         artefacts=[{"kind": "series", "id": "load-1"}])
    for stage in R.STAGES[2:]:
        _run(recs, stage, ledger, artefacts=[{"kind": "run", "id": f"{stage}-1"}])
    return recs


def _status(rows):
    return {r["stage"]: r["status"] for r in rows}


def test_stage_graph_is_ordered_and_acyclic():
    seen: set = set()
    for stage in R.STAGES:
        assert set(R.UPSTREAM[stage]) <= seen, stage
        seen.add(stage)
    assert set(R.UPSTREAM) == set(R.STAGES) == set(R.STAGE_LABELS)


def test_no_record_reads_not_run():
    rows = R.evaluate({}, LEDGER)
    assert [r["stage"] for r in rows] == list(R.STAGES)
    assert set(_status(rows).values()) == {R.NOT_RUN}
    assert all(r["record"] is None for r in rows)


def test_a_fresh_chain_is_done():
    assert set(_status(R.evaluate(_chain(), LEDGER)).values()) == {R.DONE}


def test_a_ledger_edit_marks_the_reader_and_everything_downstream_out_of_date():
    recs = _chain()
    edited = [dict(LEDGER[0]), dict(LEDGER[1], value=1.4)]
    rows = R.evaluate(recs, edited)
    st = _status(rows)
    # `load` read the PUE; inputs and ram (not downstream of load) stay done.
    assert st["inputs"] == st["ram"] == R.DONE
    for stage in ("load", "time_base", "planning", "dispatch", "dynamics", "report"):
        assert st[stage] == R.OUT_OF_DATE, stage
    by = {r["stage"]: r for r in rows}
    assert by["load"]["stale_because"] == ["ledger:pue"]
    assert by["time_base"]["stale_because"] == ["upstream:load:out_of_date"]


def test_out_of_date_keeps_every_artefact():
    recs = _chain()
    rows = R.evaluate(recs, [dict(LEDGER[0], value=12), LEDGER[1]])
    assert set(_status(rows).values()) == {R.OUT_OF_DATE}
    for r in rows:
        assert r["record"]["artefacts"] == recs[r["stage"]]["artefacts"]


def test_a_removed_or_added_ledger_row_counts_as_a_change():
    recs = _chain()
    assert _status(R.evaluate(recs, LEDGER[1:]))["inputs"] == R.OUT_OF_DATE
    recs2: dict = {}
    _run(recs2, "inputs", ledger_items=["new_row"])
    assert _status(R.evaluate(recs2, LEDGER))["inputs"] == R.DONE
    with_row = LEDGER + [{"item": "new_row", "value": 1}]
    assert _status(R.evaluate(recs2, with_row))["inputs"] == R.OUT_OF_DATE


def test_an_unread_ledger_row_changes_nothing():
    recs = _chain()
    more = LEDGER + [{"item": "unrelated", "value": 3}]
    assert set(_status(R.evaluate(recs, more)).values()) == {R.DONE}


def test_rerunning_upstream_marks_downstream_until_it_reruns():
    recs = _chain()
    _run(recs, "planning", artefacts=[{"kind": "run", "id": "planning-2"}])
    st = _status(R.evaluate(recs, LEDGER))
    assert st["planning"] == R.DONE
    assert st["dispatch"] == st["dynamics"] == st["report"] == R.OUT_OF_DATE
    by = {r["stage"]: r for r in R.evaluate(recs, LEDGER)}
    assert by["dispatch"]["stale_because"] == ["upstream:planning:changed"]
    for stage in ("dispatch", "dynamics", "report"):
        _run(recs, stage)
    assert set(_status(R.evaluate(recs, LEDGER)).values()) == {R.DONE}


@pytest.mark.parametrize("upstream_status", [R.RUNNING, R.FAILED])
def test_an_unsettled_upstream_marks_downstream(upstream_status):
    recs = _chain()
    _run(recs, "ram", status=upstream_status, reason="solver stopped",
         artefacts=None)
    st = _status(R.evaluate(recs, LEDGER))
    assert st["ram"] == upstream_status
    assert st["planning"] == R.OUT_OF_DATE


def test_a_skipped_upstream_settles_its_downstream():
    recs: dict = {}
    _run(recs, "inputs")
    _run(recs, "ram", status=R.SKIPPED, reason="no RAM data")
    _run(recs, "load")
    _run(recs, "time_base")
    _run(recs, "planning")
    st = _status(R.evaluate(recs, LEDGER))
    assert st["ram"] == R.SKIPPED
    assert st["planning"] == R.DONE


def test_a_downstream_run_before_its_upstream_is_out_of_date():
    recs: dict = {}
    _run(recs, "load")
    rows = {r["stage"]: r for r in R.evaluate(recs, LEDGER)}
    assert rows["load"]["status"] == R.OUT_OF_DATE
    assert rows["load"]["stale_because"] == ["upstream:inputs:not_run"]


def test_a_rerun_without_new_artefacts_keeps_the_old_ones():
    recs = _chain()
    _run(recs, "load", status=R.RUNNING, artefacts=None)
    assert recs["load"]["artefacts"] == [{"kind": "series", "id": "load-1"}]
    _run(recs, "load", artefacts=[])
    assert recs["load"]["artefacts"] == []


def test_record_round_trips_and_pins_its_inputs():
    recs = _chain()
    rec = recs["load"]
    assert R.validate(rec) == rec
    assert rec["inputs"]["ledger"] == {"pue": R.ledger_fingerprint(LEDGER[1])}
    assert rec["inputs"]["upstream"] == {"inputs": R.record_fingerprint(recs["inputs"])}
    assert rec["ran_at"] == "2026-12-03T00:00:00+00:00"


def test_full_record_fields_validate():
    rec = R.validate({
        "stage": "ram", "status": "done", "ran_at": "2026-12-03T00:00:00+00:00",
        "inputs": {"ledger": {"mtbf": "ab"}, "upstream": {"inputs": "cd"}},
        "artefacts": [{"kind": "table", "id": "rbd-1", "label": "RBD"}],
        "assumptions": [{"item": "mtbf", "provenance": "library", "moves_result": True,
                         "value": 8760, "unit": "h", "source": "IEEE 493"}],
        "constraints_out": [
            {"key": "gfm_mva_min", "direction": "floor", "value": 5, "source": "rbd"},
            {"key": "derate", "direction": "derate", "value": 0.97,
             "target": "gas_unit", "source": "rbd"},
        ],
    })
    assert rec["assumptions"][0]["moves_result"] is True
    assert rec["constraints_out"][1]["target"] == "gas_unit"
    assert rec["reason"] is None


@pytest.mark.parametrize("patch, words", [
    ({"stage": "nope"}, "stage must be"),
    ({"status": "out_of_date"}, "stored status"),
    ({"status": "not_run"}, "stored status"),
    ({"status": "skipped"}, "reason"),
    ({"status": "failed", "reason": " "}, "reason"),
    ({"artefacts": [{"kind": "blob", "id": "x"}]}, "artefact kind"),
    ({"artefacts": [{"kind": "run", "id": ""}]}, "artefact id"),
    ({"assumptions": [{"item": "a", "provenance": "guess", "moves_result": True}]}, "provenance"),
    ({"assumptions": [{"item": "a", "provenance": "user", "moves_result": "yes"}]}, "moves_result"),
    ({"constraints_out": [{"key": "made_up", "direction": "floor", "value": 1,
                           "source": "s"}]}, "neither"),
    ({"constraints_out": [{"key": "import_cap_mw", "direction": "floor", "value": 1,
                           "source": "s"}]}, "moves 'upper'"),
    ({"constraints_out": [{"key": "derate", "direction": "derate", "value": 1,
                           "source": "s"}]}, "target"),
    ({"constraints_out": [{"key": "p_floor_mw", "direction": "floor", "value": True,
                           "source": "s"}]}, "number"),
    ({"inputs": {"upstream": {"dispatch": "x"}}}, "not upstream"),
    ({"inputs": {"ledger": {"a": 3}}}, "fingerprint"),
])
def test_schema_refuses(patch, words):
    base = {"stage": "load", "status": "done"}
    with pytest.raises(R.StageRecordError, match=words):
        R.validate({**base, **patch})


@pytest.mark.parametrize("source, prov", [
    ("assumed", "assumed"), ("demo", "assumed"), ("illustrative", "assumed"),
    (None, "assumed"), ("user", "user"), ("Entered", "user"), ("observed", "measured"),
    ("sourced", "library"), ("pack", "library"), ("template", "library"),
    ("imported", "imported"),
])
def test_ledger_source_maps_to_provenance(source, prov):
    assert R.provenance_of(source) == prov
