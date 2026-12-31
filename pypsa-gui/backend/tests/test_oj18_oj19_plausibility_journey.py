"""Native screening journeys. Strict refusal is unsupported coverage, NOT admitted facts."""

import pytest

from services import chat_tools
from tests.journey_wire import run_journey
from tests.oj_grid import build_oj_grid
from tests.oj_grid_bad import build_oj_grid_bad, loss_capture
from tests.test_workflow_provider_parity import PROVIDERS
from tests.test_workflow_tools import helpers_state  # noqa: F401


@pytest.fixture
def seeded(client, install_network, session_ctx, bound_ctx):
    n = build_oj_grid_bad()
    install_network(n)
    assert client.post("/api/projects/oj-grid-bad").status_code == 200
    ctx = session_ctx(client)
    ctx.solver_state.update(
        status="completed",
        condition="optimal",
        last_lost_load=loss_capture(ctx.network),
    )
    with bound_ctx(client):
        yield ctx


@pytest.mark.parametrize(
    "kind,model,base_url,auth", PROVIDERS, ids=[p[0] for p in PROVIDERS]
)
def test_unchecked_oj19_returns_exactly_five_native_findings(
    seeded, kind, model, base_url, auth
):
    calls, results, frames, _ = run_journey(
        kind,
        model,
        base_url,
        auth,
        [
            lambda r: ("get_results", {"result_kind": "plausibility"}),
            lambda r: (None, {}),
        ],
        "Do these results make sense?",
        answer=lambda r: (
            "Native screening: " + " ".join(f["explanation"] for f in r[0]["findings"])
        ),
    )
    assert calls == ["get_results", None]
    got = results[0]
    assert [f["rule_id"] for f in got["findings"]] == [
        "lost_load",
        "branch_overload",
        "curtailment_share",
        "storage_simultaneous",
        "build_at_bound",
    ]
    assert [f["severity"] for f in got["findings"]] == [
        "error",
        "error",
        "warning",
        "warning",
        "warning",
    ]
    assert all(f["facts"] and f["threshold"] and f["basis"] for f in got["findings"])
    assert got["findings"][0]["facts"][0]["value"] == 12.0
    assert got["findings"][1]["facts"][0]["value"] == 1.6
    assert got["findings"][2]["facts"][0]["value"] == 0.6
    assert not [d for e, d in frames if e in {"error", "tool_error", "answer_approved"}]


@pytest.mark.parametrize(
    "kind,model,base_url,auth", PROVIDERS, ids=[p[0] for p in PROVIDERS]
)
def test_oj18_clean_real_highs_solve_reports_coverage(
    client, install_network, session_ctx, bound_ctx, kind, model, base_url, auth
):
    n = build_oj_grid()
    status, condition = n.optimize(
        solver_name="highs", solver_options={"threads": 1, "log_to_console": False}
    )
    assert condition == "optimal"
    install_network(n)
    assert client.post("/api/projects/oj-grid").status_code == 200
    ctx = session_ctx(client)
    ctx.solver_state.update(
        status="completed", condition="optimal", last_lost_load=None
    )
    res = client.get("/api/results/plausibility")
    assert res.status_code == 200, res.text
    assert res.json()["findings"] == []
    assert res.json()["coverage"]["rules"]["lost_load"]["not_evaluated"]
    with bound_ctx(client):
        calls, results, frames, _ = run_journey(
            kind,
            model,
            base_url,
            auth,
            [
                lambda r: ("get_results", {"result_kind": "plausibility"}),
                lambda r: (None, {}),
            ],
            "Do these results make sense?",
            answer="Native screening found no warnings; some rules could not run.",
        )
    assert calls == ["get_results", None] and results[0]["findings"] == []
    assert results[0]["coverage"]["rules"]["lost_load"]["not_evaluated"]
    assert not [d for e, d in frames if e in {"error", "tool_error", "answer_approved"}]


