"""The assistant's tools check the project they work on in one place.

A tool that names its project is judged by that project's role and saved rule
as well as the open one's (`harness.restrictions.capture`), and again by the
web route's own rule where the tool calls its handler. The checks run over the
whole table of `harness.named_projects`, so a tool added to it is covered."""

from __future__ import annotations

import contextlib
import io
import re
import uuid
from types import SimpleNamespace

import pypsa
import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from db.models import ChatRestriction, Project, ProjectMembership
from harness import catalogue, named_projects, restrictions
from harness.session import ChatSession
from services import chat_tools, project_write_gate
from services.project_context import ProjectContext
from services.project_write_gate import KIND, MESSAGE
from services.pypsa_service import PyPSAService
from tests import test_viewer_role_gate as gate

as_user = gate.as_user
baseline = gate.baseline
world = gate.world

TOOLS = {t["name"]: t for t in catalogue.TOOLS}
CHANGES = sorted(named_projects.CHANGES)


def _value(schema):
    """The smallest value a schema of the catalogue accepts."""
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return _value(schema[key][0])
    kind = schema.get("type")
    kind = kind[0] if isinstance(kind, list) else kind
    if kind == "object":
        properties = schema.get("properties", {})
        return {k: _value(properties.get(k, {})) for k in schema.get("required", [])}
    if kind == "array":
        return [_value(schema.get("items", {}))] * schema.get("minItems", 0)
    if kind == "boolean":
        return True
    if kind in ("integer", "number"):
        return schema.get("minimum", schema.get("maximum", 1))
    if "64" in schema.get("pattern", ""):
        return "a" * 64
    return "x" * max(1, schema.get("minLength", 1))


#: What a tool also needs to get past the checks of its arguments.
_MORE = {
    "apply_default_series": {"job_ids": ["x"]},
    "campus_set_island_config": {"config": {}},
    "compare_system_types": {"action": "abort"},
    "generate_load_profile": {"loads": ["x"]},
    "generate_series_profile": {"components": ["x"]},
}


def _args(tool, project):
    args = {**_value(TOOLS[tool]["input_schema"]), **_MORE.get(tool, {})}
    return {**args, **dict.fromkeys(named_projects.CHANGES[tool], project)}


@pytest.fixture
def named(world, as_user):
    """The viewer of the world's project, with a project of their own."""
    http = as_user(world["viewer"])
    made = http.post("/api/projects/from_template/eh_microgrid", params={"name": "Own"})
    assert made.status_code in (200, 201), made.text
    [own] = [c for c in PyPSAService._contexts.values() if c.loaded_project == "Own"]
    chat_tools.set_acting_user(world["viewer"])
    yield {
        **world,
        "own": own,
        "draft": ProjectContext(network=pypsa.Network()),
    }
    chat_tools.set_acting_user(None)


def _rule(named, project, mode, user="viewer"):
    with named["session_local"]() as db:
        db.merge(
            ChatRestriction(
                user_id=uuid.UUID(str(named[user])),
                project_id=uuid.UUID(str(project)),
                revision=uuid.uuid4(),
                mode=mode,
            )
        )
        db.commit()


@contextlib.contextmanager
def _opened(ctx):
    """`ctx` as the open project: `baseline` binds its own for the turn too."""
    binding = PyPSAService.bind_request_context(ctx)
    cell = PyPSAService._turn_cell.set([ctx])
    try:
        assert PyPSAService.get_active_context() is ctx
        yield
    finally:
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


def _dispatch(ctx, tool, args):
    """The call through the turn's own dispatcher, up to a card if it asks for one."""
    from harness.loop import dispatch_tool_call

    frames = []
    call = dispatch_tool_call(
        ChatSession(model="m"), {"id": "t1", "name": tool, "input": args}, []
    )
    try:
        with _opened(ctx):
            for event, payload in call:
                frames.append((event, payload))
                if event == "tool_pending_confirmation":
                    break
    finally:
        call.close()
    return frames


