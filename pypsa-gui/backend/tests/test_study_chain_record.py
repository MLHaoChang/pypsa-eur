"""The study-chain stage record (DC chain 01): schema and fingerprint freshness.

Spec: `.scratch/dc-template-study-chain/spec.md` §2.2. Pure: no project on disk.
"""

from __future__ import annotations

import datetime as dt

import pytest

from services.study_chain import record as R

T0 = dt.datetime(2026, 12, 3, tzinfo=dt.UTC)
NET = "net-a"
LEDGER = [
    {
        "item": "IT load",
        "value": 10,
        "unit": "MW",
        "source": "assumed",
        "component": "Load",
        "entity": "dc",
        "field": "p_set",
    },
    {"item": "PUE", "value": 1.3, "source": "template"},
]
IT = R.ledger_key(LEDGER[0])
PUE = R.ledger_key(LEDGER[1])


def _run(records, stage, ledger=LEDGER, **kw):
    kw.setdefault("status", R.DONE)
    if stage in R.READS_NETWORK and kw["status"] == R.DONE:
        kw.setdefault("network_fingerprint", NET)
    records[stage] = R.build_record(stage, ledger=ledger, records=records, now=T0, **kw)
    return records[stage]


def _chain(ledger=LEDGER):
    """Every stage done; `inputs` read the IT load, `load` read the PUE."""
    recs: dict = {}
    _run(
        recs,
        "inputs",
        ledger,
        ledger_keys=[IT],
        artefacts=[{"kind": "table", "id": "gaps-1"}],
    )
    _run(
        recs,
        "load",
        ledger,
        ledger_keys=[PUE],
        artefacts=[{"kind": "series", "id": "load-1"}],
    )
    for stage in R.STAGES[2:]:
        _run(recs, stage, ledger, artefacts=[{"kind": "run", "id": f"{stage}-1"}])
    return recs


def _eval(recs, ledger=LEDGER, net=NET, attempts=None):
    return R.evaluate(recs, ledger, network_fingerprint=net, attempts=attempts)


def _status(rows):
    return {r["stage"]: r["status"] for r in rows}


def _fresh(rows):
    return {r["stage"]: r["freshness"] for r in rows}


def test_stage_graph_is_ordered_and_acyclic():
    seen: set = set()
    for stage in R.STAGES:
        assert set(R.UPSTREAM[stage]) <= seen, stage
        seen.add(stage)
    assert set(R.UPSTREAM) == set(R.STAGES) == set(R.STAGE_LABELS)
    assert R.READS_NETWORK < set(R.STAGES)
    assert "inputs" not in R.READS_NETWORK and "report" not in R.READS_NETWORK


def test_no_record_reads_not_run():
    rows = _eval({})
    assert [r["stage"] for r in rows] == list(R.STAGES)
    assert set(_status(rows).values()) == {R.NOT_RUN}
    assert all(r["record"] is None and r["freshness"] is None for r in rows)


def test_a_fresh_chain_is_done_and_fresh():
    rows = _eval(_chain())
    assert set(_status(rows).values()) == {R.DONE}
    assert set(_fresh(rows).values()) == {R.FRESH}
    assert all(r["stale_because"] == [] for r in rows)


def test_a_ledger_edit_marks_the_reader_and_everything_downstream_out_of_date():
    recs = _chain()
    rows = _eval(recs, [LEDGER[0], dict(LEDGER[1], value=1.4)])
    st = _status(rows)
    # `load` read the PUE; inputs and ram (not downstream of load) stay done.
    assert st["inputs"] == st["ram"] == R.DONE
    for stage in ("load", "time_base", "planning", "dispatch", "dynamics", "report"):
        assert st[stage] == R.OUT_OF_DATE, stage
        assert _fresh(rows)[stage] == R.STALE
    by = {r["stage"]: r for r in rows}
    assert by["load"]["stale_because"] == [f"ledger:{PUE}"]
    assert by["time_base"]["stale_because"] == ["upstream:load:out_of_date"]


def test_out_of_date_keeps_every_record_and_artefact():
    recs = _chain()
    rows = _eval(recs, [dict(LEDGER[0], value=12), LEDGER[1]])
    assert set(_status(rows).values()) == {R.OUT_OF_DATE}
    for r in rows:
        assert r["record"] == recs[r["stage"]]
        assert r["record"]["artefacts"]


def test_a_reworded_row_stays_fresh():
    """C3: the key is the model field (or the row's own key), and the
    fingerprint covers the value fields, not the wording."""
    reworded = [
        dict(
            LEDGER[0],
            item="IT load (critical)",
            label="Critical IT load",
            note="new note",
        ),
        dict(LEDGER[1], note="checked"),
    ]
    assert set(_fresh(_eval(_chain(), reworded)).values()) == {R.FRESH}