def test_checked_turn_keeps_ordinary_results_reads_closed(seeded, client, monkeypatch):
    """Issue 30 admits result_kind="plausibility" alone (see
    tests/assurance_acceptance/test_p1_plausibility_checked.py); an ordinary
    results read is still refused before its handler, and unstructured prose
    is never published as checked."""
    from tests.assurance_acceptance.support import (
        Harness,
        approval,
        public_text,
        text_turn,
        tool_turn,
    )

    # Positive native-read control: do not confuse an absent feature with a strict refusal.
    assert len(client.get("/api/results/plausibility").json()["findings"]) == 5
    calls = []
    original = chat_tools.DISPATCHERS["get_results"]

    def spy(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setitem(chat_tools.DISPATCHERS, "get_results", spy)
    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "strict")
    harness = Harness(client, monkeypatch)
    try:
        frames = harness.run(
            [
                tool_turn("get_results", {"result_kind": "lost_load"}),
                text_turn("Lost load is 12 MWh."),
                text_turn("Lost load is 12 MWh."),
            ]
        )
        assert calls == []
        assert "12 MWh" not in public_text(frames)
        assert approval(frames)["verdict"] == "limited"
    finally:
        from services import chat_service

        for sid in harness.session_ids:
            chat_service.drop_session(sid)


def test_unsolved_and_running_reads_refuse_without_all_pass(seeded, client):
    seeded.network._objective = None
    res = client.get("/api/results/plausibility")
    assert (
        res.status_code == 409
        and res.json()["detail"]["error_kind"] == "plausibility_results_unavailable"
    )
    seeded.network._objective = 1.0
    seeded.solver_state["status"] = "running"
    res = client.get("/api/results/plausibility")
    assert res.status_code == 409 and "findings" not in res.json()


def test_busy_lock_refuses_with_a_typed_kind_and_is_released_after_each_read(
    seeded, client
):
    """GK B on #851: a solve holds the lock for minutes, so the read never waits."""
    import threading

    from services.pypsa_service import PyPSAService

    lock, held, done = PyPSAService.get_lock(), threading.Event(), threading.Event()

    def hold():
        with lock:
            held.set()
            done.wait(30)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert held.wait(10)
        res = client.get("/api/results/plausibility")
        assert res.status_code == 409
        assert res.json()["detail"]["error_kind"] == "plausibility_results_unavailable"
        assert "being changed" in res.json()["detail"]["message"]
    finally:
        done.set()
        holder.join(10)
    assert client.get("/api/results/plausibility").status_code == 200
    # Released in finally after both the refused and the served read.
    assert lock.acquire(blocking=False)
    lock.release()


def test_historical_scope_and_loaded_provenance_are_explicit(seeded, client):
    got = chat_tools.get_results("plausibility", run_id="past-run")
    assert (
        got["status"] == "unavailable"
        and got["unavailable_kind"] == "historical_scope_mismatch"
    )
    res = client.get("/api/results/plausibility")
    assert res.status_code == 200
    assert res.json()["results_current"] is False
    assert res.json()["inputs_changed_since_solve"] is None


def test_other_organisation_cannot_read_the_seeded_results(seeded, other_org_client):
    res = other_org_client.get("/api/results/plausibility")
    assert res.status_code in (403, 404, 409)
    assert "findings" not in res.json()


def test_read_preserves_network_series_and_undo_history(seeded, client):
    import pandas as pd

    before = seeded.network.generators.copy(deep=True)
    dispatch = seeded.network.generators_t.p.copy(deep=True)
    history = client.get("/api/network/undo/info").json()
    assert client.get("/api/results/plausibility").status_code == 200
    pd.testing.assert_frame_equal(before, seeded.network.generators)
    pd.testing.assert_frame_equal(dispatch, seeded.network.generators_t.p)
    assert client.get("/api/network/undo/info").json() == history


def test_native_ens_report_is_the_cap_source_and_pf_is_not_relabelled(seeded, client):
    seeded.solver_state["adequacy_report"] = {
        "target": {
            "energy_target_set": True,
            "system": {"by_period": [{"period": "2026", "cap_mwh": 20.0}]},
        }
    }
    got = client.get("/api/results/plausibility").json()
    assert (
        got["findings"][1]["rule_id"] == "lost_load"
    )  # branch error ranks before within-cap loss warning
    assert got["findings"][1]["severity"] == "warning"
    assert (
        got["findings"][1]["basis"]
        == "services.adequacy.report.build_adequacy_report:target.system.by_period"
    )
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as blocked:
        chat_tools.get_results("plausibility", source="ac_pf")
    assert blocked.value.status_code == 409
    assert "LOPF" in blocked.value.detail["message"]