def _capture(ctx, tool, args):
    with _opened(ctx):
        return restrictions.capture(ChatSession(model="m"), tool, args)


# ── The table ─────────────────────────────────────────────────────────────────

#: Every other tool that is not a read: it works on the open project, or on
#: nothing a project holds. A new tool goes here or in a table.
OPEN_PROJECT_ONLY = frozenset(
    """
    abort_adequacy_study
    abort_business_case
    abort_investment_case
    abort_multi_objective_front
    abort_report_generation
    abort_simulation
    advance_experiment
    apply_business_case_preset
    apply_commercial_document_values
    apply_demand_from_excel
    apply_document_values
    apply_equipment_mapping
    apply_front_point
    apply_library_reference
    apply_project_changes
    attach_tariff
    batch_create_components
    batch_delete_components
    build_delivery
    bulk_update_components
    cancel_experiment
    cancel_task
    cascade_delete_bus
    cleanup_orphan_vintages
    clear_audit_log
    clear_chat_history
    clear_uploads
    cluster_network
    create_carrier
    create_chart
    create_component
    create_evidence_report
    define_participants
    delete_component
    delete_report
    delete_timeseries
    delete_upload
    delete_vintage_bounds
    derive_lengths_from_geometry
    discuss_project_run
    end_campaign
    export_asset_results
    export_chat_summary
    export_eh_report_docx
    export_experiment_comparison
    export_preview_png
    export_report_docx
    export_report_pdf
    export_results_workbook
    export_run_evidence
    export_to_csv
    export_to_excel
    force_reset_simulation
    generate_exemplary_timeseries
    generate_report
    grid_compliance_answer_comment
    grid_compliance_build_pack
    grid_compliance_freeze
    grid_compliance_log_comment
    grid_compliance_set_data
    grid_compliance_set_status
    import_csv_bundle
    import_edited_report
    import_excel
    import_library_series
    import_matpower
    import_meter_data
    import_network_nc
    import_project_bundle
    import_uploaded_network
    import_urdb_tariff
    live_fetch_tariff
    prepare_experiment
    preview_project_changes
    propose_memory
    propose_report_mapping
    put_library_item
    recalculate_line_lengths
    reconcile_experiment
    reconstruct_network_from_image
    refresh_experiment
    regenerate_report_section
    rescale_line_impedances
    reset_network
    reset_study_criterion
    resolve_task_step
    resume_task
    run_ac_pf_stage
    run_business_case
    run_coupling_loop
    run_eh_study
    run_fmea_sweep
    run_frontier_study
    run_investment_case
    run_investment_sensitivity_step
    run_margin_loop
    run_mc_study
    run_multi_objective_front
    run_simulation
    sample_representative_weeks
    set_active_profile
    set_business_case_lines
    set_finance_inputs
    set_investment_period_weightings
    set_investment_periods
    set_multi_period_snapshots
    set_report_mapping
    set_report_template
    set_requirement
    set_site_connection
    set_snapshot_weightings
    set_snapshots
    set_study_boundary
    set_study_criterion
    set_vintage_bounds
    site_scene_apply
    site_scene_cancel
    solve_queue_clear_finished
    start_campaign
    start_experiment
    undo_last
    update_component
    update_meta
    update_solver_config
    upload_generator_profile
    upload_link_profile
    upload_load_profile
    upload_snapshot_weightings_csv
    upload_timeseries
    """.split()
)

#: It hides a row in the person's own list of jobs, as on the web
#: (`none` in `project_write_gate.RULES`).
NO_PROJECT = {"solve_queue_dismiss"}

#: Arguments that only look like a project.
NOT_A_PROJECT = {
    "apply_library_reference": {"projection_year"},
    "propose_memory": {"project_kind"},
}


