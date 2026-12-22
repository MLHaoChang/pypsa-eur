# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The integrated design's three steps as a second stage group beside the eight study steps (integrated design P0)."""

import datetime as dt
import hashlib
import json

import pytest

from services.study_chain import record as R

T0 = dt.datetime(2026, 12, 22, tzinfo=dt.UTC)
NET, FILES, PINS = "net-a", {"campus.json": "f1"}, {"outage_inputs": "p1"}


def refused(words):
    return pytest.raises(R.StageRecordError, match=words)


def _run(records, stage, group=R.DESIGN, **kw):
    base = dict(status=R.DONE, ledger=[], network_fingerprint=NET)
    kw = {**base, **kw}
    records[stage] = R.build_record(stage, records=records, now=T0, group=group, **kw)
    return records[stage]


def _design(**kw):
    records = {}
    for stage in R.DESIGN.stages:
        _run(records, stage, files=FILES, pins=PINS, **kw)
    return records


def _eval(records, **kw):
    now = dict(network_fingerprint=NET, files=FILES, pins=PINS)
    rows = R.evaluate(records, [], group=R.DESIGN, **{**now, **kw})
    return {r["stage"]: (r["freshness"], r["stale_because"]) for r in rows}


def test_no_stage_is_in_both_groups():
    assert R.STUDY.stages == R.STAGES and len(R.STAGES) == 8
    assert not set(R.STUDY.stages) & set(R.DESIGN.stages)
    for group in (R.STUDY, R.DESIGN):
        assert set(group.stages) == set(group.upstream) == set(group.labels)
        assert group.reads_network <= set(group.stages)


def test_each_design_stage_reads_the_one_before():
    assert R.DESIGN.stages == ("baseline", "upgrade", "compliance")
    assert R.DESIGN.upstream == {
        "baseline": (),
        "upgrade": ("baseline",),
        "compliance": ("upgrade",),
    }
    assert R.DESIGN.reads_network == set(R.DESIGN.stages)


def test_the_eight_steps_records_have_the_bytes_that_were_stored_before_the_design():
    """The digest was made with the code before this group, so every stored fingerprint still fits."""
    records = {}
    cut = dict(key="derate", direction="derate", target="g", value=0.9, source="x")
    for s in R.STAGES:
        skipped = dict(status=R.SKIPPED, reason="not needed") if s == "report" else {}
        net = NET if s in R.READS_NETWORK else None
        cuts = [cut] if s == "ram" else []
        kw = dict(network_fingerprint=net, constraints_out=cuts, **skipped)
        _run(records, s, R.STUDY, **kw)
    digest = hashlib.sha256(json.dumps(records, indent=2).encode()).hexdigest()
    assert digest == "16b528b1e7156f4840c7204501c73f92a2de83247be680ffcdabf533291ee351"
    assert R.record_fingerprint(records["report"]).startswith("5e40db9291c8")


def test_a_group_refuses_the_stages_of_the_other():
    with refused("stage must be one of inputs"):
        _run({}, "baseline", R.STUDY)
    with refused("stage must be one of baseline"):
        _run({}, "load")
    record = _run({}, "baseline")
    assert R.validate(record, R.DESIGN) == record
    with refused("stage must be one of inputs"):
        R.validate(record)
    # Without a group, everything is about the eight.
    assert [r["stage"] for r in R.evaluate({"baseline": record}, [])] == list(R.STAGES)


def test_a_design_that_nothing_changed_is_fresh():
    assert _eval(_design()) == {s: (R.FRESH, []) for s in R.DESIGN.stages}


@pytest.mark.parametrize(
    "what, name", [("files", "campus.json"), ("pins", "outage_inputs")]
)
def test_a_changed_input_makes_the_design_out_of_date(what, name):
    one = what[:-1]
    rows = _eval(_design(), **{what: {name: "other"}})
    assert rows["baseline"] == (R.STALE, [f"{one}:{name}"])
    assert rows["compliance"][0] == R.STALE


@pytest.mark.parametrize("what", ["files", "pins"])
def test_an_input_that_cannot_be_read_now_is_unknown_and_never_fresh(what):
    name = next(iter({"files": FILES, "pins": PINS}[what]))
    for now in ({name: None}, {}, None):
        rows = _eval(_design(), **{what: now})
        assert {f for f, _ in rows.values()} == {R.UNKNOWN}, now


def test_a_known_change_outranks_what_cannot_be_read():
    assert _eval(_design(), files=None, pins={"outage_inputs": "x"})["baseline"] == (
        R.STALE,
        ["pin:outage_inputs"],
    )


def test_a_design_step_that_ran_again_leaves_the_next_out_of_date():
    records = _design()
    _run(records, "baseline", files={"campus.json": "f2"}, pins=PINS)
    rows = _eval(records, files={"campus.json": "f2"})
    assert rows["baseline"] == (R.FRESH, [])
    assert "upstream:baseline:changed" in rows["upgrade"][1]


def test_the_inputs_of_a_design_are_stored_only_when_there_are_any():
    plain = _run({}, "baseline")
    assert not {"files", "pins"} & set(plain["inputs"])
    assert _run({}, "baseline", files={"b": "2", "a": "1"})["inputs"]["files"] == {
        "a": "1",
        "b": "2",
    }
    for bad in ({"a": ""}, {"": "1"}, {"a": 1}, ["a"]):
        for what in ("files", "pins"):
            with refused(f"inputs.{what}"):
                _run({}, "baseline", **{what: bad})


def test_only_a_design_stage_pins_files_and_other_inputs():
    for kw in (dict(files=FILES), dict(pins=PINS)):
        with refused("only a step of the integrated design"):
            _run({}, "inputs", R.STUDY, **kw)
