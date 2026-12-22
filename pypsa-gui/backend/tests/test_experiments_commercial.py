"""Commercial/settings experiments are unsupported from chat (live-voice 10 PR1, GK B option C).

No isolated commercial recalculation is reachable from chat, so a commercial plan,
or a commercial/finance target beside a supported one, refuses as
`experiment_domain_unsupported` before any state is written and never reads ready
or completed.
"""

# ruff: noqa: F811 -- Imported pytest fixtures are used as test arguments.

import hashlib

import pytest
from fastapi import HTTPException

from services import experiments as ex
from services.solve_queue import solve_queue
from tests.test_experiment_case_advancement import arm, tool
from tests.test_workflow_tools import baseline  # noqa: F401

NETWORK = {"path": "Generator.G1.marginal_cost", "value_type": "number", "value": 20}
TARIFF = {
    "path": "commercial.import_tariff_ref",
    "value_type": "string",
    "value": "tariff-1",
}
DISCOUNT = {"path": "finance.discount_rate", "value_type": "number", "value": 0.07}
STEP = {"path": "commercial.sensitivity.capex", "value_type": "enum", "value": "high"}


def snapshot(root):
    """Every file under the project, by content: a refusal must leave it byte-identical."""
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def plan(domain, cases, request_id="c"):
    return ex.start_experiment(
        title="Commercial", request_id=request_id, domain=domain, cases=cases
    )


def refused(call, *args, **kwargs):
    with pytest.raises(HTTPException) as error:
        call(*args, **kwargs)
    assert error.value.status_code == 422
    assert error.value.detail["error_kind"] == "experiment_domain_unsupported"
    return error.value.detail


SHAPES = {
    "commercial domain": ("commercial", [{"id": "ppa", "changes": [DISCOUNT]}]),
    "commercial domain with a network-shaped path": (
        "commercial",
        [{"id": "p", "changes": [NETWORK]}],
    ),
    "commercial case beside a network case": (
        "network",
        [{"id": "net", "changes": [NETWORK]}, {"id": "tariff", "changes": [TARIFF]}],
    ),
    "finance target beside a network target": (
        "network",
        [{"id": "mixed", "changes": [NETWORK, DISCOUNT]}],
    ),
    "nested solver_config finance target in another domain": (
        "reliability",
        [
            {
                "id": "nested",
                "changes": [
                    {**DISCOUNT, "path": "solver_config.Finance.discount_rate"}
                ],
            }
        ],
    ),
    "settings target": (
        "gridspine",
        [{"id": "s", "changes": [{**TARIFF, "path": "settings.currency"}]}],
    ),
    # Live-voice 24 PR-B: only ONE commercial case with ONE `commercial.sensitivity.<driver>` change
    # runs (tests/test_experiments_commercial_case.py); every neighbouring shape stays refused.
    "two commercial sensitivity cases": (
        "commercial",
        [
            {"id": "a", "changes": [STEP]},
            {"id": "b", "changes": [{**STEP, "path": "commercial.sensitivity.opex"}]},
        ],
    ),
    "two sensitivity changes in one case": (
        "commercial",
        [
            {
                "id": "a",
                "changes": [STEP, {**STEP, "path": "commercial.sensitivity.opex"}],
            }
        ],
    ),
    "a sensitivity change beside a finance change": (
        "commercial",
        [{"id": "a", "changes": [STEP, DISCOUNT]}],
    ),
    "a sensitivity path one segment deeper": (
        "commercial",
        [
            {
                "id": "a",
                "changes": [{**STEP, "path": "commercial.sensitivity.capex.value"}],
            }
        ],
    ),
    "a sensitivity path with a unit": (
        "commercial",
        [{"id": "a", "changes": [{**STEP, "unit": "%"}]}],
    ),
    "a sensitivity path under solver_config": (
        "commercial",
        [
            {
                "id": "a",
                "changes": [
                    {**STEP, "path": "solver_config.commercial.sensitivity.capex"}
                ],
            }
        ],
    ),
    "a sensitivity path in another case": (
        "commercial",
        [{"id": "a", "changes": [{**STEP, "path": "Commercial.Sensitivity.capex"}]}],
    ),
    "a sensitivity path with a trailing dot": (
        "commercial",
        [{"id": "a", "changes": [{**STEP, "path": "commercial.sensitivity.capex."}]}],
    ),
    "a sensitivity path with no driver": (
        "commercial",
        [{"id": "a", "changes": [{**STEP, "path": "commercial.sensitivity"}]}],
    ),
    "a sensitivity path in the network domain": (
        "network",
        [{"id": "a", "changes": [STEP]}],
    ),
    "a sensitivity path in the reliability domain": (
        "reliability",
        [{"id": "a", "changes": [STEP]}],
    ),
    "a sensitivity path beside a network case": (
        "commercial",
        [{"id": "net", "changes": [NETWORK]}, {"id": "a", "changes": [STEP]}],
    ),
}