def _properties(schema, path=""):
    """Each argument with its description, nested ones by their path."""
    for name, value in schema.get("properties", {}).items():
        yield path + name, str(value.get("description", ""))
        yield from _properties(value, f"{path}{name}.")
    if isinstance(schema.get("items"), dict):
        yield from _properties(schema["items"], path)
    for key in ("anyOf", "oneOf", "allOf"):
        for value in schema.get(key, []):
            yield from _properties(value, path)


def _listed(tool):
    tables = (named_projects.CHANGES, named_projects.READS, named_projects.CREATES)
    return [arg for table in tables for arg in table.get(tool, ())]


def _names_a_project(tool):
    """The arguments that name a project: by name or description, else because
    the tool's route has the project in its path under that name."""
    properties = dict(_properties(TOOLS[tool]["input_schema"]))
    found = {
        path
        for path, text in properties.items()
        if re.search("project", f"{path.rpartition('.')[2]} {text}", re.I)
    }
    for route in () if found else catalogue.TOOL_ROUTES.get(tool, ()):
        rule = project_write_gate.RULES.get(tuple(route[:2]))
        if rule is not None and rule.detail.startswith("path:"):
            found |= {rule.detail.partition(":")[2]} & set(properties)
    return found - NOT_A_PROJECT.get(tool, set())


def test_every_tool_that_changes_something_is_in_one_list():
    tables = [
        set(named_projects.CHANGES),
        set(named_projects.JOBS) | named_projects.ALL_WAITING_JOBS,
        set(OPEN_PROJECT_ONLY),
        NO_PROJECT,
        # Alone in these two: it changes no project that exists.
        (set(named_projects.READS) | set(named_projects.CREATES))
        - set(named_projects.CHANGES),
    ]
    tools = {t for t in TOOLS if catalogue.safety_tier_for(t) != "read"}
    assert {
        t: n for t in tools if (n := sum(t in table for table in tables)) != 1
    } == {}
    assert set().union(*tables) == tools


def test_every_argument_that_names_a_project_is_in_the_table():
    missing = {
        tool: left
        for tool in TOOLS
        if catalogue.safety_tier_for(tool) != "read"
        and (left := _names_a_project(tool) - set(_listed(tool)))
    }
    assert missing == {}
    job = {
        t for t in TOOLS if "job_id" in TOOLS[t]["input_schema"].get("properties", {})
    }
    changing = {t for t in job if catalogue.safety_tier_for(t) != "read"}
    # The others name the project of the job beside it.
    rest = changing - set(named_projects.JOBS) - NO_PROJECT
    assert rest <= set(named_projects.CHANGES)


def test_the_table_has_only_arguments_that_exist():
    for tool in {
        *named_projects.CHANGES,
        *named_projects.READS,
        *named_projects.CREATES,
    }:
        assert (
            set(_listed(tool)) <= dict(_properties(TOOLS[tool]["input_schema"])).keys()
        ), tool
        assert len(_listed(tool)) == len(set(_listed(tool))), tool


def test_what_a_call_reaches():
    changed = named_projects.changed
    assert changed("save_project", {"name": "P"}) == (("project", "P"),)
    assert changed("load_project", {"name": "P"}) == ()
    assert changed("create_scenario", {"base": "P", "new_name": "Q"}) == (
        ("project", "P"),
    )
    assert changed("solve_queue_abort", {"job_id": "7"}) == (("job", "7"),)
    assert changed("solve_queue_cancel_queued", {}) == (("waiting_jobs", ""),)
    assert changed("save_project", None) == changed("save_project", {"name": None})
    assert changed("save_project", None) == changed(None, {"name": "P"}) == ()


