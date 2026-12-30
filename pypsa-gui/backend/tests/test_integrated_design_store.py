# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Where an integrated design is kept and how it is read back (P0): beside the study chain, invisible to it, and never
shown as current when something it was made from has changed."""

import dataclasses
import json
import types

import pytest

from services import flow_service, project_meta, study_chain
from services.integrated_design import contracts as C
from services.integrated_design import store
from services.study_chain import record as R
from tests import test_integrated_design_contracts as made

NET = study_chain.NetworkProbe("net-a", None)
FILES, PINS = {"campus.json": "f1"}, {"outage_inputs": "p1"}
RESULT = made.result()
NOW = store.Now(NET, FILES, PINS, RESULT.inputs)
LATER = dataclasses.replace(RESULT, money_year=2030)


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "metadata.json").write_text(json.dumps({"name": "p", "notes": "n"}))
    return tmp_path


def _stored(proj):
    return json.loads((proj / "metadata.json").read_text()).get("study_chain")


def _put(proj, value):
    meta = json.loads((proj / "metadata.json").read_text())
    (proj / "metadata.json").write_text(json.dumps({**meta, "study_chain": value}))


def _step(proj, step, **kw):
    base = dict(network_fingerprint="net-a", files=FILES, pins=PINS)
    if step == "upgrade":
        base["judged"] = study_chain.stage_limits(proj, step)
    return store.record_step(proj, step, **{**base, **kw})


def _run(proj, result=RESULT, **kw):
    records = {s: _step(proj, s, **kw) for s in R.DESIGN.stages}
    store.store_result(proj, result, records)
    return records


def _eight(proj):
    study_chain.record_stage(proj, "inputs")
    study_chain.record_stage(proj, "load", network_fingerprint="net-a")
    study_chain.mark_attempt(proj, "ram", R.FAILED, reason="no data")


def refused(words):
    return pytest.raises(study_chain.StudyChainStoreError, match=words)


# ── what is stored ───────────────────────────────────────────────────────────


def test_a_design_is_read_back_as_it_was_stored(proj):
    assert store.read(proj, NOW).state == store.NONE
    _run(proj)
    got = store.read(proj, NOW)
    assert (got.state, got.result, got.because, got.changed) == (
        store.CURRENT,
        RESULT,
        (),
        (),
    )
    assert got.stored_at and got.problem is None and got.attempts == {}
    assert json.loads((proj / "metadata.json").read_text())["notes"] == "n"


def test_a_design_run_is_invisible_to_the_eight_stages(proj):
    def seen():
        return (
            study_chain.stored_state(proj),
            study_chain.chain_state(proj, NET),
            flow_service.study_chain_items(proj),
            study_chain.stored_records(proj),
        )

    empty = seen()
    assert empty[0] == "none"
    store.mark_attempt(proj, "baseline", R.RUNNING)
    assert seen() == empty
    _run(proj)
    assert seen() == empty
    _eight(proj)
    both = seen()
    _put(proj, {k: v for k, v in _stored(proj).items() if k != "design"})
    assert seen() == both and both[0] == "readable"


def test_the_records_of_the_eight_stages_keep_their_bytes(proj):
    _eight(proj)
    before = json.dumps(_stored(proj))
    _run(proj)
    after = _stored(proj)
    design = after.pop("design")
    assert json.dumps(after) == before
    # And the other way round.
    study_chain.record_stage(proj, "ram", status=R.SKIPPED, reason="none")
    assert _stored(proj)["design"] == design


def test_what_else_the_chain_holds_reads_the_same_beside_a_design(proj):
    empty = {"schema_version": 1, "records": {}}
    basis = study_chain.study_basis(proj)["basis"]
    for stored in (empty, {**empty, "attempts": {}}, {**empty, "basis": basis}):
        _put(proj, stored)
        before = study_chain.stored_state(proj), study_chain.chain_state(proj, NET)
        assert before[0] == "readable"
        if stored is not empty:
            _run(proj)
            assert "design" in _stored(proj)
        after = study_chain.stored_state(proj), study_chain.chain_state(proj, NET)
        assert after == before


def test_a_malformed_chain_stays_unreadable_beside_a_design(proj):
    records = _run(proj)
    good = _stored(proj)
    for bad in ({**good, "schema_version": 9}, {**good, "records": []}, [good]):
        _put(proj, bad)
        assert study_chain.stored_state(proj) == "unreadable"
        assert store.read(proj, NOW).state == store.UNREADABLE
        with refused("not overwritten"):
            _step(proj, "baseline")
        with refused("not overwritten"):
            store.store_result(proj, RESULT, records)


@pytest.mark.parametrize("stage", ["load", "baseline"])
def test_each_group_writes_only_its_own_stages(proj, stage):
    write = store.record_step if stage == "load" else study_chain.record_stage
    mark = store.mark_attempt if stage == "load" else study_chain.mark_attempt
    with pytest.raises(R.StageRecordError, match="stage must be one of"):
        write(proj, stage, network_fingerprint="net-a")
    with pytest.raises(R.StageRecordError, match="stage must be one of"):
        mark(proj, stage, R.RUNNING)
    assert _stored(proj) is None


def test_a_long_search_is_cut_and_keeps_its_true_numbers(proj, monkeypatch):
    _run(proj)

    def size():
        design = {"result": _stored(proj)["design"]["result"]}
        return len(json.dumps({"study_chain": {"design": design}}, indent=2))

    whole = size()
    monkeypatch.setattr(store, "MOST_BYTES", whole - 1)
    _run(proj)
    got = store.read(proj, NOW)
    kept = got.result.upgrade
    assert len(kept.simulated) < len(RESULT.upgrade.simulated) == kept.count
    assert size() < whole
    assert (kept.outcome, kept.answer) == (C.PROVEN, RESULT.upgrade.answer)
    monkeypatch.setattr(store, "MOST_BYTES", whole)
    _run(proj)
    assert store.read(proj, NOW).result == RESULT
    # Never fewer than four, however long the rest is.
    monkeypatch.setattr(store, "MOST_BYTES", 1)
    _run(proj)
    assert len(store.read(proj, NOW).result.upgrade.simulated) == 4


def test_a_cut_keeps_as_many_sets_as_have_room(monkeypatch):
    class Long:
        def __init__(self, sets):
            self.upgrade = types.SimpleNamespace(simulated=range(sets))

        def to_dict(self):
            return ["x" * 1_000] * len(self.upgrade.simulated)

    monkeypatch.setattr(C, "cut", lambda _result, most: Long(most))
    monkeypatch.setattr(store, "MOST_BYTES", 60_000)
    # 100, 75, 56: three quarters at a time.
    assert len(store._shortened(Long(100))) == 56
    assert len(store._shortened(Long(50))) == 50


# ── a run that ends early, and two runs ──────────────────────────────────────


def test_a_later_run_that_failed_leaves_the_old_result_out_of_date(proj):
    _run(proj)
    _step(proj, "baseline", files={"campus.json": "f2"})
    store.mark_attempt(proj, "upgrade", R.FAILED, reason="stopped")
    got = store.read(proj, dataclasses.replace(NOW, files={"campus.json": "f2"}))
    assert got.state == store.OUT_OF_DATE and got.result == RESULT
    assert "record:baseline" in got.because
    assert got.attempts["upgrade"]["reason"] == "stopped"


def test_a_run_under_way_leaves_the_last_result_as_it_is(proj):
    _run(proj)
    store.mark_attempt(proj, "baseline", R.RUNNING)
    got = store.read(proj, NOW)
    assert got.state == store.CURRENT
    assert got.attempts["baseline"]["status"] == R.RUNNING


def test_a_result_is_kept_only_beside_the_steps_it_was_made_from(proj):
    records = _run(proj)
    before = _stored(proj)
    _step(proj, "baseline", files={"campus.json": "f2"})
    with refused("replaced during the run"):
        store.store_result(proj, LATER, records)
    after = _stored(proj)["design"]
    assert after["result"] == before["design"]["result"]
    _put(proj, None)
    with refused("replaced during the run"):
        store.store_result(proj, RESULT, records)
    assert store.read(proj, NOW).state == store.NONE


def test_the_goal_is_pinned_and_one_changed_during_the_run_is_refused(proj):
    judged = study_chain.stage_limits(proj, "upgrade")
    assert set(judged) == {"availability"}
    _run(proj)
    (proj / "solver_config.json").write_text(json.dumps({"target_lole_h": 1.0}))
    got = store.read(proj, NOW)
    assert (got.state, got.because) == (store.OUT_OF_DATE, ("basis:availability",))
    with refused("changed during the run"):
        _step(proj, "upgrade", judged=judged)
    with refused("does not judge"):
        _step(proj, "baseline", judged=judged)
    basis = study_chain.study_basis(proj)["basis"]
    with pytest.raises(study_chain.B.BasisError, match="unknown stage"):
        study_chain.B.limits_for("nobody", basis)


# ── is it still current ──────────────────────────────────────────────────────


def test_a_step_that_does_not_say_what_it_read_keeps_no_result(proj):
    for step, less in (
        ("baseline", dict(files=None)),
        ("compliance", dict(pins={})),
        ("upgrade", dict(judged=None)),
        # A step that was skipped may leave out the network by its schema.
        *(
            (s, dict(status=R.SKIPPED, reason="r", network_fingerprint=None))
            for s in ("baseline", "upgrade")
        ),
    ):
        records = {
            s: _step(proj, s, **(less if s == step else {})) for s in R.DESIGN.stages
        }
        with refused("does not say what it read"):
            store.store_result(proj, RESULT, records)
        # Nor does one that got into the file read as current.
        _put_result(proj, records)
        assert store.read(proj, NOW).state == store.UNKNOWN


def test_a_design_whose_steps_were_skipped_still_follows_the_network(proj):
    _run(proj, status=R.SKIPPED, reason="the site meets its goal")
    assert store.read(proj, NOW).state == store.CURRENT
    edited = dataclasses.replace(NOW, network=study_chain.NetworkProbe("net-b", None))
    assert store.read(proj, edited).state == store.OUT_OF_DATE


def test_the_compliance_step_need_not_read_the_network(proj):
    records = {s: _step(proj, s) for s in ("baseline", "upgrade")}
    skipped = dict(status=R.SKIPPED, reason="r", network_fingerprint=None)
    records["compliance"] = _step(proj, "compliance", **skipped)
    store.store_result(proj, RESULT, records)
    assert store.read(proj, NOW).state == store.CURRENT


def _put_result(proj, records):
    stored = _stored(proj)
    stored["design"] |= {
        "result": RESULT.to_dict(),
        "made_from": {s: R.record_fingerprint(r, R.DESIGN) for s, r in records.items()},
        "stored_at": "2026-12-22T00:00:00+00:00",
    }
    _put(proj, stored)


@pytest.mark.parametrize("what", ["files", "pins"])
def test_an_input_that_no_step_pinned_is_unknown(proj, what):
    """One that a later version of the app pins."""
    _run(proj)
    more = {**getattr(NOW, what), "later": "x"}
    got = store.read(proj, dataclasses.replace(NOW, **{what: more}))
    assert (got.state, got.because) == (store.UNKNOWN, ())


def test_a_result_that_shows_no_input_is_unknown_until_they_are_read(proj):
    _run(proj, dataclasses.replace(RESULT, inputs=()))
    assert store.read(proj, dataclasses.replace(NOW, inputs=())).state == store.CURRENT
    assert (
        store.read(proj, dataclasses.replace(NOW, inputs=None)).state == store.UNKNOWN
    )


@pytest.mark.parametrize(
    "change, because",
    [
        (dict(network=study_chain.NetworkProbe("net-b", None)), "network"),
        (dict(files={"campus.json": "f2"}), "file:campus.json"),
        (dict(pins={"outage_inputs": "p2"}), "pin:outage_inputs"),
    ],
)
def test_whatever_a_step_read_makes_the_design_out_of_date(proj, change, because):
    _run(proj)
    got = store.read(proj, dataclasses.replace(NOW, **change))
    assert (got.state, got.because, got.result) == (
        store.OUT_OF_DATE,
        (because,),
        RESULT,
    )


@pytest.mark.parametrize(
    "change",
    [
        dict(network=study_chain.NetworkProbe()),
        dict(files=None),
        dict(files={"campus.json": None}),
        dict(pins=None),
        dict(inputs=None),
    ],
)
def test_what_cannot_be_read_now_is_unknown_and_never_current(proj, change):
    _run(proj)
    got = store.read(proj, dataclasses.replace(NOW, **change))
    assert (got.state, got.because, got.result) == (store.UNKNOWN, (), RESULT)
    assert store.read(proj).state == store.UNKNOWN


def test_what_changed_is_named_with_both_values(proj):
    _run(proj)
    (was,) = RESULT.inputs
    more = C.InputValue("new", "New", 1.0, "MW", source=None)
    for now, before, after, state in (
        (dataclasses.replace(was, value=60.0), 55.0, 60.0, store.OUT_OF_DATE),
        (dataclasses.replace(was, unit="kW"), 55.0, 55.0, store.OUT_OF_DATE),
        (None, 55.0, None, store.OUT_OF_DATE),
        (was, None, 1.0, store.CURRENT),
    ):
        inputs = tuple(x for x in (now, more if now is was else None) if x)
        got = store.read(proj, dataclasses.replace(NOW, inputs=inputs))
        ((one),) = got.changed
        assert (one.before, one.now, one.known) == (before, after, True)
        assert got.state == state
        assert got.because == (("input:load.it_load",) if now is not was else ())
    (open_,) = store.read(proj, dataclasses.replace(NOW, inputs=None)).changed
    assert (open_.label, open_.before, open_.now, open_.known) == (
        "IT load",
        55.0,
        None,
        False,
    )


# ── a file nobody can trust ──────────────────────────────────────────────────


def _design_with(proj, **changed):
    _run(proj)
    stored = _stored(proj)
    design = {**stored["design"], **changed}
    _put(proj, {**stored, "design": {k: v for k, v in design.items() if v is not ...}})


def test_a_design_that_does_not_fit_its_schema_is_unreadable(proj):
    raw = json.loads(json.dumps(RESULT.to_dict()))
    for changed, words in (
        (dict(schema_version=2), "schema version 2"),
        (dict(schema_version="x" * 500), "no schema version it knows"),
        (dict(schema_version=True), "no schema version it knows"),
        (dict(schema_version=10**6), "no schema version it knows"),
        (dict(records=[]), "not objects"),
        (dict(attempts={"baseline": {"status": "x"}}), "attempt"),
        (dict(result={**raw, "schema_version": 99, "x": 1}), "another version"),
        (dict(result={k: v for k, v in raw.items() if k != "goal"}), "its schema"),
        (dict(result=[raw]), "its schema"),
        (dict(result="x"), "its schema"),
        (dict(result=None), "its schema"),
        (dict(result=...), "its schema"),
        (dict(result=None, made_from=...), "its schema"),
        (dict(made_from=...), "its schema"),
        (dict(made_from={"baseline": "x"}), "its schema"),
        (dict(made_from=dict.fromkeys(R.DESIGN.stages, 1)), "its schema"),
        (dict(stored_at=...), "its schema"),
        (dict(stored_at="soon"), "its schema"),
        (dict(stored_at=1), "its schema"),
    ):
        _put(proj, None)
        _design_with(proj, **changed)
        got = store.read(proj, NOW)
        assert got.state == store.UNREADABLE and got.result is None, changed
        assert words in got.problem, changed
    for bad in ([], "x", 1, None):
        _put(proj, {"schema_version": 1, "records": {}, "design": bad})
        assert store.read(proj, NOW).state == store.UNREADABLE


def test_a_step_that_does_not_fit_its_schema_leaves_the_result_out_of_date(proj):
    _run(proj)
    stored = _stored(proj)
    stored["design"]["records"]["compliance"]["status"] = "x"
    _put(proj, stored)
    got = store.read(proj, NOW)
    assert (got.state, got.because) == (store.OUT_OF_DATE, ("record:compliance",))
    # Without a result there is nothing to keep, and it is not "none" either.
    del stored["design"]["result"], stored["design"]["made_from"]
    _put(proj, stored)
    assert store.read(proj, NOW).state == store.UNREADABLE


@pytest.mark.parametrize("bad", [float("inf"), float("nan")])
def test_a_number_that_is_not_finite_raises_nowhere(proj, bad):
    limit = dict(key="derate", direction="derate", target="g", value=0.9, source="x")
    records = _run(proj, constraints_out=[limit])
    stored = _stored(proj)
    stored["design"]["records"]["upgrade"]["constraints_out"][0]["value"] = bad
    _put(proj, stored)
    got = store.read(proj, NOW)
    assert (got.state, got.because[0]) == (store.OUT_OF_DATE, "record:upgrade")
    with refused("replaced during the run"):
        store.store_result(proj, RESULT, records)


@pytest.mark.parametrize(
    "text",
    ["[" * 100_000 + "]" * 100_000, "1" * 5_000],
    ids=["nested too deep", "a number too long"],
)
def test_a_file_that_python_refuses_is_unreadable_and_not_overwritten(proj, text):
    (proj / "metadata.json").write_text('{"study_chain": ' + text + "}")
    assert project_meta.read_meta(proj) == {}
    got = store.read(proj, NOW)
    assert (got.state, got.problem) == (
        store.UNREADABLE,
        "metadata.json cannot be read",
    )
    with pytest.raises(project_meta.ProjectMetaError):
        store.mark_attempt(proj, "baseline", R.RUNNING)