def test_ledger_key_prefers_key_then_field_then_item():
    assert R.ledger_key({"key": "k1", "field": "f", "item": "i"}) == "key:k1"
    assert (
        R.ledger_key(
            {"field": "p_set", "entity": "dc", "component": "Load", "item": "x"}
        )
        == "field:Load/dc/p_set"
    )
    assert R.ledger_key({"field": "p_set"}) == "field://p_set"
    assert R.ledger_key({"item": "PUE"}) == "item:PUE"
    assert R.ledger_key({"value": 1}) is None
    assert R.ledger_index(None) == {}
    assert set(R.ledger_index(LEDGER + [{"value": 1}, "junk"])) == {IT, PUE}


def test_a_removed_or_added_ledger_row_counts_as_a_change():
    recs = _chain()
    assert _status(_eval(recs, LEDGER[1:]))["inputs"] == R.OUT_OF_DATE
    recs2: dict = {}
    _run(recs2, "inputs", ledger_keys=["item:new row"])
    assert _status(_eval(recs2))["inputs"] == R.DONE
    with_row = LEDGER + [{"item": "new row", "value": 1}]
    assert _status(_eval(recs2, with_row))["inputs"] == R.OUT_OF_DATE


def test_an_unread_ledger_row_changes_nothing():
    more = LEDGER + [{"item": "unrelated", "value": 3}]
    assert set(_status(_eval(_chain(), more)).values()) == {R.DONE}


def test_a_network_edit_with_no_ledger_change_marks_network_readers():
    """C2: inputs reads only the ledger, so it stays; every network reader
    and the report downstream go out of date."""
    rows = _eval(_chain(), net="net-b")
    st = _status(rows)
    assert st["inputs"] == R.DONE
    assert {st[s] for s in R.STAGES if s != "inputs"} == {R.OUT_OF_DATE}
    by = {r["stage"]: r for r in rows}
    assert by["load"]["stale_because"] == ["network"]
    assert by["report"]["stale_because"] == [
        f"upstream:{u}:out_of_date" for u in R.UPSTREAM["report"] if u != "inputs"
    ]


def test_an_uncompared_network_reads_unknown_never_fresh_never_stale():
    """B4: no current fingerprint → network readers and everything below them
    read unknown; inputs (no network pinned) stays fresh."""
    rows = _eval(_chain(), net=None)
    assert _status(rows) == {s: R.DONE for s in R.STAGES}
    fr = _fresh(rows)
    assert fr["inputs"] == R.FRESH
    assert {fr[s] for s in R.STAGES if s != "inputs"} == {R.UNKNOWN}


def test_a_stale_ledger_beats_an_unknown_network():
    rows = _eval(_chain(), [LEDGER[0], dict(LEDGER[1], value=2)], net=None)
    assert _status(rows)["load"] == R.OUT_OF_DATE
    assert _fresh(rows)["ram"] == R.UNKNOWN


def test_rerunning_upstream_marks_downstream_until_it_reruns():
    recs = _chain()
    _run(recs, "planning", artefacts=[{"kind": "run", "id": "planning-2"}])
    rows = {r["stage"]: r for r in _eval(recs)}
    assert rows["planning"]["status"] == R.DONE
    for stage in ("dispatch", "dynamics", "report"):
        assert rows[stage]["status"] == R.OUT_OF_DATE
    assert rows["dispatch"]["stale_because"] == ["upstream:planning:changed"]
    for stage in ("dispatch", "dynamics", "report"):
        _run(recs, stage)
    assert set(_status(_eval(recs)).values()) == {R.DONE}


@pytest.mark.parametrize(
    "upstream, taints",
    [
        ("done", False),
        ("skipped", False),
        ("not_run", True),
        ("running", True),
        ("failed", True),
        ("out_of_date", True),
    ],
)
def test_each_upstream_status_settles_or_taints(upstream, taints):
    """C4: the six statuses an upstream can have, against one downstream."""
    recs: dict = {}
    _run(recs, "inputs", ledger_keys=[IT])
    attempts: dict = {}
    if upstream == "skipped":
        _run(recs, "ram", status=R.SKIPPED, reason="no failure data")
    elif upstream in ("done", "running", "failed", "out_of_date"):
        _run(recs, "ram")
    if upstream in ("running", "failed"):
        attempts["ram"] = R.build_attempt(upstream, reason="solver stopped", now=T0)
    _run(recs, "load")
    _run(recs, "time_base")
    _run(recs, "planning")
    net = "net-b" if upstream == "out_of_date" else NET
    if upstream == "out_of_date":
        # Only ram is moved: re-pin the others to the new network.
        for stage in ("load", "time_base"):
            _run(recs, stage, network_fingerprint=net)
        _run(recs, "planning", network_fingerprint=net)
    rows = {r["stage"]: r for r in _eval(recs, net=net, attempts=attempts)}
    assert rows["ram"]["status"] == upstream
    assert rows["planning"]["status"] == (R.OUT_OF_DATE if taints else R.DONE)
    if taints:
        assert rows["planning"]["stale_because"] == [f"upstream:ram:{upstream}"]


