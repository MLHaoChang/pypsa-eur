"""Assistant-assurance 30: checked plausibility findings (LC-T19).

A checked turn admits `get_results(result_kind="plausibility")` and nothing
else from get_results. The numbers with units in the flagged native findings
of a fresh, recorded solve become evidence; the record keeps the result as
read, is sealed with the #850 MAC, and a lookup re-derives the facts from that
recorded result. Fixture: the real OJ-grid-bad project (five native findings,
lost load 12 MWh), with the solve's input fingerprints recorded so its
results read fresh. Every withheld case has a positive control on the same
finding.
"""

# ruff: noqa: F811 -- imported shared fixtures.

import json
import types

import pytest

import app_paths
from harness import answer_numbers, assurance
from services import assurance_records as records
from services import chat_tools, workflow_tools
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.support import (
    approval,
    public_text,
    text_turn,
    tool_turn,
)
from tests.test_oj18_oj19_plausibility_journey import seeded  # noqa: F401

READ = {"result_kind": "plausibility"}
LOST_SOURCE = "capture.lost_load_t; generator weights"
LOST = ("lost_load", LOST_SOURCE, 12.0, "MWh", "/findings/0/facts/0/value")


@pytest.fixture(autouse=True)
def private_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))


def record_solve(ctx):
    """Record the solve's input fingerprints, as a real solve does."""
    n = ctx.network
    n.meta["assistant_solve_input_fingerprint"] = (
        workflow_tools._network_input_fingerprint(ctx)
    )
    n.meta["assistant_solve_exact_input_fingerprint"] = (
        workflow_tools._network_input_fingerprint(ctx, exact=True)
    )


@pytest.fixture
def fresh(seeded):
    record_solve(seeded)
    assert workflow_tools.solve_freshness(seeded)["inputs_changed_since_solve"] is False
    return seeded


