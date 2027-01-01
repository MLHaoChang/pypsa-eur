"""Focused boundary probes for Guided's microgrid reserve-margin hand-off."""

import json

from harness import run_loops
from services import run_gates, run_profiles


def _task(loop, *, profile="eh_microgrid@1"):
    return {
        "run": {"stage": "result_gate", "profile": profile, "status": "running",
                "stages": {"result_gate": {"status": "active", "attempts": 1}}},
        "steps": [{"id": "result_gate.1", "tool": "run_coupling_loop",
                   "engine": "eh.adequacy.lole", "status": "completed",
                   "result": {"loop": loop}}],
    }


def test_plateau_replaces_only_the_settled_coupling_attempt(tmp_path):
    task = _task({"iterations": [{"plateau": True, "ens_mwh": 0.0}]})
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    gate = {"verdict": "fail", "rules": [{"rule": "eh.adequacy.lole", "severity": "block",
                                               "verdict": "fail", "facts": [{}]}]}

    assert run_loops.after_failed_result(path, task, gate, run_profiles.resolve("eh_microgrid@1"))
    assert task["run"]["profile"] == "eh_microgrid_margin@1"
    assert task["run"]["guided_margin_attempted"] is True
    assert task["steps"][0]["superseded"] is True
    assert task["steps"][1]["tool"] == "run_margin_loop"


def test_a_non_plateau_miss_does_not_start_margin(tmp_path):
    task = _task({"iterations": [{"plateau": False, "ens_mwh": 0.0}]})
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    gate = {"verdict": "fail", "rules": [{"rule": "eh.adequacy.lole", "severity": "block",
                                               "verdict": "fail", "facts": [{}]}]}

    assert not run_loops.after_failed_result(path, task, gate, run_profiles.resolve("eh_microgrid@1"))
    assert task["run"]["profile"] == "eh_microgrid@1"


def test_margin_undecided_is_never_a_pass_and_names_goal_range():
    task = {"steps": [{"id": "result_gate.2", "tool": "run_margin_loop",
                        "engine": "eh.adequacy.lole", "guided_margin": True,
                        "status": "completed", "result": {"loop": {
                            "status": "not_confident", "target_lole_h": 3.0,
                            "range_h": [1.95, 4.2], "lever_star": 0.12}}}]}
    reading = run_gates._loop_converged(run_gates.Env(task, None, None, None),
                                        {"id": "eh.adequacy.lole"})
    assert isinstance(reading, run_gates.NoEvidence)
    assert reading.value == run_gates.LOOP_NOT_CONFIDENT