def test_an_attempt_keeps_the_last_record():
    """B5: a failed rerun keeps the previous record and its artefacts."""
    recs = _chain()
    attempts = {"load": R.build_attempt(R.FAILED, reason="solver error", now=T0)}
    rows = {r["stage"]: r for r in _eval(recs, attempts=attempts)}
    assert rows["load"]["status"] == R.FAILED
    assert rows["load"]["record"] == recs["load"]
    assert rows["load"]["attempt"]["reason"] == "solver error"
    assert rows["time_base"]["status"] == R.OUT_OF_DATE


def test_a_running_first_attempt_has_no_record():
    rows = {
        r["stage"]: r
        for r in _eval({}, attempts={"inputs": R.build_attempt(R.RUNNING)})
    }
    assert rows["inputs"]["status"] == R.RUNNING
    assert rows["inputs"]["record"] is None
    assert rows["inputs"]["attempt"]["reason"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"stage": "load", "status": "bogus"},
        "not a record",
        {
            "stage": "inputs",
            "status": "done",
            "ran_at": "2026-12-03T00:00:00+00:00",
            "inputs": {},
        },  # filed under load
    ],
)
def test_an_unreadable_record_is_typed_and_taints_downstream(bad):
    """B3/C6: a malformed entry reads `unreadable` with the problem named,
    never as no record."""
    recs = _chain()
    recs["load"] = bad
    rows = {r["stage"]: r for r in _eval(recs)}
    assert rows["load"]["status"] == R.UNREADABLE
    assert rows["load"]["problem"]
    assert rows["load"]["record"] is None
    assert rows["time_base"]["status"] == R.OUT_OF_DATE
    assert rows["time_base"]["stale_because"] == ["upstream:load:unreadable"]
    assert rows["ram"]["status"] == R.DONE


def test_an_unreadable_attempt_is_typed():
    rows = {
        r["stage"]: r for r in _eval(_chain(), attempts={"ram": {"status": "failed"}})
    }
    assert rows["ram"]["status"] == R.UNREADABLE
    assert (
        rows["ram"]["problem"] == "the stored attempt does not fit the attempt schema"
    )


def test_a_skipped_stage_need_not_pin_the_network():
    recs: dict = {}
    _run(recs, "inputs")
    rec = _run(recs, "ram", status=R.SKIPPED, reason="no data")
    assert rec["inputs"]["network"] is None
    assert _fresh(_eval(recs, net=None))["ram"] == R.FRESH


def test_record_round_trips_and_pins_its_inputs():
    recs = _chain()
    rec = recs["load"]
    assert R.validate(rec) == rec
    assert rec["inputs"]["ledger"] == {PUE: R.ledger_fingerprint(LEDGER[1])}
    assert rec["inputs"]["upstream"] == {"inputs": R.record_fingerprint(recs["inputs"])}
    assert rec["inputs"]["network"] == NET
    assert rec["ran_at"] == "2026-12-03T00:00:00+00:00"
    assert recs["inputs"]["inputs"]["network"] is None


def test_full_record_fields_validate():
    rec = R.validate(
        {
            "stage": "ram",
            "status": "done",
            "ran_at": "2026-12-03T00:00:00+00:00",
            "inputs": {
                "ledger": {"item:mtbf": "ab"},
                "network": "n",
                "upstream": {"inputs": "cd"},
            },
            "artefacts": [{"kind": "table", "id": "rbd-1", "label": "RBD"}],
            "assumptions": [
                {
                    "item": "mtbf",
                    "provenance": "library",
                    "moves_result": True,
                    "value": 8760,
                    "unit": "h",
                    "source": "IEEE 493",
                }
            ],
            "constraints_out": [
                {
                    "key": "gfm_mva_min",
                    "direction": "floor",
                    "value": 5,
                    "source": "rbd",
                },
                {
                    "key": "derate",
                    "direction": "derate",
                    "value": 0.97,
                    "target": "gas_unit",
                    "source": "rbd",
                },
            ],
        }
    )
    assert rec["assumptions"][0]["moves_result"] is True
    assert rec["assumptions"][0]["source"] == "IEEE 493"
    assert rec["artefacts"][0]["label"] == "RBD"
    assert rec["constraints_out"][1]["target"] == "gas_unit"
    assert "target" not in rec["constraints_out"][0]
    assert rec["reason"] is None


