"""Study-harness issue 66: an assistant run's queued solve is written back to the
project without losing what only the project held: the finished Energy Hub study
record, an unsaved market-pack pin and, for the solve itself, the common-cause
groups a contingency rule names.

Real project, runner, queue and HiGHS solve, as `test_harness_immutable_solve`."""

# ruff: noqa: F811 -- imported pytest fixtures
import json
import pathlib
import threading
import uuid

import pytest
from services import project_contents, solve_capture, solve_queue
from services.adequacy import island_config, ram_inputs
from services.commercial import market_packs as MP
from services.pypsa_service import PyPSAService
from tests.test_business_case_routes import _bc, _line
from tests.test_contingency_dispatch_wiring import CC, _REQ, _dc_project
from tests.test_harness_envelope import granted, profile  # noqa: F401
from tests.test_harness_envelope_atomic import eh, writer  # noqa: F401
from tests.test_harness_immutable_solve import (  # noqa: F401
    _enqueued,
    _terminal,
    baseline,
    ctx,
    detached,
    helpers_state,
    held_queue,
    session,
    site,
)

STUDY = {
    "status": "done",
    "id": "study-1",
    "network_revision": 0,
    "stages": [{"id": "lole", "status": "done"}],
}
#: The lasting part of STUDY as a reload gives it back.
KEPT = {**STUDY, "thread": None, "stop_event": None}


def _reloaded(root):
    """The project as a restart reads it: a new context hydrated from disk."""
    from routers.projects import _hydrate_context_from_disk

    fresh = PyPSAService.build_context()
    _hydrate_context_from_disk(fresh, pathlib.Path(root), "Tool Baseline")
    return fresh


def _pend(root, applied=None):
    """What an unsaved pack apply leaves on the open project."""
    pack = MP.get("no-1-2026")
    MP.set_pending(
        ctx().solver_state,
        pathlib.Path(root),
        pack,
        applied or {"reserve_products/x/id": "x"},
    )
    return pack


def _solved(job_id, queue, applied=True):
    queue.resume()
    job = _terminal(job_id)
    assert job["status"] == "completed", (job["error"], job["condition"])
    assert job["capture"]["applied"] is applied, job["capture"]
    return job


# ── the finished hub study ──────────────────────────────────────────────────


def test_the_finished_study_is_on_disk_after_the_applied_solve(eh, site, held_queue):
    _, root = site
    ctx().solver_state["eh_study"] = {
        **STUDY,
        "thread": None,
        "stop_event": None,
        "_run_evidence": pathlib.Path("x"),
    }
    job_id, _ = _enqueued(eh, site)
    _solved(job_id, held_queue)
    assert (
        _reloaded(root).solver_state["eh_study"] == KEPT
    )  # read back by the restricted unpickler
    assert (
        ctx().solver_state["eh_study"]["id"] == "study-1"
    )  # the open project still shows it


def test_a_project_that_is_not_open_keeps_its_study(eh, site, held_queue, monkeypatch):
    _, root = site
    ctx().solver_state["eh_study"] = dict(KEPT)
    job_id, _ = _enqueued(eh, site)
    from routers.projects import _save_context

    target = ctx()
    with (
        target.mutation_lock,
        target.solver_state_lock,
    ):  # only the disk holds the study from here on
        _save_context(
            target,
            "Tool Baseline",
            expect="Tool Baseline",
            storage_dir=pathlib.Path(root),
        )
    key = solve_queue.solve_queue._jobs[job_id].project_key
    real = PyPSAService.hydrate_or_adopt.__func__
    monkeypatch.setattr(
        PyPSAService,
        "hydrate_or_adopt",
        classmethod(
            lambda cls, k: (
                __import__("contextlib").nullcontext(None) if k == key else real(cls, k)
            )
        ),
    )
    _solved(job_id, held_queue)
    assert _reloaded(root).solver_state["eh_study"] == KEPT