# ── The check ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("open_project", ["own", "draft"])
@pytest.mark.parametrize("by", ["id", "name"])
def test_the_table_and_the_role_agree(named, open_project, by):
    target = named["project"] if by == "id" else named["ctx"].loaded_project
    before = gate._state(named)
    kinds = {}
    for tool in CHANGES:
        frames = _dispatch(named[open_project], tool, _args(tool, target))
        event, payload = frames[-1]
        kinds[tool] = (event, payload.get("error_kind"), payload.get("message"))
    # The project and its owner are in no refusal.
    wrong = {t: k for t, k in kinds.items() if k[:2] != ("tool_error", KIND)}
    assert wrong == {}
    assert all(MESSAGE in str(k[2]) for k in kinds.values())
    assert gate._state(named) == before


@pytest.mark.parametrize("open_project", ["own", "draft"])
def test_the_table_and_the_saved_rule_agree(named, open_project):
    gate._set_role(named["session_local"], named["project"], named["viewer"], "editor")
    before = gate._state(named)
    _rule(named, named["project"], "read_only")
    wrong = {}
    for tool in CHANGES:
        frames = _dispatch(named[open_project], tool, _args(tool, named["project"]))
        event, payload = frames[-1]
        if (event, payload.get("error_kind")) != ("tool_error", "user_restriction"):
            wrong[tool] = (event, payload)
    assert wrong == {}
    _rule(named, named["project"], "confirm_changes")
    for tool in CHANGES:
        snapshot = _capture(named[open_project], tool, _args(tool, named["project"]))
        assert snapshot["mode"] == "confirm_changes", tool
    frames = _dispatch(
        named[open_project],
        "create_project_snapshot",
        _args("create_project_snapshot", named["project"]),
    )
    assert frames[-1][0] == "tool_pending_confirmation", frames
    assert gate._state(named) == before


# ── The check of the handler's own route ──────────────────────────────────────


@pytest.mark.parametrize("open_project", ["own", "draft"])
def test_each_tool_checks_its_own_project(named, open_project, monkeypatch):
    # What a call reads before it asks: the file it names and the draft it edits.
    from harness import campus_cards

    upload = SimpleNamespace(file=io.BytesIO(b"{}"), filename="x", mime="text/plain")
    monkeypatch.setattr(chat_tools, "_gridspine_upload", lambda *a: upload)
    monkeypatch.setattr(chat_tools, "_active_upload", lambda *a: upload)
    monkeypatch.setattr(chat_tools, "_map_geometry_upload", lambda *a: ("P", b"{}"))
    monkeypatch.setattr(campus_cards, "require_base", lambda *a: None)
    before = gate._state(named)
    got = {}
    for tool in CHANGES:
        try:
            with _opened(named[open_project]):
                chat_tools.DISPATCHERS[tool](**_args(tool, named["project"]))
                got[tool] = "ran"
        except Exception as exc:  # noqa: BLE001 - the refusal is what is compared
            detail = getattr(exc, "detail", exc)
            got[tool] = detail.get("error_kind") if isinstance(detail, dict) else detail
    assert {t: k for t, k in got.items() if k != KIND} == {}
    assert gate._state(named) == before


def test_a_handler_is_judged_by_the_rule_of_its_own_route(named, monkeypatch):
    import main
    from db.models import User
    from routers import network, projects, solve_queue

    with named["session_local"]() as db:
        viewer = db.get(User, named["viewer"])

        def judge(ctx, handler, **arguments):
            try:
                with _opened(ctx):
                    project_write_gate.require_handler_write(
                        main.app, db, viewer, handler, arguments
                    )
            except HTTPException as exc:
                return exc.detail["error_kind"]
            return None

        viewed, own = named["project"], named["own"].project_uuid
        # The project in the path, whichever is open.
        assert judge(named["own"], projects.put_layout, name=viewed) == KIND
        assert judge(named["ctx"], projects.put_layout, name=own) is None
        # A handler takes it resolved instead.
        resolved = chat_tools._authorized_project(viewed)
        assert judge(named["own"], projects.put_layout, proj=resolved) == KIND
        # The open project, also when a path names none.
        assert judge(named["ctx"], network.reset_network) == KIND
        assert judge(named["own"], network.reset_network) is None
        own_one = chat_tools._authorized_project(own)
        assert judge(named["ctx"], network.reset_network, proj=own_one) == KIND
        assert judge(named["ctx"], projects.put_layout) == KIND
        # One that asks for itself.
        assert judge(named["ctx"], solve_queue.enqueue_solve) is None
        # Opening, reading, and a handler that serves no route.
        assert judge(named["ctx"], projects.activate_project, project_id=viewed) is None
        assert judge(named["ctx"], projects.load_project, name=viewed) is None
        assert judge(named["ctx"], lambda: None) == KIND
        assert judge(named["own"], lambda: None) is None


