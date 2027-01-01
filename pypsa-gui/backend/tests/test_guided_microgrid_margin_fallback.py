import json

from harness import run_loops
from services import run_gates, run_profiles


def _task(loop):
    return {
        "run": {
            "stage": "result_gate",
            "profile": "eh_microgrid@1",
            "status": "running",
            "stages": {"result_gate": {"status": "active", "attempts": 1}},
        },
        "steps": [
            {
                "id": "result_gate.1",
                "tool": "run_coupling_loop",
                "engine": "eh.adequacy.lole",
                "status": "completed",
                "result": {"loop": loop},
            }
        ],
    }


def test_plateau_creates_one_margin_attempt_with_final_restore(tmp_path):
    task = _task({"iterations": [{"plateau": True, "ens_mwh": 0.0}]})
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    gate = {
        "verdict": "fail",
        "rules": [
            {
                "rule": "eh.adequacy.lole",
                "severity": "block",
                "verdict": "fail",
                "facts": [{}],
            }
        ],
    }
    assert run_loops.after_failed_result(
        path, task, gate, run_profiles.resolve("eh_microgrid@1")
    )
    step = task["steps"][1]
    assert step["tool"] == "run_margin_loop"
    assert step["args"]["restore"] == "final"
    assert task["run"]["guided_margin_attempted"] is True
    assert task["steps"][0]["superseded"] is True


def test_non_plateau_miss_still_ends_normally(tmp_path):
    task = _task({"iterations": [{"plateau": False, "ens_mwh": 0.0}]})
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    gate = {
        "verdict": "fail",
        "rules": [
            {
                "rule": "eh.adequacy.lole",
                "severity": "block",
                "verdict": "fail",
                "facts": [{}],
            }
        ],
    }
    assert not run_loops.after_failed_result(
        path, task, gate, run_profiles.resolve("eh_microgrid@1")
    )


def test_margin_result_uses_its_own_range_and_cost_and_undecided_never_passes():
    task = {
        "steps": [
            {
                "id": "result_gate.2",
                "engine": "eh.adequacy.lole",
                "guided_margin": True,
                "status": "completed",
                "result": {
                    "loop": {
                        "status": "unreachable",
                        "target_lole_h": 3.0,
                        "range_h": [1.95, 4.2],
                        "iterations": [{"cost_eur": 1234.0}],
                    }
                },
            }
        ]
    }
    reading = run_gates._loop_converged(
        run_gates.Env(task, None, None, None), {"id": "eh.adequacy.lole"}
    )
    assert isinstance(reading, run_gates.Looped) and reading.value is False
    assert "goal is 3.0 h" in reading.record["feeders_share"]
    assert "€1,234" in reading.record["feeders_share"]


def test_only_microgrid_grants_the_margin_fallback_final_restore():
    margin = {"tool": "run_margin_loop", "restore": "final"}
    for ref in ("eh_microgrid@1", "eh_microgrid_staged@1"):
        profile = run_profiles.resolve(ref)
        assert margin in profile["envelope"]["runs"]
        assert (
            run_loops.engine_rules(profile)[0]["engine"]["tool"] == "run_coupling_loop"
        )
    assert margin not in run_profiles.resolve("eh_h2_hub@1")["envelope"]["runs"]