def test_a_running_study_is_not_saved_and_the_finished_one_on_disk_stays(
    eh, site, held_queue
):
    from routers.projects import _save_context

    _, root = site
    ctx().solver_state["eh_study"] = dict(KEPT)
    target = ctx()
    with target.mutation_lock, target.solver_state_lock:
        _save_context(
            target,
            "Tool Baseline",
            expect="Tool Baseline",
            storage_dir=pathlib.Path(root),
        )
    job_id, _ = _enqueued(eh, site)
    stop = threading.Event()
    worker = threading.Thread(target=stop.wait)
    worker.start()
    try:
        ctx().solver_state["eh_study"] = {
            "status": "running",
            "id": "study-2",
            "thread": worker,
            "stop_event": stop,
        }
        _solved(job_id, held_queue)
        assert _reloaded(root).solver_state["eh_study"] == KEPT
        assert ctx().solver_state["eh_study"]["id"] == "study-2"
    finally:
        ctx().solver_state["eh_study"] = None
        stop.set()
        worker.join()


# ── the unsaved market-pack pin ─────────────────────────────────────────────


def test_the_pending_pin_is_written_with_the_config_it_belongs_to(eh, site, held_queue):
    _, root = site
    pack = _pend(root)
    job_id, _ = _enqueued(eh, site)
    _solved(job_id, held_queue)
    assert MP.read_pin(pathlib.Path(root))["pack_hash"] == pack.pack_hash
    assert ctx().solver_state.get(MP.PENDING_KEY) is None


def test_a_pin_that_cannot_be_written_stays_pending_and_the_result_is_applied(
    eh, site, held_queue, monkeypatch
):
    from services import change_log_service

    _, root = site
    _pend(root)
    pending, logged = ctx().solver_state[MP.PENDING_KEY], []
    job_id, _ = _enqueued(eh, site)

    def refuse(*_a):
        raise OSError("disk full")

    monkeypatch.setattr(MP, "write_pin", refuse)
    log = change_log_service.log
    monkeypatch.setattr(
        change_log_service, "log", lambda *a, **k: (logged.append(a), log(*a, **k))[1]
    )
    _solved(job_id, held_queue)
    assert ctx().solver_state[MP.PENDING_KEY] is pending
    assert not (pathlib.Path(root) / MP.PIN_FILE).exists()
    assert [
        a
        for a in logged
        if a[0] == "warn" and "pin could not be written (disk full)" in a[3]
    ], logged


def test_a_pin_for_another_folder_is_not_written(eh, site, held_queue, tmp_path):
    _, root = site
    _pend(tmp_path / "elsewhere")
    job_id, _ = _enqueued(eh, site)
    _solved(job_id, held_queue)
    assert not (pathlib.Path(root) / MP.PIN_FILE).exists()
    assert not (tmp_path / "elsewhere").exists()


def test_a_settings_change_while_the_job_waits_is_not_applied_and_keeps_the_pin(
    eh, site, held_queue
):
    from models.schemas import SolverConfigSchema
    from routers.simulation import update_solver_config

    _, root = site
    job_id, _ = _enqueued(eh, site)
    _pend(root)
    update_solver_config(
        SolverConfigSchema.model_validate({"mip_gap": 0.02}), None, None
    )
    job = _solved(job_id, held_queue, applied=False)
    assert job["capture"]["reason"] == "inputs_changed"
    assert ctx().solver_state.get(MP.PENDING_KEY) is not None
    assert not (pathlib.Path(root) / MP.PIN_FILE).exists()


def _put_finance(value):
    from routers import simulation

    simulation.put_finance(
        simulation.FinanceIn(
            finance={"currency": "EUR", "financial_close": f"{value}-01-01"}
        ),
        None,
    )


def _put_business_case(value):
    from routers import results

    results.put_business_case_inputs(
        results.BusinessCaseIn(business_case=_bc(_line(price=float(value)))), None
    )