# ── What the check reads, and when ────────────────────────────────────────────


@pytest.mark.parametrize(
    "named_rule, open_rule, mode",
    [
        ("standard", "standard", "standard"),
        ("confirm_changes", "standard", "confirm_changes"),
        ("standard", "confirm_changes", "confirm_changes"),
        ("read_only", "confirm_changes", "read_only"),
        ("confirm_changes", "read_only", "read_only"),
    ],
)
def test_the_strictest_rule_counts(named, named_rule, open_rule, mode):
    _rule(named, named["project"], named_rule)
    _rule(named, named["own"].project_uuid, open_rule)
    args = {"project_id": named["project"]}
    assert _capture(named["own"], "gridspine_run_pipeline", args)["mode"] == mode
    assert _capture(named["draft"], "update_component", {}) is None
    # The open project alone, for a tool that names none.
    assert _capture(named["own"], "update_component", {})["mode"] == open_rule


def test_a_project_is_opened_by_who_may_view_it(named):
    _rule(named, named["project"], "read_only")
    snapshot = _capture(named["own"], "load_project", {"name": named["project"]})
    restrictions.require_allowed(snapshot, "write")
    assert "named" not in snapshot


def test_a_project_without_access_ends_in_the_tools_own_not_found(
    named, second_identity
):
    """And its rule is not read."""
    chat_tools.set_acting_user(second_identity["user_id"])
    args = {"project_id": named["project"]}
    for ref in (named["project"], str(uuid.uuid4()), "no such project"):
        snapshot = _capture(
            named["draft"], "gridspine_run_pipeline", {**args, "project_id": ref}
        )
        restrictions.require_allowed(snapshot, "write")
        with _opened(named["draft"]):
            with pytest.raises(HTTPException) as caught:
                chat_tools.gridspine_run_pipeline(ref)
        assert caught.value.status_code == 404


def test_no_access_reads_like_a_name_that_does_not_exist(named):
    """Every tool of the table, for someone outside the project: the same
    frames, card included, whether the name exists or not."""
    stranger = gate._member(named["session_local"], gate._org_of(named))
    _rule({**named, "stranger": stranger}, named["project"], "read_only", "stranger")
    chat_tools.set_acting_user(stranger)
    before = gate._state(named)
    different = {}
    for tool in CHANGES:
        seen = []
        for ref in (named["project"], str(uuid.uuid4())):
            args = _args(tool, ref)
            snapshot = _capture(named["draft"], tool, args)
            assert [found for _, found in snapshot["named"]] == [[]], tool
            frames = _dispatch(named["draft"], tool, args)
            text = re.sub(r"[0-9a-f]{32}|[0-9a-f-]{36}|[0-9a-f]{64}", "#", repr(frames))
            seen.append(re.sub(r"\d+\.\d+|\d{4}-\d\d-\d\d[T ][\d:]+", "#", text))
        if seen[0] != seen[1]:
            different[tool] = seen
        assert named["ctx"].loaded_project not in seen[0], tool
    assert different == {}
    assert gate._state(named) == before


