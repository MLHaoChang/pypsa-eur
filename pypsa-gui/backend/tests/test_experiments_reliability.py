"""Reliability/study experiments are unsupported from chat (live-voice 10 PR2, GK B option A).

run_sensitivity_sweep takes network attributes only, and the adequacy study tools run on the
unchanged baseline, so no isolated path applies a reliability setting change to a case. A
reliability plan, or a reliability target beside a supported one, refuses as
`experiment_domain_unsupported` before any state is written and never reads ready or completed.
"""

# ruff: noqa: F811 -- Imported pytest fixtures are used as test arguments.

import pytest
from fastapi import HTTPException

from services import experiments as ex
from services.solve_queue import solve_queue
from tests.test_experiment_case_advancement import arm, tool
from tests.test_experiments_commercial import DISCOUNT, NETWORK, plan, refused, snapshot
from tests.test_workflow_tools import baseline  # noqa: F401

SCUC = {"path": "solver_config.scuc", "value_type": "boolean", "value": True}
VOLL = {"path": "solver_config.voll", "value_type": "number", "value": 5000}

# Written out, not read from the module, so dropping a root or a prefix there fails here.
ROOTS = [
    "reliability",
    "adequacy",
    "voll",
    "ens_cap_permyriad",
    "target_lole_h",
    "mc_draws",
    "site_archetype",
    "redundancy",
]
PREFIXED = [
    "scuc",
    "scuc_contingencies",
    "scuc_response_min",
    "reserve_fast_share",
    "reserve_spinning_duration_min",
]

PINNED = (
    "Reliability/study experiments cannot run from chat: no isolated path applies a reliability setting "
    "change to a case, so a case would change the baseline. Study the current network with run_fmea_sweep, "
    "run_mc_study or run_eh_study, or make a scenario with create_scenario, set its reliability options "
    "with update_solver_config and solve it."
)

SHAPES = {
    "reliability domain": ("reliability", [{"id": "n1", "changes": [SCUC]}]),
    "reliability domain with a network-shaped path": (
        "reliability",
        [{"id": "p", "changes": [NETWORK]}],
    ),
    "reliability case beside a network case": (
        "network",
        [{"id": "net", "changes": [NETWORK]}, {"id": "voll", "changes": [VOLL]}],
    ),
    "reliability target beside a network target": (
        "network",
        [{"id": "mixed", "changes": [NETWORK, SCUC]}],
    ),
    "upper-case nested reliability target in gridspine": (
        "gridspine",
        [{"id": "g", "changes": [{**VOLL, "path": "SOLVER_CONFIG.ENS_CAP_PERMYRIAD"}]}],
    ),
}


def change(path):
    return [
        {"id": "c", "changes": [{"path": path, "value_type": "number", "value": 1}]}
    ]


@pytest.mark.parametrize("root", ROOTS + PREFIXED)
@pytest.mark.parametrize("prefix", ["", "solver_config.", "Solver_Config."])
@pytest.mark.parametrize("case", [str.lower, str.upper])
def test_every_reliability_root_refuses_with_the_reliability_reason(root, prefix, case):
    path = prefix + case(root) + ".value"
    assert ex.unsupported_reason("network", change(path)) == ex.RELIABILITY_UNSUPPORTED
    assert (
        ex.unsupported_reason("network", change(prefix + case(root)))
        == ex.RELIABILITY_UNSUPPORTED
    )


@pytest.mark.parametrize(
    "path",
    [
        "Generator.reserve_gen.p_nom",
        "Generator.VOLL.marginal_cost",
        "Link.adequacy.p_nom",
        "StorageUnit.scuc.max_hours",
        "Generator.G1.voll",  # a network target names its class first
        "my_voll.x",
        "xreserve_y.z",
        "reliability_extra.x",
        "adequacy2.x",
        "sc.uc",  # segments, not substrings
        "solver_config.solver_config.voll",  # one prefix strip only
    ],
)
def test_network_targets_and_near_misses_are_never_caught(path):
    assert ex.unsupported_reason("network", change(path)) is None