@pytest.mark.parametrize("when", ["waiting", "solving"])
@pytest.mark.parametrize(
    "field,put",
    [("finance", _put_finance), ("business_case", _put_business_case)],
    ids=["finance", "business_case"],
)
def test_an_edit_no_solve_reads_is_kept_in_memory_and_on_disk(
    eh, site, held_queue, monkeypatch, field, put, when
):
    """No solve reads the finance or business-case inputs, so an edit moves
    neither the fingerprint nor the edit counter and the result is applied.
    The write-back saves the config the project holds then: memory and disk
    agree, with the edit and the pack's values the pin names."""
    from routers.projects import _solver_config_from_dict

    _, root = site
    root = pathlib.Path(root)
    pack = _pend(root)
    put(2030)
    first = getattr(ctx().solver_state["solver_config"], field)
    ctx().solver_state["eh_study"] = dict(KEPT)
    ctx().solver_state["investment_case_report"] = {"made": "before the solve"}
    job_id, _ = _enqueued(eh, site)
    if when == "waiting":
        put(2031)
        _solved(job_id, held_queue)
    else:  # after the solve, right before the write-back takes the locks
        queue_type = type(solve_queue.solve_queue)
        reached, edited, apply = (
            threading.Event(),
            threading.Event(),
            queue_type._apply_capture,
        )

        def applying(self, *args):
            reached.set()
            assert edited.wait(60)
            return apply(self, *args)

        monkeypatch.setattr(queue_type, "_apply_capture", applying)
        held_queue.resume()
        assert reached.wait(120)
        put(2031)
        edited.set()
        _solved(job_id, held_queue)
    held = ctx().solver_state["solver_config"]
    assert getattr(held, field) != first and "2031" in json.dumps(getattr(held, field))
    on_disk = json.loads((root / "solver_config.json").read_text())
    assert _solver_config_from_dict(on_disk) == held
    assert MP.read_pin(root)["pack_hash"] == pack.pack_hash
    # The study is of the inputs that were solved, which the edit is not; a
    # finance report made before the solve is never shown as this result's.
    assert ctx().solver_state["eh_study"] == KEPT
    assert _reloaded(root).solver_state["eh_study"] == KEPT
    assert ctx().solver_state["investment_case_report"] is None


def test_a_sidecar_landing_after_the_save_leaves_the_pin_and_the_study_right(
    eh, site, held_queue, monkeypatch
):
    """The result then reads as not the project's, but the config with the
    pack's values is on disk: its pin and the study must be there too."""
    from routers import projects

    _, root = site
    pack = _pend(root)
    ctx().solver_state["eh_study"] = dict(KEPT)
    real = projects._save_context

    def racing(*args, **kwargs):
        saved = real(*args, **kwargs)
        (pathlib.Path(root) / island_config.SIDECAR_NAME).write_text("{}")
        return saved

    job_id, _ = _enqueued(eh, site)
    monkeypatch.setattr(projects, "_save_context", racing)
    job = _solved(job_id, held_queue, applied=False)
    assert job["capture"]["reason"] == "inputs_changed"
    assert MP.read_pin(pathlib.Path(root))["pack_hash"] == pack.pack_hash
    assert _reloaded(root).solver_state["eh_study"] == KEPT


def test_an_ordinary_queued_solve_ends_with_the_same_study_and_config(
    eh, site, held_queue
):
    """The two ways to queue one project agree on disk."""
    _, root = site
    root = pathlib.Path(root)
    ctx().solver_state["eh_study"] = dict(KEPT)
    job_id, _ = _enqueued(eh, site)
    _solved(job_id, held_queue)
    captured = (
        _reloaded(root).solver_state["eh_study"],
        json.loads((root / "solver_config.json").read_text()),
    )
    row = solve_queue.solve_queue._jobs[job_id]
    held_queue.pause()
    plain, _ = solve_queue.solve_queue.enqueue_unique(
        row.project_id,
        project_key=row.project_key,
        storage_dir=row.storage_dir,
        solver_config_json=row.solver_config_json,
    )
    held_queue.resume()
    job = _terminal(plain.id)
    assert job["status"] == "completed" and job.get("capture") is None, job
    assert (
        _reloaded(root).solver_state["eh_study"],
        json.loads((root / "solver_config.json").read_text()),
    ) == captured


# ── the common-cause groups ─────────────────────────────────────────────────


def _groups(root, beta=0.1):
    (pathlib.Path(root) / ram_inputs.CC_FILE).write_text(
        json.dumps(
            {
                "schema": ram_inputs.SCHEMA,
                "version": 1,
                "groups": [
                    {
                        "name": "gas",
                        "kind": "gas_supply",
                        "members": ["G1", "G2"],
                        "beta": beta,
                    }
                ],
            }
        )
    )


