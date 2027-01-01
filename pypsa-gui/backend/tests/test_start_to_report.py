"""Behavior of the offline smoke CLI. No test invokes a solver."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from smoke import start_to_report as smoke

STAGES = ("project", "preflight", "solve", "readback", "report", "checks")


@pytest.mark.parametrize(
    ("stop", "verdict"), [(0, "refused"), (1, "refused"), (2, "failed"), (5, "failed")]
)
def test_stages_stop_after_first_non_ok(stop, verdict):
    calls = []

    def action(name):
        calls.append(name)
        if name == STAGES[stop]:
            raise smoke.StageStop(verdict, "first line\nsecond line")
        return "finished"

    results = smoke.run_stages(
        {name: lambda name=name: action(name) for name in STAGES}
    )
    assert calls == list(STAGES[: stop + 1])
    assert [row["stage"] for row in results] == list(STAGES)
    assert [row["verdict"] for row in results] == (
        ["ok"] * stop + [verdict] + ["skipped"] * (5 - stop)
    )
    assert results[stop]["reason"] == "first line second line"
    assert all(row["seconds"] >= 0 for row in results)
    assert smoke.exit_code(results) == 1


def test_failed_stage_followed_by_ok_is_still_failure():
    results = smoke.run_stages({name: lambda: "finished" for name in STAGES})
    assert smoke.exit_code(results) == 0
    results[2]["verdict"] = "failed"
    assert results[-1]["verdict"] == "ok"
    assert smoke.exit_code(results) == 1


def test_exit_codes_and_json_contract(monkeypatch, tmp_path, capsys):
    def run(_template, _directory):
        return smoke.run_stages({name: lambda: "finished" for name in STAGES})

    monkeypatch.setattr(smoke, "run_in_child", run)
    assert smoke.main(["absent", "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["available_templates"] == [
        "eh_datacenter",
        "eh_h2_hub",
        "eh_microgrid",
    ]
    assert smoke.main(["eh_datacenter", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["template"] == "eh_datacenter"
    assert [row["stage"] for row in payload["stages"]] == list(STAGES)
    assert all(row["verdict"] == "ok" for row in payload["stages"])
    assert smoke.main(["eh_datacenter"]) == 0
    assert "checks" in capsys.readouterr().out

    (tmp_path / "keep").write_text("untouched")
    assert smoke.main(["eh_datacenter", "--out", str(tmp_path), "--json"]) == 1
    rows = json.loads(capsys.readouterr().out)["stages"]
    assert rows[0]["verdict"] == "refused"
    assert all(row["verdict"] == "skipped" for row in rows[1:])
    assert (tmp_path / "keep").read_text() == "untouched"


def test_solve_failure_and_timeout_reach_cli(monkeypatch, capsys):
    def solve_failure(_template, _directory):
        return smoke.run_stages(
            {
                **dict.fromkeys(STAGES, lambda: "finished"),
                "solve": lambda: smoke.require_optimal("warning", "infeasible"),
            }
        )

    monkeypatch.setattr(smoke, "run_in_child", solve_failure)
    assert smoke.main(["eh_datacenter", "--json"]) == 1
    rows = json.loads(capsys.readouterr().out)["stages"]
    assert rows[2]["verdict"] == "failed" and "infeasible" in rows[2]["reason"]
    assert all(row["verdict"] == "skipped" for row in rows[3:])

    def timeout(_command, **kwargs):
        journal = Path(kwargs["env"]["SMOKE_STAGE_JOURNAL"])
        journal.write_text(json.dumps(rows[:2]))
        raise subprocess.TimeoutExpired("synthetic child", smoke.TIME_LIMIT)

    monkeypatch.undo()
    monkeypatch.setattr(smoke, "launch_child", timeout)
    assert smoke.main(["eh_datacenter", "--json"]) == 1
    rows = json.loads(capsys.readouterr().out)["stages"]
    assert rows[2]["verdict"] == "failed" and rows[2]["reason"] == "over 20 min"
    assert all(row["verdict"] == "skipped" for row in rows[3:])


def test_real_child_does_not_receive_keys(monkeypatch, tmp_path):
    names = (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "MOONSHOT_API_KEY",
        "DASHSCOPE_API_KEY",
        "XAI_API_KEY",
        "KIMI_KPI_KEY",
        "PYPSA_GUI_LLM_KEY__CUSTOM",
        "PYPSA_GUI_OPENAI_API_KEY",
        "GridSpine_API_KEY",
        "LIVEKIT_API_SECRET",
    )
    for name in names:
        monkeypatch.setenv(name, "synthetic-marker")
    env = smoke.child_environment(tmp_path)
    assert set(names).isdisjoint(os.environ)
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys; print([k for k in sys.argv[1:] if k in os.environ])",
            *names,
        ],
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
    monkeypatch.setattr(
        smoke,
        "run_in_child",
        lambda *_: pytest.fail("external address reached worker launch"),
    )
    monkeypatch.setenv("OPENAI_BASE_URL", address)
    assert smoke.main(["eh_datacenter", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["stages"][0]["verdict"] == "refused"
    assert "OPENAI_BASE_URL" in payload["stages"][0]["reason"]
    assert address not in payload["stages"][0]["reason"]
    assert all(row["verdict"] == "skipped" for row in payload["stages"][1:])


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
    table.add_row().cells[0].text = "Saved solve result"
    table.rows[0].cells[1].text = "Value"
    for name, display in (
        ("Solve status", "optimal"),
        ("Total system cost (EUR)", "1,240"),
        ("Battery size (MW)", "10.13"),
        ("Missed load (MWh)", "0.000"),
    ):
        row = table.add_row().cells
        row[0].text, row[1].text = name, display
    doc.add_paragraph("Unrelated capacity 10.12 MW")
    doc.save(report)
    expected = {
        "Solve status": "optimal",
        "Total system cost (EUR)": 1240.13,
        "Battery size (MW)": 10.12,
        "Missed load (MWh)": 0.0,
    }
    assert smoke.compare_docx(report, expected) == [
        "Battery size (MW): saved 10.12, document 10.13",
    ]
    expected["Battery size (MW)"] = 10.13
    assert smoke.compare_docx(report, expected) == []


def test_offline_guard_rejects_external_socket_without_contact():
    probe = (
        "from smoke.start_to_report import install_offline_guard; "
        "import socket; install_offline_guard(); "
        "socket.socket(socket.AF_INET, socket.SOCK_STREAM)"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "network is disabled for this smoke run" in result.stderr


def test_external_saved_profile_address_refuses_without_echo(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(
        smoke,
        "run_in_child",
        lambda *_: pytest.fail("external address reached worker launch"),
    )
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path))
    (tmp_path / "llm-profiles.json").write_text(
        json.dumps(
            {
                "profiles": [
                    {"id": "synthetic", "base_url": "https://example.invalid/private"}
                ]
            }
        )
    )
    assert smoke.main(["eh_datacenter", "--json"]) == 1
    reason = json.loads(capsys.readouterr().out)["stages"][0]["reason"]
    assert "llm-profiles.json" in reason
    assert "private" not in reason
