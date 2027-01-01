"""Run one shipped Energy Hub week from project creation to a checked Word report."""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
TEMPLATES = ("eh_datacenter", "eh_h2_hub", "eh_microgrid")
STAGES = ("project", "preflight", "solve", "readback", "report", "checks")
TIME_LIMIT = 20 * 60
MEMORY_LIMIT = 5_000_000_000
LOCAL_TEXT = "[no model in this run]"
TABLE_ID = "smoke_saved_result"
TABLE_HEADERS = ("Saved solve result", "Value")
PROVIDERS = (
    "ANTHROPIC",
    "OPENAI",
    "MOONSHOT",
    "DASHSCOPE",
    "XAI",
    "OLLAMA",
    "LM_STUDIO",
    "PYPSA_GUI_OPENAI",
    "PYPSA_GUI_LLM",
    "GRIDSPINE",
    "SMOKE_PROVIDER",
)
ADDRESS_NAMES = frozenset(
    f"{provider}_{suffix}"
    for provider in PROVIDERS
    for suffix in ("BASE_URL", "ENDPOINT", "URL")
) | {"LIVEKIT_URL", "OPENAI_API_BASE"}


class StageStop(Exception):
    def __init__(self, verdict, reason):
        super().__init__(reason)
        self.verdict = verdict


def _row(stage, verdict, reason, seconds=0.0):
    return {
        "stage": stage,
        "verdict": verdict,
        "reason": " ".join(reason.split()),
        "seconds": round(seconds, 3),
    }


def run_stages(actions, publish=lambda _rows: None):
    rows = []
    for stage in STAGES:
        start = time.monotonic()
        if rows and rows[-1]["verdict"] != "ok":
            rows.append(_row(stage, "skipped", "earlier stage did not pass"))
        else:
            try:
                reason = actions[stage]()
            except StageStop as exc:
                rows.append(
                    _row(stage, exc.verdict, str(exc), time.monotonic() - start)
                )
            except Exception as exc:
                rows.append(
                    _row(
                        stage,
                        "failed",
                        f"{type(exc).__name__}: {exc}",
                        time.monotonic() - start,
                    )
                )
            else:
                rows.append(_row(stage, "ok", reason, time.monotonic() - start))
        publish(rows)
    return rows


def exit_code(rows):
    return int(len(rows) != len(STAGES) or any(row["verdict"] != "ok" for row in rows))


def _scrub_keys():
    for name in tuple(os.environ):
        upper = name.upper()
        if (
            upper.endswith(("_API_KEY", "_API_SECRET"))
            or upper.startswith("PYPSA_GUI_LLM_KEY__")
            or upper == "KIMI_KPI_KEY"
        ):
            del os.environ[name]


def _loopback(address):
    try:
        parts = urlsplit(address)
        if (
            parts.scheme not in {"http", "https", "ws", "wss"}
            or parts.port == 0
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
        ):
            return False
        if parts.hostname == "localhost":
            return True
        return ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        return False


def check_provider_addresses():
    from services.llm_config import profiles_path

    for name in sorted(set(os.environ).intersection(ADDRESS_NAMES)):
        if (address := os.environ[name].strip()) and not _loopback(address):
            raise StageStop("refused", f"{name} must use a localhost address")

    # The profile store holds addresses, with credentials kept separately.
    path = profiles_path()
    try:
        profiles = json.loads(path.read_text(encoding="utf-8"))["profiles"]
        if not isinstance(profiles, list):
            raise ValueError("expected profiles list")
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError):
        raise StageStop(
            "refused",
            "configured provider addresses in llm-profiles.json could not be checked",
        ) from None
    for profile in profiles:
        address = profile.get("base_url") if isinstance(profile, dict) else None
        if address is not None and (
            not isinstance(address, str) or not _loopback(address)
        ):
            raise StageStop(
                "refused", "llm-profiles.json provider addresses must use localhost"
            )