def _island(root):
    """A valid island file that marks every load of the project critical."""
    units = {
        name: {"kind": "load", "critical": True} for name in ctx().network.loads.index
    }
    (pathlib.Path(root) / island_config.SIDECAR_NAME).write_text(
        json.dumps({"units": units, "requirements": _REQ})
    )


def test_a_contingency_rule_finds_its_groups_in_the_capture(eh, site):
    from routers.projects import _hydrate_context_from_disk
    from services.solver import contingency_dispatch as cd

    _, root = site
    _groups(root)
    _island(root)
    with ctx().mutation_lock, ctx().solver_state_lock:
        record = solve_capture.capture(ctx(), root, None)
    assert ram_inputs.CC_FILE in record["files"]
    solve_capture.verify(record)
    (
        pathlib.Path(root) / ram_inputs.CC_FILE
    ).unlink()  # the capture's copy is the one read
    private = PyPSAService.build_context()
    _hydrate_context_from_disk(private, pathlib.Path(record["dir"]), "Tool Baseline")
    private.storage_dir = record["dir"]
    with PyPSAService.solving_context(private):
        _, groups = cd.project_inputs()
    assert [g.name for g in groups] == ["gas"]


def test_groups_planted_in_a_capture_are_a_mismatch(eh, site):
    _, root = site
    with ctx().mutation_lock, ctx().solver_state_lock:
        record = solve_capture.capture(ctx(), root, None)
    (pathlib.Path(record["dir"]) / ram_inputs.CC_FILE).write_text("{}")
    with pytest.raises(solve_capture.CaptureMismatch, match=ram_inputs.CC_FILE):
        solve_capture.verify(record)


@pytest.mark.parametrize(
    "scenarios,changed", [([CC], True), ([], False)], ids=["rule_on", "rule_off"]
)
def test_a_groups_edit_changes_the_input_only_when_a_rule_uses_the_groups(
    eh, site, tmp_path, scenarios, changed
):
    """The write-back compare on a data centre whose rule loses two gensets at once."""
    target = ctx()
    target.network, root = _dc_project(tmp_path, beta=0.1)
    target.storage_dir = root
    target.solver_state["solver_config"].contingency_scenarios = scenarios
    with target.mutation_lock, target.solver_state_lock:
        manifest = solve_capture.verify(solve_capture.capture(target, root, None))
        assert solve_capture.unchanged(manifest, solve_capture.current(target, root))
        _dc_project(tmp_path, beta=0.2)
        assert (
            solve_capture.unchanged(manifest, solve_capture.current(target, root))
            is not changed
        )


@pytest.mark.parametrize("edited", [False, True], ids=["unchanged", "groups_edited"])
def test_a_rule_with_groups_is_written_back_to_a_project_that_is_not_open(
    eh, site, edited
):
    """After a restart only the disk holds the project: the compare must read
    the rule's groups from the project's folder, not call the rule refused."""
    from routers.projects import _hydrate_context_from_disk, _save_context

    _, root = site
    root, target = pathlib.Path(root), ctx()
    target.network, _ = _dc_project(root)
    target.solver_state["solver_config"].contingency_scenarios = [CC]
    _put_finance(2030)
    with target.mutation_lock, target.solver_state_lock:
        _save_context(target, "Tool Baseline", expect="Tool Baseline", storage_dir=root)
    opened = _reloaded(root)
    opened.storage_dir = str(root)
    with opened.mutation_lock, opened.solver_state_lock:
        record = solve_capture.capture(opened, root, None)
    manifest = solve_capture.verify(record)
    solved = PyPSAService.build_context()
    _hydrate_context_from_disk(solved, pathlib.Path(record["dir"]), "Tool Baseline")
    if edited:
        _dc_project(root, beta=0.2)
    # A finance edit saved while the job waited stays too.
    config = json.loads((root / "solver_config.json").read_text())
    finance = {**config["finance"], "financial_close": "2031-01-01"}
    (root / "solver_config.json").write_text(json.dumps({**config, "finance": finance}))
    job = solve_queue.SolveJob(
        id=uuid.uuid4(),
        project_id="Tool Baseline",
        storage_dir=str(root),
        capture=record,
    )
    solve_queue.solve_queue._apply_capture(job, solved, manifest, "completed")
    assert job.capture["applied"] is not edited, job.capture
    on_disk = json.loads((root / "solver_config.json").read_text())
    assert on_disk["finance"] == finance