def test_the_name_of_a_viewed_project_is_not_free(named):
    """A tool that makes a project under a name leaves the one that has it alone."""
    before = gate._state(named)
    for tool in sorted(set(named_projects.CREATES) - {"start_task"}):
        [key] = named_projects.CREATES[tool]
        args = {
            **_value(TOOLS[tool]["input_schema"]),
            **{
                arg: str(named["own"].project_uuid)
                for arg in named_projects.CHANGES.get(tool, ())
            },
            key: named["ctx"].loaded_project,
        }
        with _opened(named["own"]), contextlib.suppress(Exception):
            chat_tools.DISPATCHERS[tool](**args)
        assert gate._state(named) == before, tool


# ── A job's project ───────────────────────────────────────────────────────────


@pytest.fixture
def job(named, monkeypatch):
    """A waiting job of the named project, and what was done to it."""
    from services import solve_queue

    row = gate._job(named, named["viewer"])
    public = {
        "id": str(row.id),
        "status": "queued",
        "project_key": row.project_key,
        "project_id": row.project_id,
        "kind": "solve",
        "storage_dir": row.storage_dir,
        "solver_config": None,
    }
    done = []
    queue = solve_queue.solve_queue
    monkeypatch.setattr(
        queue, "get_job", lambda jid: public if str(jid) == public["id"] else None
    )
    monkeypatch.setattr(queue, "list_jobs", lambda: [public])
    for name in ("abort", "cancel_if_queued", "dismiss", "enqueue_unique"):
        monkeypatch.setattr(
            queue, name, lambda *a, _n=name, **k: done.append(_n) or True
        )
    return SimpleNamespace(id=public["id"], done=done, public=public)


JOB_TOOLS = sorted(named_projects.JOBS)


@pytest.mark.parametrize("open_project", ["own", "draft"])
@pytest.mark.parametrize("tool", JOB_TOOLS)
def test_a_jobs_project_counts_like_a_named_one(
    named, job, open_project, tool, monkeypatch
):
    ctx, args = named[open_project], {"job_id": job.id}
    assert _dispatch(ctx, tool, args)[-1][1].get("error_kind") == KIND
    gate._set_role(named["session_local"], named["project"], named["viewer"], "editor")
    _rule(named, named["project"], "read_only")
    assert _dispatch(ctx, tool, args)[-1][1].get("error_kind") == "user_restriction"
    _rule(named, named["project"], "confirm_changes")
    assert _capture(ctx, tool, args)["mode"] == "confirm_changes"
    assert job.done == []
    # A job that is only in the store.
    from services import solve_job_store, solve_queue

    with monkeypatch.context() as stored:
        stored.setattr(solve_queue.solve_queue, "get_job", lambda jid: None)
        row = {
            "id": job.id,
            "status": "failed",
            "project_id": job.public["project_id"],
            "project_key": job.public["project_key"],
        }
        stored.setattr(solve_job_store, "load_job", lambda jid: row)
        assert _capture(ctx, tool, args)["mode"] == "confirm_changes"
    # An id without a job is the tool's own not-found.
    for unknown in (str(uuid.uuid4()), "x"):
        snapshot = _capture(ctx, tool, {"job_id": unknown})
        assert snapshot["named"] == [(("job", unknown), [])]


def test_a_job_is_hidden_from_the_persons_own_list(named, job):
    tool, args = "solve_queue_dismiss", {"job_id": job.id}
    assert "named" not in _capture(named["own"], tool, args)
    # The open project's rule applies.
    _rule(named, named["own"].project_uuid, "read_only")
    frames = _dispatch(named["own"], tool, args)
    assert frames[-1][1].get("error_kind") == "user_restriction"


def test_waiting_jobs_follow_their_projects(named, job):
    tool = "solve_queue_cancel_queued"
    # Another project's job the caller only views is left alone, by the route.
    assert _capture(named["own"], tool, {})["named"] == [(("waiting_jobs", ""), [])]
    gate._set_role(named["session_local"], named["project"], named["viewer"], "editor")
    _rule(named, named["project"], "read_only")
    frames = _dispatch(named["own"], tool, {})
    assert frames[-1][1].get("error_kind") == "user_restriction"
    assert job.done == []
    # A job that runs is no longer one of them.
    job.public["status"] = "running"
    assert _capture(named["own"], tool, {})["mode"] == "standard"