@pytest.mark.parametrize("shape", SHAPES)
def test_prepare_and_advance_refuse_before_writing_anything(baseline, shape):
    _ctx, _project, root = baseline
    domain, cases = SHAPES[shape]
    eid = plan(domain, cases)["experiment_id"]
    before = snapshot(root)
    refused(ex.prepare_experiment, eid)
    assert snapshot(root) == before
    with pytest.raises(HTTPException) as error:
        arm(eid)
    assert error.value.detail["error_kind"] == "experiment_domain_unsupported"
    assert snapshot(root) == before
    assert not (root / "experiment_execution").exists()
    assert not solve_queue.list_jobs()


@pytest.mark.parametrize("shape", SHAPES)
def test_the_plan_never_reads_ready_or_completed(baseline, shape):
    domain, cases = SHAPES[shape]
    eid = plan(domain, cases)["experiment_id"]
    for view in (ex.get_experiment(eid), ex.list_experiments()["items"][0]):
        assert view["status"] == "planned"
        assert view["executed"] is False and view["execution_available"] is False
        assert view["preflight"] == {"status": "not_prepared"}
        assert view["unsupported"] == {
            "error_kind": "experiment_domain_unsupported",
            "reason": ex.COMMERCIAL_UNSUPPORTED,
        }
        assert view["note"] == ex.COMMERCIAL_UNSUPPORTED


def test_the_reason_names_why_and_where_without_an_api_path(baseline):
    detail = refused(
        ex.prepare_experiment, plan(*SHAPES["commercial domain"])["experiment_id"]
    )
    message = detail["message"]
    assert "no isolated commercial recalculation is reachable" in message
    assert "Sensitivities section in Results" in message
    assert "/api/" not in message
    from harness.catalogue import TOOLS

    described = {
        t["name"]: t["description"]
        for t in TOOLS
        if t["name"] in ("start_experiment", "prepare_experiment", "advance_experiment")
    }
    assert len(described) == 3
    for text in described.values():
        assert (
            "no isolated commercial recalculation is reachable" in text
            and "/api/" not in text
        )


def test_a_supported_network_plan_still_prepares(baseline):
    eid = plan("network", [{"id": "net", "changes": [NETWORK]}])["experiment_id"]
    view = ex.prepare_experiment(eid)
    assert view["preflight"]["status"] == "validated" and "unsupported" not in view


def test_a_commercial_case_reads_unavailable_in_a_comparison(baseline):
    from tests.test_experiment_comparison import completed_case

    low, _ = completed_case(20, "low")
    eid = plan(*SHAPES["commercial domain"])["experiment_id"]
    report = tool("compare_experiments", experiment_id=eid, baseline_experiment_id=low)
    assert not report["comparable"]
    assert report["case"]["status"] == "unavailable"
    assert report["case"]["last_error"] == "experiment_domain_unsupported"


@pytest.mark.parametrize(
    "cases", [None, [None], [{"changes": None}], [{"changes": [{"path": None}]}]]
)
def test_malformed_input_reads_supported_without_raising(cases):
    assert ex.unsupported_reason("network", cases) is None