@pytest.mark.parametrize("rule", [True, False], ids=["rule_on", "rule_off"])
def test_groups_saved_right_after_the_save_stop_the_result_only_with_a_rule(
    eh, site, monkeypatch, rule
):
    """A groups edit between the compare and the end of the write-back: the
    solve used the old groups, which matters only when a rule reads them."""
    from routers import projects

    _, root = site
    root, target = pathlib.Path(root), ctx()
    target.network, _ = _dc_project(root)
    target.solver_state["solver_config"].contingency_scenarios = [CC] if rule else []
    target.solver_state["eh_study"] = dict(KEPT)
    pack = _pend(root)
    with target.mutation_lock, target.solver_state_lock:
        record = solve_capture.capture(target, root, None)
    manifest = solve_capture.verify(record)
    solved = PyPSAService.build_context()
    projects._hydrate_context_from_disk(
        solved, pathlib.Path(record["dir"]), "Tool Baseline"
    )
    real = projects._save_context

    def racing(*args, **kwargs):
        saved = real(*args, **kwargs)
        _dc_project(root, beta=0.2)
        return saved

    monkeypatch.setattr(projects, "_save_context", racing)
    job = solve_queue.SolveJob(
        id=uuid.uuid4(),
        project_id="Tool Baseline",
        project_key=target.registry_key,
        storage_dir=str(root),
        capture=record,
    )
    solve_queue.solve_queue._apply_capture(job, solved, manifest, "completed")
    assert job.capture["applied"] is not rule, job.capture
    assert job.capture.get("reason") == ("inputs_changed" if rule else None)
    assert MP.read_pin(root)["pack_hash"] == pack.pack_hash
    assert target.solver_state.get(MP.PENDING_KEY) is None
    assert target.solver_state["eh_study"] == KEPT
    assert _reloaded(root).solver_state["eh_study"] == KEPT


def test_an_unused_groups_edit_while_the_job_waits_does_not_discard_the_result(
    eh, site, held_queue
):
    _, root = site
    _groups(root)
    job_id, _ = _enqueued(eh, site)
    _groups(root, beta=0.2)
    _solved(job_id, held_queue)
    assert (
        json.loads((pathlib.Path(root) / ram_inputs.CC_FILE).read_text())["groups"][0][
            "beta"
        ]
        == 0.2
    )


# ── no file of a project is forgotten ───────────────────────────────────────

_CAMPUS = (
    "the campus study's own; a solve reads campus_input.yaml only (island.campus_f_hz)"
)
_RECORD = "a record or a result of another run"
_SIDE = "a study, a report or a view reads it, no solve does"

#: Every project file no queued solve reads, and why. A solve that starts to
#: read one must move it into the capture (`solve_capture.sidecars`, or
#: `captured_only` for an input that is no sidecar).
NOT_READ_BY_A_SOLVE = {
    **dict.fromkeys(
        (
            "layout.json",
            "map_layout.json",
            "sites.json",
            "adequacy_worksheet.json",
            "asset_health.json",
            "adequacy_stress_scenarios.json",
            "cases.json",
        ),
        _SIDE,
    ),
    **dict.fromkeys(
        (
            "flow_acks.json",
            "flow_scope.json",
            "import_report.json",
            "reliability_exchange.json",
            "solve_snapshot.nc",
            *project_contents.IMPORTER_SIDECARS,
        ),
        _RECORD,
    ),
    "results_state.pkl": "the last solve's side results, wiped at the claim; the write-back carries the hub study over",
    "adequacy_maintenance.json": "maintenance windows: fmeca and the Monte Carlo read them",
    "library_refs.json": "pins of the config's Library refs, bound into the network when the settings are saved",
    "market_pack.json": "what the last pack apply wrote; the write-back writes a pending one",
    "sensitivity_case.json": "names the base a case's marker is read from: the capture holds that marker",
    "site_anchor.json": "read at pickup by the location gate, from the project as it is then (STUDY-GATE-1)",
    **{
        e.path: _CAMPUS
        for e in project_contents.TABLE
        if e.group == project_contents.CAMPUS
        and e.kind == project_contents.FILE
        and e.path != "campus_electrical/campus_input.yaml"
    },
}