def test_an_id_and_a_name_that_differ_must_both_pass(named, monkeypatch):
    """A project named like another one's id."""
    with named["session_local"]() as db:
        row = db.get(Project, uuid.UUID(str(named["own"].project_uuid)))
        row.name = named["project"]
        db.commit()
    snapshot = _capture(named["draft"], "delete_project", {"name": named["project"]})
    [(_, found)] = snapshot["named"]
    assert {p["project_role"] for p in found} == {"edit", "view"}
    assert restrictions.view_only(snapshot)


@pytest.mark.parametrize(
    "change", ["role", "rule", "rule and back", "gone", "new", "another", "access"]
)
def test_a_change_before_the_tool_runs_ends_the_call(named, change):
    gate._set_role(named["session_local"], named["project"], named["viewer"], "editor")
    _rule(named, named["project"], "standard")
    name = "Later" if change == "new" else named["ctx"].loaded_project
    session = ChatSession(model="m")
    with _opened(named["own"]):
        snapshot = restrictions.capture(session, "save_project", {"name": name})
        restrictions.require_current(snapshot, session)
        if change == "role":
            gate._set_role(
                named["session_local"], named["project"], named["viewer"], "viewer"
            )
        elif change == "access":
            with named["session_local"]() as db:
                db.query(ProjectMembership).filter_by(user_id=named["viewer"]).delete()
                db.commit()
        elif change == "another":
            # The name now belongs to another project.
            with named["session_local"]() as db:
                row = db.get(Project, uuid.UUID(named["project"]))
                row.name = "Later"
                db.flush()
                own = db.get(Project, uuid.UUID(str(named["own"].project_uuid)))
                own.name = name
                db.commit()
        elif change in ("gone", "new"):
            with named["session_local"]() as db:
                row = db.get(Project, uuid.UUID(named["project"]))
                row.name = "Later"
                db.commit()
        else:
            _rule(named, named["project"], "read_only")
            if change == "rule and back":
                _rule(named, named["project"], "standard")
        with pytest.raises(HTTPException) as caught:
            restrictions.require_current(snapshot, session)
    expected = KIND if change == "role" else "confirmation_revoked"
    assert caught.value.detail["error_kind"] == expected


def test_a_store_that_cannot_be_read_admits_nothing(named, monkeypatch):
    def unreadable(*args, **kwargs):
        raise OperationalError("select", {}, Exception("down"))

    monkeypatch.setattr(project_write_gate, "_path_projects", unreadable)
    with pytest.raises(HTTPException) as caught:
        _capture(named["own"], "save_project", {"name": "P"})
    assert caught.value.status_code == 503


def test_a_change_set_and_a_run_ask_for_the_named_project_too(named, job):
    from harness import change_set
    from harness.runner import Runner

    calls = [(tool, _args(tool, named["project"])) for tool in CHANGES]
    calls += [(tool, {"job_id": job.id}) for tool in JOB_TOOLS]
    session = ChatSession(model="m")

    def answers():
        with _opened(named["own"]):
            rows = {
                tool: change_set._admitted(
                    session, tool, args, catalogue.safety_tier_for(tool)
                )
                for tool, args in calls
            }
            steps = {
                tool: Runner._policy(None, session, tool, args) for tool, args in calls
            }
        return rows, steps

    rows, _ = answers()  # a viewer: no row of a change set
    assert set(rows.values()) == {"restricted"}
    gate._set_role(named["session_local"], named["project"], named["viewer"], "editor")
    rows, _ = answers()
    assert "restricted" not in rows.values()
    _rule(named, named["project"], "confirm_changes")
    rows, steps = answers()
    assert "restricted" not in rows.values()
    assert {tool: s for tool, s in steps.items() if s in ("none", "blocked")} == {}
    _rule(named, named["project"], "read_only")
    rows, steps = answers()
    assert set(rows.values()) == {"restricted"}
    assert set(steps.values()) == {"blocked"}


