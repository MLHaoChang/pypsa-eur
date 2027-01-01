"""Behavior of the offline smoke CLI. No test invokes a solver."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from smoke import start_to_report as smoke

STAGES = ("project", "preflight", "solve", "readback", "report", "checks")
COMMAND = ["eh_datacenter", "--json"]


@pytest.fixture(autouse=True)
def no_solver(monkeypatch):
    monkeypatch.setattr(
        smoke, "launch_child", lambda *a, **kw: pytest.fail("unexpected worker launch")
    )


@pytest.fixture
def actions():
    return dict.fromkeys(STAGES, lambda: "finished")


@pytest.mark.parametrize("stop", [0, 1, 2, 5])
def test_stages_stop_after_first_non_ok(stop):
    calls = []
    verdict = "refused" if stop < 2 else "failed"

    def action(name):
        calls.append(name)
        if name == STAGES[stop]:
            raise smoke.StageStop(verdict, "first line\nsecond line")
        return "finished"

    rows = smoke.run_stages({name: lambda name=name: action(name) for name in STAGES})
    assert calls == list(STAGES[: stop + 1])
    assert [row["stage"] for row in rows] == list(STAGES)
    assert [row["verdict"] for row in rows] == ["ok"] * stop + [verdict] + [
        "skipped"
    ] * (5 - stop)
    assert rows[stop]["reason"] == "first line second line"
    assert all(row["seconds"] >= 0 for row in rows)
    assert smoke.exit_code(rows) == 1


def test_failed_stage_followed_by_ok_is_still_failure(actions):
    rows = smoke.run_stages(actions)
    assert smoke.exit_code(rows) == 0
    rows[2]["verdict"] = "failed"
    assert rows[-1]["verdict"] == "ok"
    assert smoke.exit_code(rows) == 1


def test_exit_codes_and_json_contract(monkeypatch, tmp_path, capsys, actions):
    monkeypatch.setattr(smoke, "run_in_child", lambda *_: smoke.run_stages(actions))
    templates = "eh_datacenter, eh_h2_hub, eh_microgrid"
    assert smoke.main(["absent"]) == 2
    assert (
        capsys.readouterr().err == f"Unknown template absent. Available: {templates}.\n"
    )
    assert smoke.main(["absent", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)[
        "available_templates"
    ] == templates.split(", ")
    assert smoke.main(COMMAND) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["template"] == "eh_datacenter"
    assert [row["stage"] for row in payload["stages"]] == list(STAGES)
    assert all(row["verdict"] == "ok" for row in payload["stages"])
    assert smoke.main(["eh_datacenter"]) == 0
    assert "checks" in capsys.readouterr().out

    keep = tmp_path / "keep"
    keep.write_text("untouched")
    assert smoke.main([*COMMAND, "--out", str(tmp_path)]) == 1
    rows = json.loads(capsys.readouterr().out)["stages"]
    assert rows[0]["verdict"] == "refused"
    assert all(row["verdict"] == "skipped" for row in rows[1:])
    assert keep.read_text() == "untouched"


def test_nonoptimal_solve_reaches_cli(monkeypatch, capsys, actions):
    actions["solve"] = lambda: smoke.require_optimal("warning", "infeasible")
    monkeypatch.setattr(smoke, "run_in_child", lambda *_: smoke.run_stages(actions))
    assert smoke.main(COMMAND) == 1
    rows = json.loads(capsys.readouterr().out)["stages"]
    assert rows[2]["verdict"] == "failed" and "infeasible" in rows[2]["reason"]
    assert all(row["verdict"] == "skipped" for row in rows[3:])


def test_solve_timeout_reaches_cli(monkeypatch, capsys, actions):
    def timeout(_command, *, env, stdout):
        Path(env["SMOKE_STAGE_JOURNAL"]).write_text(
            json.dumps(smoke.run_stages(actions)[:2])
        )
        raise subprocess.TimeoutExpired("synthetic child", smoke.TIME_LIMIT)

    monkeypatch.setattr(smoke, "launch_child", timeout)
    assert smoke.main(COMMAND) == 1
    rows = json.loads(capsys.readouterr().out)["stages"]
    assert rows[2]["verdict"] == "failed" and rows[2]["reason"] == "over 20 min"
    assert all(row["verdict"] == "skipped" for row in rows[3:])


@pytest.mark.parametrize("stop", [1, 2, 5])
@pytest.mark.parametrize("complete", [False, True])
def test_abnormal_worker_exit_keeps_logged_verdict(
    monkeypatch, tmp_path, actions, stop, complete
):
    def stop_stage():
        verdict = "refused" if stop == 1 else "failed"
        raise smoke.StageStop(verdict, "original worker reason")

    actions[STAGES[stop]] = stop_stage
    expected = smoke.run_stages(actions)

    def killed(_command, *, env, stdout):
        journal = expected if complete else expected[: stop + 1]
        Path(env["SMOKE_STAGE_JOURNAL"]).write_text(json.dumps(journal))
        return -9

    monkeypatch.setattr(smoke, "launch_child", killed)
    assert smoke.run_in_child("eh_datacenter", tmp_path) == expected
    assert smoke.exit_code(expected) == 1


def test_real_child_does_not_receive_keys(monkeypatch, tmp_path):
    names = (
        "OPENAI_API_KEY ANTHROPIC_API_KEY MOONSHOT_API_KEY DASHSCOPE_API_KEY XAI_API_KEY "
        "KIMI_KPI_KEY PYPSA_GUI_LLM_KEY__CUSTOM PYPSA_GUI_OPENAI_API_KEY "
        "GridSpine_API_KEY LIVEKIT_API_SECRET"
    ).split()
    for name in names:
        monkeypatch.setenv(name, "synthetic-marker")
    env = smoke.child_environment(tmp_path)
    assert set(names).isdisjoint(os.environ)
    probe = "import os, sys; print([k for k in sys.argv[1:] if k in os.environ])"
    child = subprocess.run(
        [sys.executable, "-c", probe, *names],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert child.stdout.strip() == "[]"
    assert env["OMP_NUM_THREADS"] == env["GRIDSPINE_WORKERS"] == "1"


@pytest.mark.parametrize(
    "address",
    [
        "https://example.invalid",
        "http://localhost.example.invalid",
        "http://localhost@example.invalid",
        "http://localhost:port",
    ],
)
def test_outside_configured_provider_is_refused(monkeypatch, address, capsys):
    monkeypatch.setenv("OPENAI_BASE_URL", address)
    assert smoke.main(COMMAND) == 1
    rows = json.loads(capsys.readouterr().out)["stages"]
    assert rows[0]["verdict"] == "refused"
    assert "OPENAI_BASE_URL" in rows[0]["reason"] and address not in rows[0]["reason"]
    assert all(row["verdict"] == "skipped" for row in rows[1:])


@pytest.mark.parametrize(
    "address", ["http://localhost:8000/v1", "http://127.0.0.1:1", "http://[::1]:1"]
)
def test_local_configured_provider_is_allowed_without_a_request(monkeypatch, address):
    monkeypatch.setenv("OPENAI_BASE_URL", address)
    smoke.check_provider_addresses()


def test_fixed_provider_is_validated_by_report_generator():
    from services.reports.generator import generate_section

    draft = generate_section(
        smoke.LocalProvider(),
        base_request={"model": "local", "max_tokens": 128},
        section_id="executive_summary",
        title="Summary",
        slice={},
        language="en",
    )
    assert draft.paragraphs == ["[no model in this run]"]
    assert draft.section_id == "executive_summary"
    assert draft.repairs == 0


def test_report_checks_actual_named_cell_at_display_precision(tmp_path):
    from docx import Document

    report = tmp_path / "report.docx"
    doc = Document()
    table = doc.add_table(rows=0, cols=2)
    for label, display in (
        ("Saved solve result", "Value"),
        ("Solve status", "optimal"),
        ("Total system cost (EUR)", "1,240"),
        ("Battery size (MW)", "10.13"),
        ("Missed load (MWh)", "0.000"),
    ):
        row = table.add_row().cells
        row[0].text, row[1].text = label, display
    doc.add_paragraph("Unrelated capacity 10.12 MW")
    doc.save(report)
    expected = {
        "Solve status": "optimal",
        "Total system cost (EUR)": 1240.13,
        "Battery size (MW)": 10.12,
        "Missed load (MWh)": 0.0,
    }
    assert smoke.compare_docx(report, expected) == [
        "Battery size (MW): saved 10.12, document 10.13"
    ]
    expected["Battery size (MW)"] = 10.13
    assert smoke.compare_docx(report, expected) == []


def test_offline_guard_rejects_external_socket_without_contact():
    probe = (
        "from smoke.start_to_report import install_offline_guard; "
        "import socket; install_offline_guard(); socket.socket(socket.AF_INET)"
    )
    child = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True
    )
    assert child.returncode != 0
    assert "network is disabled for this smoke run" in child.stderr


def test_external_saved_profile_address_refuses_without_echo(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path))
    saved = {
        "profiles": [{"id": "synthetic", "base_url": "https://example.invalid/private"}]
    }
    (tmp_path / "llm-profiles.json").write_text(json.dumps(saved))
    assert smoke.main(COMMAND) == 1
    reason = json.loads(capsys.readouterr().out)["stages"][0]["reason"]
    assert "llm-profiles.json" in reason and "private" not in reason


@pytest.mark.parametrize(
    ("voll", "case", "expected"),
    [
        (100, "absent", None),
        (100, "empty", None),
        (100, "nonfinite", None),
        (100, "infinite", None),
        (100, "zero", "0.000"),
        (0, "absent", "not established"),
    ],
)
def test_saved_readback_requires_captured_missed_load(
    monkeypatch, tmp_path, actions, voll, case, expected
):
    import pandas as pd
    import pypsa
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n._objective, n._objective_constant = 42.0, 0.0
    capture = None
    if case != "absent":
        frame = pd.DataFrame({"grid": [0.0]}, index=n.snapshots)
        totals = {"nonfinite": float("nan"), "infinite": float("inf")}
        capture = {
            "lost_load_t": frame.iloc[:0] if case == "empty" else frame,
            "lost_load_total_mwh": totals.get(case, 0.0),
        }
    state = {
        "status": "completed",
        "condition": "optimal",
        "solver_config": SolverConfig(voll=voll),
        "last_lost_load": capture,
    }
    journey = smoke.Journey("eh_datacenter", tmp_path)
    saved = SimpleNamespace(network=n, solver_state=state)
    monkeypatch.setattr(journey, "_saved_context", lambda: saved)
    rows = smoke.run_stages(actions | {"readback": journey.readback})
    if expected is None:
        assert rows[3]["verdict"] == "failed" and "missed load" in rows[3]["reason"]
        assert [row["verdict"] for row in rows[4:]] == ["skipped", "skipped"]
    else:
        assert (
            rows[3]["verdict"] == "ok"
            and f"Missed load (MWh) = {expected}" in rows[3]["reason"]
        )