_OK = {
    "stage": "load",
    "status": "done",
    "ran_at": "2026-12-03T00:00:00+00:00",
    "inputs": {"network": "n"},
}


@pytest.mark.parametrize(
    "patch, words",
    [
        ({"stage": "nope"}, "stage must be"),
        ({"status": "out_of_date"}, "record's status"),
        ({"status": "running"}, "record's status"),
        ({"status": "failed", "reason": "x"}, "record's status"),
        ({"status": "skipped"}, "reason"),
        ({"status": "skipped", "reason": " "}, "reason"),
        ({"ran_at": None}, "ran_at"),
        ({"ran_at": "yesterday"}, "ISO 8601"),
        ({"inputs": None}, "inputs must be"),
        ({"inputs": {}}, "network fingerprint"),
        ({"stage": "inputs", "inputs": {"network": 3}}, "network fingerprint"),
        ({"artefacts": [{"kind": "blob", "id": "x"}]}, "artefact kind"),
        ({"artefacts": [{"kind": "run", "id": ""}]}, "artefact id"),
        ({"artefacts": [{"kind": "run", "id": "x", "label": ""}]}, "artefact label"),
        ({"artefacts": ["x"]}, "artefact must"),
        (
            {
                "assumptions": [
                    {"item": "a", "provenance": "guess", "moves_result": True}
                ]
            },
            "provenance",
        ),
        (
            {
                "assumptions": [
                    {"item": "a", "provenance": "user", "moves_result": "yes"}
                ]
            },
            "moves_result",
        ),
        (
            {"assumptions": [{"item": "", "provenance": "user", "moves_result": True}]},
            "assumption item",
        ),
        ({"assumptions": [3]}, "assumption must"),
        (
            {
                "constraints_out": [
                    {"key": "made_up", "direction": "floor", "value": 1, "source": "s"}
                ]
            },
            "neither",
        ),
        (
            {
                "constraints_out": [
                    {
                        "key": "import_cap_mw",
                        "direction": "floor",
                        "value": 1,
                        "source": "s",
                    }
                ]
            },
            "moves upper",
        ),
        (
            {
                "constraints_out": [
                    {"key": "derate", "direction": "derate", "value": 1, "source": "s"}
                ]
            },
            "target",
        ),
        (
            {
                "constraints_out": [
                    {
                        "key": "derate",
                        "direction": "floor",
                        "value": 1,
                        "target": "t",
                        "source": "s",
                    }
                ]
            },
            "derate's direction",
        ),
        (
            {
                "constraints_out": [
                    {
                        "key": "p_floor_mw",
                        "direction": "floor",
                        "value": True,
                        "source": "s",
                    }
                ]
            },
            "number",
        ),
        (
            {
                "constraints_out": [
                    {
                        "key": "p_floor_mw",
                        "direction": "floor",
                        "value": "1",
                        "source": "s",
                    }
                ]
            },
            "number",
        ),
        (
            {
                "constraints_out": [
                    {"key": "p_floor_mw", "direction": "floor", "value": 1}
                ]
            },
            "source",
        ),
        ({"constraints_out": [7]}, "constraint must"),
        ({"inputs": {"network": "n", "upstream": {"dispatch": "x"}}}, "not upstream"),
        ({"inputs": {"network": "n", "ledger": {"a": 3}}}, "fingerprint"),
        ({"inputs": {"network": "n", "ledger": []}}, "must be an object"),
        ({"artefacts": {"kind": "run"}}, "artefacts must be a list"),
        ({"assumptions": "x"}, "assumptions must be a list"),
        ({"constraints_out": 3}, "constraints_out must be a list"),
    ],
)
def test_schema_refuses(patch, words):
    with pytest.raises(R.StageRecordError, match=words):
        R.validate({**_OK, **patch})


def test_schema_refuses_a_non_object():
    with pytest.raises(R.StageRecordError, match="must be an object"):
        R.validate(["x"])


@pytest.mark.parametrize(
    "raw, words",
    [
        ({"status": "done", "at": "2026-12-03T00:00:00+00:00"}, "attempt's status"),
        ({"status": "failed", "at": "2026-12-03T00:00:00+00:00"}, "reason"),
        ({"status": "running"}, "attempt's time"),
        ("x", "must be an object"),
    ],
)
def test_attempt_schema_refuses(raw, words):
    with pytest.raises(R.StageRecordError, match=words):
        R.validate_attempt(raw)


def test_attempt_drops_a_running_reason():
    assert (
        R.validate_attempt(
            {"status": "running", "reason": "x", "at": "2026-12-03T00:00:00+00:00"}
        )["reason"]
        is None
    )


def test_build_record_refuses_an_unknown_stage():
    with pytest.raises(R.StageRecordError, match="stage must be"):
        R.build_record("nope", status="done", ledger=[], records={})