def test_a_call_from_outside_the_app_is_checked_the_same(named, job):
    from harness import mcp_server

    offered = {t["name"] for t in mcp_server.exposed_tools()}
    calls = [(tool, _args(tool, named["project"])) for tool in CHANGES]
    calls += [(tool, {"job_id": job.id}) for tool in JOB_TOOLS]
    before = gate._state(named)

    def answers():
        with _opened(named["own"]):
            return {
                tool: str(
                    mcp_server.call_tool(
                        ChatSession(model="m"),
                        1,
                        {"name": tool, "arguments": args},
                        toolset=None,
                    )
                )
                for tool, args in calls
                if tool in offered
            }

    assert {t: out for t, out in answers().items() if KIND not in out} == {}
    gate._set_role(named["session_local"], named["project"], named["viewer"], "editor")
    _rule(named, named["project"], "read_only")
    assert {t: o for t, o in answers().items() if "user_restriction" not in o} == {}
    assert job.done == [] and gate._state(named) == before


@pytest.mark.parametrize("change", ["role", "rule"])
@pytest.mark.parametrize("change_at", ["tool_pending_confirmation", "tool_running"])
def test_a_change_while_the_card_waits_ends_the_call(named, change, change_at):
    from harness.loop import dispatch_tool_call

    gate._set_role(named["session_local"], named["project"], named["viewer"], "editor")
    _rule(named, named["project"], "confirm_changes")
    before = gate._state(named)
    session, frames, collector = ChatSession(model="m"), [], []
    call = {
        "id": "t1",
        "name": "create_project_snapshot",
        "input": _args("create_project_snapshot", named["project"]),
    }
    with _opened(named["own"]):
        for event, payload in dispatch_tool_call(session, call, collector):
            frames.append((event, payload))
            if event == change_at and change == "role":
                gate._set_role(
                    named["session_local"], named["project"], named["viewer"], "viewer"
                )
            elif event == change_at:
                _rule(named, named["project"], "read_only")
            if event == "tool_pending_confirmation":
                session.record_decision(payload["confirmation_token"], "approve")
    assert change_at in [event for event, _ in frames]
    [kind] = [p["error_kind"] for e, p in frames if e == "tool_error"]
    assert kind in {KIND, "confirmation_revoked"}
    assert len(collector) == 1 and collector[0]["is_error"]
    assert gate._state(named) == before


@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_a_grid_study_that_is_not_open(named, seeded_identity, role):
    from db.models import User
    from services import gridspine_service, project_registry

    config = {"hours": 24, "k": 1, "window": 24, "overlap": 0, "screen": False}
    with named["session_local"]() as db:
        owner = db.get(User, uuid.UUID(str(seeded_identity["user_id"])))
        study = gridspine_service.create_study(db, owner, "Study", config=config)["id"]
        root = project_registry.project_dir(db.get(Project, uuid.UUID(study)))
    gate._grant(
        named["session_local"],
        study,
        named["viewer"],
        role,
        by=seeded_identity["user_id"],
    )
    before = gate._disk(root)
    args = {"project_id": study, "k": 2}
    frames = _dispatch(named["own"], "gridspine_update_config", args)
    if role == "editor":
        assert frames[-1][0] == "tool_pending_confirmation", frames
        with _opened(named["own"]):
            chat_tools.gridspine_update_config(**args)
        assert gate._disk(root) != before
        return
    assert frames[-1][1]["error_kind"] == KIND
    with _opened(named["own"]), pytest.raises(HTTPException) as caught:
        chat_tools.gridspine_update_config(**args)
    assert caught.value.detail["error_kind"] == KIND
    assert gate._disk(root) == before