def child_environment(directory):
    _scrub_keys()
    # Keep only OS/locale inputs. Application roots, provider settings, proxy
    # configuration and all other ambient variables stay outside the worker.
    env = {
        name: os.environ[name]
        for name in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT")
        if name in os.environ
    }
    dirs = {
        key: str(directory / value)
        for key, value in {
            "HOME": "runtime",
            "PYPSAGUI_APP_DATA_DIR": "app-data",
            "PROJECTS_ROOT": "projects",
            "LEGACY_ROOT": "legacy",
            "FLAT_PROJECTS_ROOT": "flat",
            "XDG_CACHE_HOME": "cache",
            "MPLCONFIGDIR": "matplotlib",
            "TMPDIR": "tmp",
        }.items()
    }
    for path in dirs.values():
        Path(path).mkdir()
    env.update(dirs)
    env.update(
        dict.fromkeys(
            (
                "OPENBLAS_NUM_THREADS",
                "MKL_NUM_THREADS",
                "OMP_NUM_THREADS",
                "NUMEXPR_NUM_THREADS",
                "POLARS_MAX_THREADS",
                "GRIDSPINE_WORKERS",
                "PYTHONDONTWRITEBYTECODE",
                "PYTHON_DOTENV_DISABLED",
            ),
            "1",
        )
    )
    env.update(
        {
            "DATABASE_URL": "sqlite+pysqlite:///:memory:",
            "SECRET_KEY": "smoke-fixture-key-for-isolated-in-memory-database",
            "PYTHONPATH": os.pathsep.join(map(str, (BACKEND, BACKEND.parents[1]))),
            "SMOKE_STAGE_JOURNAL": str(directory / "stages.json"),
        }
    )
    return env


def install_offline_guard():
    def deny_network(event, args):
        if (
            event == "socket.__new__"
            and args[1] != socket.AF_UNIX
            or event
            in {
                "socket.getaddrinfo",
                "socket.gethostbyname",
                "socket.gethostbyaddr",
                "socket.getnameinfo",
            }
        ):
            raise PermissionError("network is disabled for this smoke run")

    sys.addaudithook(deny_network)


def launch_child(command, *, env, stdout):
    with subprocess.Popen(
        command,
        env=env,
        stdout=stdout,
        stderr=subprocess.STDOUT,
        cwd=BACKEND,
        start_new_session=True,
    ) as child:
        try:
            return child.wait(timeout=TIME_LIMIT)
        except BaseException:
            # Include solver helpers if any child is still winding down.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            raise


def _finish_failure(rows, reason, seconds=0.0, verdict="failed"):
    # A worker can die after it writes the final verdict but before clean exit.
    if len(rows) == len(STAGES):
        rows.pop()
    stage = STAGES[len(rows)]
    rows.append(_row(stage, verdict, reason, seconds))
    for skipped in STAGES[len(rows) :]:
        rows.append(_row(skipped, "skipped", "earlier stage did not pass"))
    return rows