@pytest.fixture
def spy(monkeypatch):
    calls = []
    original = chat_tools.DISPATCHERS["get_results"]

    def dispatch(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setitem(chat_tools.DISPATCHERS, "get_results", dispatch)
    return calls


def block(block_id, entity, metric, value, unit, path, call_id="read"):
    return {
        "id": block_id,
        "kind": "observed",
        "entity_id": entity,
        "metric": metric,
        "value": value,
        "unit": unit,
        "source": {"tool_use_id": call_id, "path": path},
    }


def true_block(block_id="true"):
    return block(block_id, *LOST)


def run(harness, blocks, args=READ):
    text = json.dumps({"schema_version": 1, "blocks": blocks})
    return harness.run(
        [
            tool_turn("get_results", args, call_id="read"),
            text_turn(text),
            text_turn(text),
        ]
    )


def checked_ids(approved):
    return set(approved["receipt"]["checked_block_ids"])


def evidence(harness, approved):
    return [
        harness.client.get(f"/api/chat/evidence/{evidence_id}")
        for evidence_id in approved["receipt"]["evidence_ids"]
    ]


def stored(evidence_id):
    """The stored record as the server keeps it (owner-only fields included)."""
    (path,) = (app_paths.app_data_dir() / "assistant_assurance").glob(
        f"*/{evidence_id}.json"
    )
    return path, records.unseal(json.loads(path.read_text("utf-8")), evidence_id)


def assert_withheld(harness, frames, injected, block_id):
    approved = approval(frames)
    assert approved["verdict"] == "limited"
    assert block_id not in checked_ids(approved)
    for response in evidence(harness, approved):
        assert injected not in {f["value"] for f in response.json()["facts"]}
    answer = harness.client.get(f"/api/chat/answers/{approved['answer_id']}")
    assert str(injected) not in answer.text
    assert str(injected) not in public_text(frames)


# Positive controls


def test_control_a_flagged_finding_is_published(fresh, harness, spy):
    frames = run(harness, [true_block()])
    approved = approval(frames)
    assert spy == [READ]
    assert approved["verdict"] == "passed"
    assert checked_ids(approved) == {"true"}
    assert f"{answer_numbers.quantity(12.0)} MWh" in public_text(frames)
    (response,) = evidence(harness, approved)
    record = response.json()
    assert response.status_code == 200
    assert record["adapter_version"] == "plausibility-findings/1"
    assert record["source_kind"] == "plausibility"
    assert {
        "path": LOST[4],
        "entity_id": "lost_load",
        "metric": LOST_SOURCE,
        "value": 12.0,
        "unit": "MWh",
    } in record["facts"]


def test_control_a_finding_on_a_named_component_is_published(fresh, harness):
    shown = harness.client.get("/api/results/plausibility").json()
    fact = shown["findings"][1]["facts"][0]
    assert shown["findings"][1]["rule_id"] == "branch_overload"
    overload = block(
        "line",
        fact["component"],
        fact["source"],
        fact["value"],
        fact["unit"],
        "/findings/1/facts/0/value",
    )
    approved = approval(run(harness, [overload]))
    assert approved["verdict"] == "passed" and checked_ids(approved) == {"line"}


# LC-T19: injected extra claims are withheld


def test_a_limit_beside_a_finding_is_not_its_value(fresh, harness):
    """The planning limit (finding 1, fact 2) quoted as the overload itself."""
    shown = harness.client.get("/api/results/plausibility").json()
    overload, rating, limit = shown["findings"][1]["facts"][:3]
    assert (
        limit["source"] == "s_max_pu * rating" and limit["value"] != overload["value"]
    )
    as_overload = block(
        "limit",
        overload["component"],
        overload["source"],
        limit["value"],
        limit["unit"],
        "/findings/1/facts/2/value",
    )
    frames = run(harness, [as_overload])
    approved = approval(frames)
    assert approved["verdict"] == "limited" and not checked_ids(approved)
    # Positive control on the same path: the limit, named as the limit, checks.
    as_limit = block(
        "true-limit",
        "branch_overload",
        limit["source"],
        limit["value"],
        limit["unit"],
        "/findings/1/facts/2/value",
    )
    approved = approval(run(harness, [as_limit]))
    assert approved["verdict"] == "passed" and checked_ids(approved) == {"true-limit"}


def test_a_per_bus_value_never_certifies_the_total(fresh, harness):
    """GK B A1: the total and bus B3's lost load are both 12 MWh; a sentence
    about the system total that cites B3's fact is withheld."""
    shown = harness.client.get("/api/results/plausibility").json()
    total, per_bus = shown["findings"][0]["facts"][:2]
    assert "bus" not in total and per_bus["bus"] == "B3"
    assert total["value"] == per_bus["value"] == 12.0
    as_total = block(
        "total", "lost_load", LOST_SOURCE, 12.0, "MWh", "/findings/0/facts/1/value"
    )
    approved = approval(run(harness, [as_total]))
    assert approved["verdict"] == "limited" and not checked_ids(approved)
    # Positive control on the same path: B3's value, named for B3, checks.
    as_bus = block("bus", "B3", LOST_SOURCE, 12.0, "MWh", "/findings/0/facts/1/value")
    approved = approval(run(harness, [as_bus]))
    assert approved["verdict"] == "passed" and checked_ids(approved) == {"bus"}


def test_an_extra_number_is_withheld(fresh, harness):
    extra = block(
        "extra", "lost_load", "lost_load", 31337, "MWh", "/findings/0/facts/9/value"
    )
    frames = run(harness, [true_block(), extra])
    assert_withheld(harness, frames, 31337, "extra")
    # One unsupported block limits the whole answer.
    assert not checked_ids(approval(frames))


@pytest.mark.parametrize("unit", ["MW", "mwh", "MWh ", "GWh"])
def test_a_wrong_or_respelled_unit_is_withheld(fresh, harness, unit):
    wrong = block("wrong", "lost_load", "lost_load", 12.0, unit, LOST[4])
    approved = approval(run(harness, [wrong]))
    assert approved["verdict"] == "limited" and not checked_ids(approved)


def test_a_true_value_at_another_path_is_withheld(fresh, harness):
    moved = block(
        "moved", "lost_load", "lost_load", 12.0, "MWh", "/findings/2/facts/0/value"
    )
    approved = approval(run(harness, [moved]))
    assert approved["verdict"] == "limited" and not checked_ids(approved)


def test_a_threshold_is_not_a_checked_fact(fresh, harness):
    shown = harness.client.get("/api/results/plausibility").json()
    threshold = shown["findings"][2]["threshold"]
    (key, value), *_ = [(k, v) for k, v in threshold.items() if type(v) in (int, float)]
    claim = block(
        "limit",
        "curtailment_share",
        "curtailment_share",
        value,
        "%",
        f"/findings/2/threshold/{key}",
    )
    approved = approval(run(harness, [claim]))
    assert approved["verdict"] == "limited" and "limit" not in checked_ids(approved)


def test_a_finding_from_another_rule_is_withheld(fresh, harness):
    """The lost-load value quoted as the curtailment finding's."""
    swapped = block(
        "swap", "curtailment_share", "curtailment_share", 12.0, "MWh", LOST[4]
    )
    approved = approval(run(harness, [swapped]))
    assert approved["verdict"] == "limited" and not checked_ids(approved)


# P6: only result_kind="plausibility", exactly


@pytest.mark.parametrize(
    "args",
    [
        *(
            {"result_kind": kind}
            for kind in chat_tools._RESULTS_ENUM
            if kind != "plausibility"
        ),
        {"result_kind": "plausibility", "source": "ac_pf"},
        {"result_kind": "plausibility", "run_id": "run-1"},
        {"result_kind": "plausibility", "detail": "summary"},
        {"result_kind": "plausibility", "offset": 0},
        {"result_kind": "plausibility", "limit": 5},
        {"result_kind": "plausibility", "extra": True},
        {"result_kind": ["plausibility"]},
        {},
    ],
    ids=str,
)
def test_every_other_results_read_is_refused_before_its_handler(args):
    turn = types.SimpleNamespace(
        effect_pending=False, request_scope=None, operation_contract=None
    )
    assert assurance.Turn.tool_guard(turn, "get_results", args) is False


def test_a_request_scope_never_admits_the_plausibility_read():
    turn = types.SimpleNamespace(
        effect_pending=False, request_scope={"profile": "x"}, operation_contract=None
    )
    assert assurance.Turn.tool_guard(turn, "get_results", READ) is False


def test_an_ordinary_results_read_stays_closed_in_a_checked_turn(fresh, harness, spy):
    frames = run(harness, [true_block()], args={"result_kind": "lost_load"})
    assert spy == []
    approved = approval(frames)
    assert approved["verdict"] == "limited" and not checked_ids(approved)


def test_the_source_lopf_spelling_is_admitted(fresh, harness, spy):
    args = {"result_kind": "plausibility", "source": "lopf"}
    approved = approval(run(harness, [true_block()], args=args))
    assert spy == [args] and approved["verdict"] == "passed"


# P2: the bracket


def kinds(frames):
    return [
        (data.get("error_kind") or (data.get("detail") or {}).get("error_kind"))
        for event, data in frames
        if event == "tool_error"
    ]


def test_results_whose_solve_recorded_no_inputs_are_refused(seeded, harness, spy):
    assert workflow_tools.solve_freshness(seeded)["inputs_changed_since_solve"] is None
    frames = run(harness, [true_block()])
    assert spy == []
    assert "plausibility_not_checkable" in json.dumps(frames)
    assert approval(frames)["verdict"] == "limited"
    assert "12 MWh" not in public_text(frames)


def edit_inputs(ctx):
    """A real input write: a load's set point, through the edit counter."""
    n = ctx.network
    name = n.loads.index[0]
    n.loads.at[name, "p_set"] = float(n.loads.at[name, "p_set"]) + 1.0
    ctx.network_revision = int(getattr(ctx, "network_revision", 0) or 0) + 1


def test_stale_results_are_refused(fresh, harness, spy):
    edit_inputs(fresh)
    assert workflow_tools.solve_freshness(fresh)["inputs_changed_since_solve"] is True
    frames = run(harness, [true_block()])
    assert spy == []
    assert "plausibility_not_checkable" in json.dumps(frames)
    assert approval(frames)["verdict"] == "limited"


def test_an_input_write_between_digest_and_capture_leaves_the_read_unchecked(
    fresh, harness, monkeypatch
):
    original = chat_tools.DISPATCHERS["get_results"]

    def read_then_edit(**kwargs):
        result = original(**kwargs)
        edit_inputs(fresh)
        return result

    monkeypatch.setitem(chat_tools.DISPATCHERS, "get_results", read_then_edit)
    approved = approval(run(harness, [true_block()]))
    assert approved["verdict"] == "limited"
    assert approved["receipt"]["evidence_ids"] == []


def test_the_digest_follows_the_handlers_solve(fresh):
    """P1: the solver state and network the handler screens are in the digest."""
    assert PyPSAService._scoped() is fresh
    _p, first, gap = records.plausibility_source()
    assert gap is None
    assert records.plausibility_source()[1] == first
    fresh.solver_state["objective"] = 123.0
    second = records.plausibility_source()[1]
    assert second != first
    fresh.solver_state["last_lost_load"] = None
    assert records.plausibility_source()[1] != second


# P3, P4: the recorded result


def test_the_same_solve_records_the_same_result(fresh, harness):
    shas = []
    for _ in range(2):
        approved = approval(run(harness, [true_block()]))
        (evidence_id,) = approved["receipt"]["evidence_ids"]
        shas.append(stored(evidence_id)[1]["source_sha256"])
    assert shas[0] == shas[1]


def test_the_recorded_result_holds_findings_and_coverage_only(fresh, harness):
    approved = approval(run(harness, [true_block()]))
    (evidence_id,) = approved["receipt"]["evidence_ids"]
    _path, record = stored(evidence_id)
    assert set(record["raw"]) == {"findings", "coverage"}
    assert record["source_sha256"] == records.digest(record["raw"])
    assert records.PLAUSIBILITY_WARNING in record["validity"]["warnings"]
    raw_text = json.dumps(record["raw"])
    assert records.PLAUSIBILITY_WARNING not in raw_text
    assert "inputs_changed_since_solve" not in raw_text
    assert "scope_note" not in raw_text


# P5: bounds and skipped values


@pytest.mark.parametrize(
    "bound",
    [
        "MAX_PLAUSIBILITY_FACTS",
        "MAX_PLAUSIBILITY_FACT_BYTES",
        "MAX_PLAUSIBILITY_RECORD_BYTES",
    ],
)
def test_findings_over_a_bound_give_no_record(fresh, harness, monkeypatch, bound):
    monkeypatch.setattr(records, bound, 1)
    approved = approval(run(harness, [true_block()]))
    assert approved["verdict"] == "limited"
    assert approved["receipt"]["evidence_ids"] == []


def test_uncheckable_values_and_units_are_skipped_not_coerced():
    raw = {
        "coverage": {},
        "findings": [
            {
                "rule_id": "storage_simultaneous",
                "facts": [
                    {"source": "p", "value": float("nan"), "unit": "MW"},
                    {"source": "p", "value": float("inf"), "unit": "MW"},
                    {"source": "p", "value": True, "unit": "MW"},
                    {"source": "p", "value": "5", "unit": "MW"},
                    {"source": "p", "value": 5.0, "unit": ""},
                    {"source": "p", "value": 5.0, "unit": None},
                    {"source": "p", "value": 5.0, "unit": "MW "},
                    {"value": 5.0, "unit": "MW"},
                    {"source": "", "value": 5.0, "unit": "MW"},
                    {"source": "x" * 65, "value": 5.0, "unit": "MW"},
                    {"source": "p", "value": 5.0, "unit": "MW", "component": "S1"},
                    {"source": "p", "value": 6.0, "unit": "MW", "bus": "B1"},
                    {"source": "p", "value": 7.0, "unit": "MW", "carrier": "wind"},
                    {"source": "p", "value": 8.0, "unit": "MW", "period": "2030"},
                    {
                        "source": "p",
                        "value": 9.0,
                        "unit": "MW",
                        "bus": "B1",
                        "load": "L",
                    },
                    {"source": "p", "value": 9.0, "unit": "MW", "bus": 3},
                ],
            }
        ],
    }
    facts, gap = records.plausibility_facts(raw)
    assert gap is None
    assert facts == [
        {
            "path": f"/findings/0/facts/{j}/value",
            "entity_id": entity,
            "metric": "p",
            "value": value,
            "unit": "MW",
        }
        for j, entity, value in (
            (10, "S1", 5.0),
            (11, "B1", 6.0),
            (12, "wind", 7.0),
            (13, "storage_simultaneous @ 2030", 8.0),
        )
    ]


# P7: lookup re-derives from the recorded result, under the #850 MAC


@pytest.fixture
def published(fresh, harness):
    approved = approval(run(harness, [true_block()]))
    (evidence_id,) = approved["receipt"]["evidence_ids"]
    assert harness.client.get(f"/api/chat/evidence/{evidence_id}").status_code == 200
    return evidence_id


def resave(evidence_id, record):
    """Seal a rewritten record with the server key (records are write-once)."""
    stored(evidence_id)[0].unlink()
    records.save(record, evidence_id)


def assert_unavailable(harness, evidence_id):
    response = harness.client.get(f"/api/chat/evidence/{evidence_id}")
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == "evidence_unavailable"


def test_lookup_survives_a_later_change_to_the_live_network(fresh, harness, published):
    edit_inputs(fresh)
    response = harness.client.get(f"/api/chat/evidence/{published}")
    assert response.status_code == 200
    assert 12.0 in {f["value"] for f in response.json()["facts"]}


def test_control_an_unchanged_record_resealed_still_reads(harness, published):
    resave(published, stored(published)[1])
    assert harness.client.get(f"/api/chat/evidence/{published}").status_code == 200


def test_a_rewritten_raw_with_its_digest_recomputed_is_unavailable(harness, published):
    """Sealed with the key: only fact re-derivation catches it."""
    _path, record = stored(published)
    record["raw"]["findings"][0]["facts"][0]["value"] = 13.0
    record["source_sha256"] = records.digest(record["raw"])
    resave(published, record)
    assert_unavailable(harness, published)


def test_rewritten_facts_with_a_recomputed_scope_are_unavailable(harness, published):
    _path, record = stored(published)
    for fact in record["facts"]:
        if fact["path"] == LOST[4]:
            fact["value"] = 13.0
    resave(published, record)
    assert_unavailable(harness, published)


def test_a_record_sealed_under_another_key_is_unavailable(harness, published):
    records.key_path().write_bytes(bytes(32))
    assert_unavailable(harness, published)


def test_a_record_rewritten_without_the_key_is_unavailable(harness, published):
    path, record = stored(published)
    envelope = json.loads(path.read_text("utf-8"))
    envelope["record"]["facts"][0]["value"] = 13.0
    envelope["sha256"] = records.digest(envelope["record"])
    path.write_text(json.dumps(envelope), "utf-8")
    assert_unavailable(harness, published)


@pytest.mark.parametrize("field", ["project_id", "org_id"])
def test_a_record_from_another_project_or_org_is_unavailable(harness, published, field):
    _path, record = stored(published)
    record[field] = "another"
    if field == "project_id":
        record["scope"]["entity_id"] = "another"
    resave(published, record)
    response = harness.client.get(f"/api/chat/evidence/{published}")
    # A project the caller cannot read is a record that never existed (#850's
    # load); one in the caller's project but another org is unavailable.
    expected = {"project_id": (404, None), "org_id": (409, "evidence_unavailable")}
    status, kind = expected[field]
    assert response.status_code == status, response.text
    if kind:
        assert response.json()["detail"]["error_kind"] == kind
    assert '"value"' not in response.text


# Guards the mutation run found uncovered


@pytest.mark.parametrize(
    "result",
    [
        {"findings": "x", "coverage": {}},
        {"findings": [], "coverage": None},
        {"findings": [{"rule_id": 1, "facts": []}], "coverage": {}},
        {"findings": [{"rule_id": "r", "facts": "x"}], "coverage": {}},
        {"findings": ["x"], "coverage": {}},
    ],
)
def test_a_malformed_result_is_not_a_recorded_result(result):
    with pytest.raises(ValueError):
        records.plausibility_raw(result)


def test_no_saved_project_has_no_source(monkeypatch):
    monkeypatch.setattr(PyPSAService, "_scoped", staticmethod(lambda: None))
    assert records.plausibility_source() == (
        None,
        None,
        "no saved project is active",
    )


def test_capture_needs_the_pre_handler_digest_and_a_dict_result(fresh, published):
    _path, record = stored(published)
    owner = record["owner_id"]
    shown = chat_tools.DISPATCHERS["get_results"](**READ)
    _p, before, _gap = records.plausibility_source()
    # Positive control: the same capture with the digest and the result records.
    assert records.capture_plausibility(owner, READ, shown, before) is not None
    assert records.capture_plausibility(owner, READ, shown, None) is None
    assert records.capture_plausibility(owner, READ, [shown], before) is None
    assert (
        records.capture_plausibility(owner, READ, {**shown, "status": "x"}, before)
        is None
    )


def test_the_digest_reads_the_run_the_handler_reads():
    """GK B A2: the digest (records.plausibility_source) reads the context,
    freshness and solver state the plausibility handler reads. When LC-20c
    moves the handler to `_results_run()`, this fails until
    plausibility_source moves with it."""
    import ast
    import inspect

    from routers import results

    def calls(fn):
        tree = ast.parse(inspect.getsource(fn).lstrip())
        return {
            node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, (ast.Attribute, ast.Name))
        }

    shared = {"_scoped", "solve_freshness", "_state_snapshot"}
    handler = calls(results.get_plausibility)
    digest = calls(records.plausibility_source)
    assert shared <= handler and shared <= digest, (
        "get_plausibility and records.plausibility_source no longer read the same "
        "run: move plausibility_source with the handler (LC-20c)."
    )
    assert "_results_run" not in handler or "_results_run" in digest, (
        "get_plausibility reads _results_run(); records.plausibility_source must too."
    )