def test_no_network_component_class_collides_with_a_reliability_root():
    from services.workflow_tools import _ATTRIBUTES

    for component in _ATTRIBUTES:
        first = component.lower()
        assert first not in ROOTS and not first.startswith(("scuc", "reserve_"))
        assert ex.unsupported_reason("network", change(f"{component}.G1.p_nom")) is None


def test_commercial_keeps_precedence_when_both_apply():
    both = [{"id": "m", "changes": [SCUC, DISCOUNT]}]
    assert ex.unsupported_reason("network", both) == ex.COMMERCIAL_UNSUPPORTED
    assert (
        ex.unsupported_reason("reliability", [{"id": "f", "changes": [DISCOUNT]}])
        == ex.COMMERCIAL_UNSUPPORTED
    )
    assert (
        ex.unsupported_reason("commercial", [{"id": "s", "changes": [SCUC]}])
        == ex.COMMERCIAL_UNSUPPORTED
    )


def test_the_table_has_one_row_per_unsupported_domain_commercial_first():
    assert [row[0] for row in ex.UNSUPPORTED_DOMAINS] == ["commercial", "reliability"]


@pytest.mark.parametrize("shape", SHAPES)
def test_prepare_and_advance_refuse_before_writing_anything(baseline, shape):
    _ctx, _project, root = baseline
    domain, cases = SHAPES[shape]
    eid = plan(domain, cases)["experiment_id"]
    before = snapshot(root)
    assert refused(ex.prepare_experiment, eid)["message"] == PINNED
    assert snapshot(root) == before
    with pytest.raises(HTTPException) as error:
        arm(eid)
    assert error.value.detail["error_kind"] == "experiment_domain_unsupported"
    assert error.value.detail["message"] == PINNED
    assert snapshot(root) == before
    assert not (root / "experiment_execution").exists()
    assert not solve_queue.list_jobs()


@pytest.mark.parametrize("shape", SHAPES)
def test_the_plan_never_reads_ready_or_completed(baseline, shape):
    eid = plan(*SHAPES[shape])["experiment_id"]
    for view in (ex.get_experiment(eid), ex.list_experiments()["items"][0]):
        assert view["status"] == "planned"
        assert view["executed"] is False and view["execution_available"] is False
        assert view["preflight"] == {"status": "not_prepared"}
        assert view["unsupported"] == {
            "error_kind": "experiment_domain_unsupported",
            "reason": PINNED,
        }


def test_the_reason_is_pinned_and_every_tool_it_names_exists(baseline):
    assert ex.RELIABILITY_UNSUPPORTED == PINNED
    assert "/api/" not in PINNED
    from harness.catalogue import TOOLS

    names = {t["name"] for t in TOOLS}
    for named in (
        "run_fmea_sweep",
        "run_mc_study",
        "run_eh_study",
        "create_scenario",
        "update_solver_config",
    ):
        assert named in PINNED and named in names
    described = {
        t["name"]: t["description"]
        for t in TOOLS
        if t["name"] in ("start_experiment", "prepare_experiment", "advance_experiment")
    }
    assert len(described) == 3
    for text in described.values():
        assert "no isolated path applies a reliability setting change to a case" in text


def test_a_reliability_case_reads_unavailable_in_a_comparison(baseline):
    from tests.test_experiment_comparison import completed_case

    low, _ = completed_case(20, "low")
    eid = plan(*SHAPES["reliability domain"])["experiment_id"]
    report = tool("compare_experiments", experiment_id=eid, baseline_experiment_id=low)
    assert not report["comparable"]
    assert report["case"]["status"] == "unavailable"
    assert report["case"]["last_error"] == "experiment_domain_unsupported"


def test_gridspine_still_reads_adapter_unavailable(baseline):
    _ctx, _project, root = baseline
    eid = plan("gridspine", [{"id": "g", "changes": [NETWORK]}])["experiment_id"]
    assert "unsupported" not in ex.get_experiment(eid)
    with pytest.raises(HTTPException) as error:
        ex.prepare_experiment(eid)
    assert error.value.detail["error_kind"] == "experiment_adapter_unavailable"
    assert not (root / "experiment_execution").exists()