def run_in_child(template, directory):
    if os.name != "posix":
        return _finish_failure(
            [], "POSIX worker resource limits are required", verdict="refused"
        )
    env = child_environment(directory)
    worker = [sys.executable, "-m", "smoke.start_to_report", "--worker", template]
    journal = Path(env["SMOKE_STAGE_JOURNAL"])
    started = time.monotonic()
    with (directory / "worker.log").open("w", encoding="utf-8") as log:
        try:
            status = launch_child(worker, env=env, stdout=log)
            problem = f"worker exited {status}; see worker.log"
        except subprocess.TimeoutExpired:
            status, problem = None, "over 20 min"
        except OSError as exc:
            status, problem = None, f"could not start worker: {exc}"

    try:
        rows = json.loads(journal.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    if status == 0 and len(rows) == len(STAGES):
        return rows
    seconds = max(0.0, time.monotonic() - started - sum(row["seconds"] for row in rows))
    return _finish_failure(rows, problem, seconds)


def require_optimal(status, condition):
    if status not in {"ok", "optimal"} or condition != "optimal":
        raise StageStop("failed", f"solve {status}: {condition}")


class LocalProvider:
    """The generator consumes a text event containing its SectionDraft JSON."""

    def stream(self, _request):
        yield SimpleNamespace(
            type="text_delta",
            text=json.dumps({"section_id": "local", "paragraphs": [LOCAL_TEXT]}),
        )


def _display(value):
    from services.reports.formatting import fmt_number

    return value if isinstance(value, str) else fmt_number(value)


def compare_docx(path, expected):
    """Match labeled cells in the written document, using published table precision."""
    from docx import Document

    observed = {}
    for table in Document(path).tables:
        rows = iter(table.rows)
        header = next(rows, None)
        if header and tuple(cell.text for cell in header.cells) == TABLE_HEADERS:
            for row in rows:
                label, value = (cell.text for cell in row.cells)
                observed.setdefault(label, []).append(value)
    return [
        f"{label}: saved {_display(value)}, document {', '.join(observed.get(label, ())) or '(missing)'}"
        for label, value in expected.items()
        if observed.get(label) != [_display(value)]
    ]


class Journey:
    def __init__(self, template, output):
        self.template = template
        self.project = output / "projects" / template
        self.docx = output / "report.docx"

    def project_from_template(self):
        from project_templates import eh_templates as templates
        from routers.projects import _save_context, _solver_config_from_dict
        from services.project_context import ProjectContext

        network = templates.BUILDERS[self.template]()
        if len(network.snapshots) != 168:
            raise StageStop(
                "refused", "the shipped template no longer uses its representative week"
            )
        self.config = _solver_config_from_dict(templates.solver_config(self.template))
        self.config.solver_options["threads"] = 1
        self.project.mkdir()
        if self.template in templates.PRICE_SERIES:
            templates.PRICE_SERIES[self.template](self.project)
        if (island := templates.island_config(self.template)) is not None:
            (self.project / templates.ISLAND_FILE).write_text(
                json.dumps(island), encoding="utf-8"
            )
        self.ctx = ProjectContext(network, storage_dir=str(self.project))
        self.ctx.solver_state["solver_config"] = self.config
        _save_context(self.ctx, self.template, storage_dir=self.project)
        return f"{self.template}, {len(network.snapshots)} hourly snapshots"

    def preflight(self):
        from services.validation_service import validate_for_run

        issues = validate_for_run(self.ctx.network, self.config)
        messages = [
            f"{issue.severity} [{issue.code}] {issue.message}" for issue in issues
        ]
        if any(issue.severity == "error" for issue in issues):
            raise StageStop("refused", " | ".join(messages))
        return " | ".join(messages) or "no validation issues"

    def solve(self):
        import queue
        import threading

        from routers.projects import _save_context
        from routers.simulation import _compute_run_objective
        from services import helper_share, solve_snapshot
        from services.pypsa_service import PyPSAService
        from services.solver_service import run_simulation
        from services.study_chain.run_record import RunRecord

        ctx = self.ctx
        logs = queue.SimpleQueue()
        record = RunRecord(self.project, self.config, logs)

        @solve_snapshot.keeper
        def update_state(**values):
            ctx.solver_state.update(values)

        start = time.monotonic()
        token = PyPSAService.bind_request_context(ctx)
        try:
            with PyPSAService.solving_context(ctx), helper_share.given(1):
                status, condition = run_simulation(
                    self.config,
                    ctx.network,
                    ctx.mutation_lock,
                    threading.Event(),
                    logs,
                    state_update=record.through(update_state),
                )
            require_optimal(status, condition)
            objective = _compute_run_objective(ctx.network, self.config)
            update_state(
                status="completed",
                condition=condition,
                objective=objective,
                solve_time=time.monotonic() - start,
            )
            _save_context(
                ctx, self.template, storage_dir=self.project, expect=self.template
            )
            record.write()
        finally:
            PyPSAService.reset_request_context(token)
            while not logs.empty():
                print(logs.get_nowait(), file=sys.stderr)
        return "optimal solution saved"

    def _saved_context(self):
        from routers.projects import _hydrate_context_from_disk
        from services.project_context import ProjectContext

        ctx = ProjectContext(None, storage_dir=str(self.project))
        _hydrate_context_from_disk(ctx, self.project, self.template)
        return ctx

    @staticmethod
    def _figures(ctx):
        from dataclasses import asdict

        from routers.simulation import _compute_run_objective
        from services.results.lost_load import lost_load_payload

        n, state = ctx.network, ctx.solver_state
        if state["status"] != "completed":
            raise ValueError("the saved project did not reopen as completed")
        require_optimal("ok", state["condition"])
        config = state["solver_config"]
        cost = _compute_run_objective(n, config)
        if cost is None or not math.isfinite(cost):
            raise ValueError("the saved solve has no finite total system cost")
        lost_load = lost_load_payload(
            n, state.get("last_lost_load"), lambda: asdict(config)
        )
        figures = {
            "Solve status": state["condition"],
            "Total system cost (EUR)": float(cost),
            "Missed load (MWh)": lost_load["total_mwh"],
        }
        for component, frame, field, unit in (
            ("Generator", n.generators, "p_nom_opt", "MW"),
            ("Storage unit", n.storage_units, "p_nom_opt", "MW"),
            ("Store", n.stores, "e_nom_opt", "MWh"),
            ("Link", n.links, "p_nom_opt", "MW"),
            ("Line", n.lines, "s_nom_opt", "MVA"),
            ("Transformer", n.transformers, "s_nom_opt", "MVA"),
        ):
            if not frame.empty:
                for name, value in frame[field].items():
                    if not math.isfinite(value):
                        raise ValueError(
                            f"the saved size of {component} {name} is not finite"
                        )
                    figures[f"{component} {name} ({unit})"] = float(value)
        return figures

    def readback(self):
        self.figures = self._figures(self._saved_context())
        return "; ".join(
            f"{label} = {_display(value)}" for label, value in self.figures.items()
        )

    def report(self):
        from models.report import Section, Table, TableRef
        from services.pypsa_service import PyPSAService
        from services.reports.docx_writer import render_document_docx
        from services.reports.evidence import collect_evidence
        from services.reports.network_chapters import read_sources
        from services.reports.report_job import prepare_report_job, run_report_job

        saved = self._saved_context()
        token = PyPSAService.bind_request_context(saved)
        try:
            self.evidence = collect_evidence(
                study_report=None,
                eh_report=None,
                worksheet=None,
                network=read_sources(self.project),
            )
        finally:
            PyPSAService.reset_request_context(token)
        job = prepare_report_job(
            project_name=self.template,
            project_dir=self.project,
            evidence=self.evidence,
            figure_pngs={},
            profile=SimpleNamespace(id="offline", model="fixed"),
            provider=LocalProvider(),
        )
        # Give the smoke read-back an explicit home in the report. It includes
        # the saved solve status and per-asset sizes, beyond the chapters' aggregates.
        job.document.tables[TABLE_ID] = Table(
            table_id=TABLE_ID,
            columns=list(TABLE_HEADERS),
            right_columns=[1],
            rows=[
                [label, _display(value)]
                for label, value in self._figures(saved).items()
            ],
        )
        job.document.sections.append(
            Section(
                section_id=TABLE_ID,
                heading="Saved solve results",
                source="code",
                status="ok",
                blocks=[TableRef(table_id=TABLE_ID)],
            )
        )
        self.document = run_report_job(job)
        if job.record["status"] != "done" or job.record["prose_failures"]:
            raise ValueError("report text generation did not finish cleanly")
        self.docx.write_bytes(render_document_docx(self.document, figure_bytes={}))
        return "report.docx written with fixed local text"

    def checks(self):
        from docx import Document

        from services.reports import deliverable_check, number_audit
        from services.reports.evidence import flatten_numbers

        findings = deliverable_check.check(self.document)
        paragraphs = [
            p.text
            for p in Document(self.docx).paragraphs
            if p.text.startswith(LOCAL_TEXT)
        ]
        numbers = number_audit.audit(paragraphs, flatten_numbers(self.evidence))
        failures = [f"{item.heading}: {item.kind}" for item in findings]
        expected_paragraphs = sum(
            section.source == "llm" for section in self.document.sections
        )
        if not paragraphs or len(paragraphs) != expected_paragraphs:
            failures.append("fixed local text missing from report.docx")
        failures.extend(f"unverified number {token}" for token in numbers.unverified)
        for section in self.document.sections:
            failures.extend(
                f"{section.heading}: unverified number {token}"
                for token in section.audit.unverified
            )
        failures.extend(compare_docx(self.docx, self.figures))
        if failures:
            raise StageStop("failed", " | ".join(failures))
        return f"deliverable and number audits passed; {len(self.figures)} saved values match"


def _worker(template):
    import resource

    _scrub_keys()
    install_offline_guard()
    # Ignore backend/.env as well as the inherited provider environment.
    from settings import Settings

    Settings.model_config["env_file"] = None
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = MEMORY_LIMIT if hard == resource.RLIM_INFINITY else min(hard, MEMORY_LIMIT)
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    journal = Path(os.environ["SMOKE_STAGE_JOURNAL"])
    journey = Journey(template, journal.parent)

    def publish(rows):
        pending = journal.with_suffix(".tmp")
        pending.write_text(json.dumps(rows), encoding="utf-8")
        pending.replace(journal)

    # A handled stage failure still exits the worker cleanly. The CLI owns its verdict.
    run_stages(
        dict(
            zip(
                STAGES,
                (
                    journey.project_from_template,
                    journey.preflight,
                    journey.solve,
                    journey.readback,
                    journey.report,
                    journey.checks,
                ),
                strict=True,
            )
        ),
        publish,
    )


def _render(template, rows, as_json):
    payload = {"template": template, "stages": rows}
    if not rows:
        payload.update(error="unknown template", available_templates=list(TEMPLATES))
    if as_json:
        print(json.dumps(payload))
    elif rows:
        for row in rows:
            print(
                f"{row['stage']:10} {row['verdict']:7} {row['seconds']:8.3f}s  {row['reason']}"
            )
    else:
        print(
            f"Unknown template {template!r}. Available: {', '.join(TEMPLATES)}.",
            file=sys.stderr,
        )


def main(argv=None):
    _scrub_keys()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template")
    parser.add_argument(
        "--out", type=Path, help="keep results and report in this empty directory"
    )
    parser.add_argument(
        "--json", action="store_true", help="emit machine-readable stage verdicts"
    )
    args = parser.parse_args(argv)
    if args.template not in TEMPLATES:
        _render(args.template, [], args.json)
        return 2
    try:
        check_provider_addresses()
        if args.out is None:
            with tempfile.TemporaryDirectory(prefix="start-to-report-") as output:
                rows = run_in_child(args.template, Path(output))
        else:
            output = args.out.resolve()
            output.mkdir(parents=True, exist_ok=True)
            if any(output.iterdir()):
                raise StageStop("refused", "--out directory must be empty")
            rows = run_in_child(args.template, output)
    except StageStop as exc:
        rows = _finish_failure([], str(exc), verdict=exc.verdict)
    except OSError as exc:
        rows = _finish_failure(
            [], f"cannot use output directory: {exc}", verdict="refused"
        )
    _render(args.template, rows, args.json)
    return exit_code(rows)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker" and sys.argv[2] in TEMPLATES:
        _worker(sys.argv[2])
    else:
        raise SystemExit(main())