def _project_files():
    return {e.path for e in project_contents.TABLE if e.kind == project_contents.FILE}


def test_every_project_file_is_captured_or_named_as_not_read():
    """A file added to the project table is in the capture or is named above."""
    held = set(solve_capture.solve_inputs())
    assert not held & set(NOT_READ_BY_A_SOLVE), "both captured and named as not read"
    assert _project_files() - held - set(NOT_READ_BY_A_SOLVE) == set(), (
        "decide: does a queued solve read it?"
    )
    assert set(NOT_READ_BY_A_SOLVE) - _project_files() == set(), (
        "no longer a project file"
    )
    assert held <= _project_files(), "the capture names a file no project has"


#: The files no copy of a project carries (`project_contents.NOT_CARRIED`),
#: pinned by name: a new one is read here once, against the solve's readers.
NOT_CARRIED_NOT_READ = frozenset(
    {
        ".eh_template.lock",
        ".metadata.lock",
        ".lock",
        ".uploads.lock",
        ".adequacy_ram_inputs.lock",
        "install.json",
        "HARMONIC_FILTER_NOT_EXPORTED.txt",
        "OUT_OF_DATE.txt",
        "secret-key",
        "live-fetch-audit.key",
        "chat.jsonl",
        "study_solve.nc",
        "study_solve.json",
        # The stored undo of a taken design: a run reads the network, never this.
        "before.nc",
        "before.json",
        "record.json",
        "investment_sensitivity.json",
        "scenario_bundle_result.json",
        "scenario_bundle_ram.json",
        "chosen.json",
        "control_settings.json",
        "control_settings.csv",
        "comments.json",
        "context.json",
        "generation.json",
        "thumb.png",
        "tracker.json",
        "tracker.lock",
        "campus_cost_basis.json",
        "campus_milp_basis.json",
        "campus_milp_summary.json",
        "campus_profile_used.json",
        "background_used.json",
        "contingency_list_used.json",
        "campus_ratings_library.yaml",
        "psse_status.json",
        "powerfactory_status.json",
        "judgment_source.json",
        "market_prices.json",
        "island_differences.json",
        "island_reserves_kept.json",
        "solve_check.json",
    }
)


def test_a_new_file_that_stays_behind_is_checked_against_the_solve_too():
    assert set(project_contents.NOT_CARRIED) == NOT_CARRIED_NOT_READ, (
        "decide: does a queued solve read it?"
    )


# ── the study step that a finished optimisation marks ───────────────────────


def _inputs(root):
    from services import study_chain

    return study_chain.chain_state(root)["stages"][0]


def test_an_applied_run_marks_the_inputs_with_the_rows_it_read(eh, site, held_queue):
    _, root = site
    marker = pathlib.Path(root) / "eh_template.json"
    held = (
        json.loads(marker.read_text()) if marker.exists() else {"id": "eh_datacenter"}
    )
    row = {"item": "PUE", "value": 1.2, "source": "assumed"}
    marker.write_text(json.dumps({**held, "ledger": [row]}))
    job_id, _ = _enqueued(eh, site)
    _solved(job_id, held_queue)
    assert _inputs(root)["status"] == "done"
    marker.write_text(json.dumps({**held, "ledger": [{**row, "value": 1.3}]}))
    assert _inputs(root)["stale_because"] == ["ledger:item:PUE"]


def test_a_run_whose_result_is_not_applied_marks_nothing(eh, site, held_queue):
    from models.schemas import SolverConfigSchema
    from routers.simulation import update_solver_config

    _, root = site
    job_id, _ = _enqueued(eh, site)
    update_solver_config(
        SolverConfigSchema.model_validate({"mip_gap": 0.02}), None, None
    )
    _solved(job_id, held_queue, applied=False)
    assert _inputs(root)["status"] == "not_run"