def test_existing_results_tool_does_not_reintroduce_a_removed_stub():
    import ast
    from pathlib import Path
    from harness.catalogue import RESULTS_ENUM, TOOLS

    assert "plausibility" in RESULTS_ENUM
    tree = ast.parse((Path(__file__).parents[1] / "smoke/qa_e2e.py").read_text())
    assignments = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "removed" for t in node.targets)
    ]
    assert len(assignments) == 1
    assert not ast.literal_eval(assignments[0].value) & {t["name"] for t in TOOLS}


def test_ac_pf_live_frames_are_not_mixed_with_lopf_loss_capture(seeded, client):
    seeded.network.generators_t.p.loc[:, "Solar"] = 0.0
    seeded.solver_state["ac_pf_results"] = {
        "generators_t.p": seeded.network.generators_t.p.copy()
    }
    seeded.solver_state["lopf_results"] = {
        "generators_t.p": seeded.network.generators_t.p * 0.4
    }
    res = client.get("/api/results/plausibility")
    assert res.status_code == 409
    assert res.json()["detail"]["error_kind"] == "plausibility_results_unavailable"


def test_known_input_changes_refuse_before_reinterpreting_old_dispatch(seeded, client):
    from services.workflow_tools import _network_input_fingerprint

    seeded.network.meta["assistant_solve_input_fingerprint"] = (
        _network_input_fingerprint(seeded)
    )
    seeded.network.meta["assistant_solve_exact_input_fingerprint"] = (
        _network_input_fingerprint(seeded, exact=True)
    )
    seeded.network.generators.loc["Gas", "marginal_cost"] += 1.0
    res = client.get("/api/results/plausibility")
    assert res.status_code == 409
    assert "out of date" in res.json()["detail"]["message"]


def test_a_schedule_edited_after_the_solve_never_reads_as_a_solver_error(
    client, install_network, session_ctx
):
    """E8-12: 30 MW came in on a schedule of 30 MW. Lowered to 10 MW since, the
    results are refused as out of date; where it is not known whether the inputs
    changed, the schedule is not evaluated."""
    import pandas as pd
    import pypsa

    from services import workflow_tools

    idx = pd.date_range("2030-01-01", periods=2, freq="h")
    n = pypsa.Network(snapshots=idx)
    n.add("Bus", ["grid", "site"])
    n.add("Generator", "market", bus="grid", p_nom=100.0, marginal_cost=60.0)
    n.add("Generator", "onsite", bus="site", p_nom=100.0, marginal_cost=90.0)
    n.add("Load", "load", bus="site", p_set=50.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=40.0, p_max_pu=0.75)
    assert n.optimize(solver_name="highs") == ("ok", "optimal")
    n.links["p_max_pu"] = 1.0
    n.links_t["eh_energization_mw"] = pd.DataFrame({"import": 30.0}, index=idx)
    install_network(n)
    assert client.post("/api/projects/scheduled").status_code == 200
    ctx = session_ctx(client)
    ctx.solver_state.update(status="completed", condition="optimal")

    def screen():
        res = client.get("/api/results/plausibility")
        if res.status_code != 200:
            return res.status_code, res.json()["detail"]["error_kind"]
        got = res.json()
        assert got["findings"] == []
        return 200, got["coverage"]["rules"]["branch_overload"]["verdict"]

    def lower(mw):
        ctx.network.links_t["eh_energization_mw"].loc[:, "import"] = mw

    lower(10.0)
    assert screen() == (200, "not_evaluated")
    lower(30.0)
    workflow_tools._record_solve_inputs(
        ctx.network, ctx.solver_state.get("solver_config")
    )
    assert screen() == (200, "passed")
    lower(10.0)
    assert screen() == (409, "plausibility_results_unavailable")
