import asyncio
import json
import logging
import math
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

# Populate `os.environ` before ANY module reads it — `settings.get_settings()`
# caches on first call, so a load that happens later has already missed.
#
# Two files feed it, in this order of authority: the launching shell, then
# `<app-data>/user.env` (written from Settings — this is how the PACKAGED app
# receives an `ANTHROPIC_API_KEY`, since the bundle deliberately ships no
# `.env`), then the gitignored `pypsa-gui/backend/.env` a developer checkout
# has. `services/app_secrets` owns the precedence and the reasoning behind it;
# it is imported here, above the third-party imports, so nothing can read
# configuration ahead of it.
from services import app_secrets

app_secrets.bootstrap_environment(backend_env=Path(__file__).parent / ".env")

# Carry a key out of the older `local-settings.json` store into `user.env`.
# One-time and idempotent; a no-op for everyone who never used that store.
#
# Two stores existed because `master` and `feature/local-app-impl` each solved
# "the packaged app has no way to receive an ANTHROPIC_API_KEY" without knowing
# about the other, and the merge stacked both — the second publisher was dead
# on arrival behind the first's `if os.environ.get(...)` guard. See
# docs/superpowers/findings/2026-08-05-api-key-store-collision.md.
#
# AFTER the load above, and that order is load-bearing in the one direction it
# is easy to get wrong. `set_secret` refuses to overwrite a shell-supplied
# variable, but it recognises one only through `_SHELL_NAMES`, which
# `bootstrap_environment` is what populates. Migrating first therefore runs the
# guard against an empty set and clobbers a key the operator exported on the
# command line. Nothing is lost by going second: `set_secret` applies the value
# to `os.environ` itself, so a migrated key still reaches this startup rather
# than the next one.
#
# Module level, not a startup event, so both land before ANY module reads the
# variable. There is no launcher-ordering hazard: unlike `DATABASE_URL` and the
# other variables `desktop/launcher.py:build_environment` pins before `import
# main`, storage locations — including `PYPSAGUI_APP_DATA_DIR` — are
# deliberately NOT among them (`desktop/launcher.py:113-118`).
# `app_paths.app_data_dir()` resolves the per-user default on its own (platform
# check + `Path.home()`), so there is nothing for the launcher to apply first.
import local_settings as local_settings_store  # noqa: E402

local_settings_store.migrate_api_key_to_app_secrets()

import pypsa
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope
import local_bootstrap
import local_mode
import security
import static_gate
from db import session as db_session_module
from deps import (
    ProjectLookupUnavailable,
    bind_active_project,
    is_logout,
    project_lookup_refusal,
    resolve_request_session,
    resolve_request_user,
)
from services import app_workers
from services import project_write_gate
from services import request_text
from services import active_project
from services.app_version import APP_VERSION
from services import fs_permission
from services import shutdown as shutdown_service
from routers import (
    admin,
    live_fetch_admin,
    asset_results,
    results_displayed,
    assistant_activity,
    auth,
    catalogue,
    changelog,
    chat,
    dictation,
    mcp,
    durable_conversation,
    clustering,
    adequacy_worksheet,
    shapes,
    eh_front,
    firm_power,
    contingency_dispatch,
    product_cost,
    party_scenarios,
    flow,
    integrated_design,
    study_chain,
    time_base_fidelity,
    site_scene,
    compare,
    gridspine,
    campus_electrical,
    grid_compliance,
    geocode,
    guides,
    io,
    library,
    library_references,
    library_regions,
    library_shelves,
    local_settings,
    market_prices,
    memory,
    memory_dream,
    model_import,
    network,
    operational_gap,
    profiles,
    project_network,
    projects,
    report_charts,
    report_jobs,
    reports,
    reserves,
    results,
    scuc,
    simulation,
    snapshots,
    spectrum,
    solve_queue,
    grid_extension,
    studies,
    uploads,
    vintage,
    workbook,
)
from services.commercial import stamp_currency
from services.pypsa_service import PyPSAService
from services.site_scene.contract import SceneError
from services.study.body_limit import StudyBodyLimitMiddleware
from services.results_source_middleware import ResultsSourceMiddleware
from services.study_solve import SOURCE_HEADER as RESULTS_SOURCE_HEADER
from settings import get_settings

logger = logging.getLogger(__name__)

# Prefixes whose non-GET mutations should be captured in the undo stack.
_UNDO_PREFIXES = ("/api/network/", "/api/io/")
# Exact paths that must never trigger a snapshot (the undo endpoint itself,
# and the info probe which is a GET anyway but listed for safety). Taking an
# integrated design over makes its own step, which it cannot do without.
_UNDO_EXCLUDE = {"/api/network/undo", "/api/network/undo/info", "/api/network/integrated-design/take",
                 "/api/network/integrated-design/undo"}


def _authentication_required() -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": "Authentication required"},
        # Nudge stale Cursor preview sessions to drop cached SPA modules
        # so the next real navigation picks up the login gate.
        headers={"Clear-Site-Data": '"cache"'},
    )


def _bump_request_inputs() -> None:
    """Move only the provenance fingerprint's inputs stamp of the context the
    request ended on (PG-04a F1): for a write under the undo prefixes that
    failed (4xx/5xx) or raised, so a fingerprint cached before it is never
    served for what the network holds now. Never masks the route's own error."""
    try:
        from services import dirty_state
        from services.pypsa_service import PyPSAService

        box = PyPSAService._request_ctx_box.get()
        dirty_state.bump_inputs(box[0] if box else None)
    except Exception:  # noqa: BLE001
        logger.exception("could not bump the inputs stamp")

# Prefixes gated by the foreign-lock check (project-write-safety Task 6),
# below. These are exactly the routes that mutate the resident PyPSA network
# directly without ever resolving a `project` row, so `_enforce_project_lock`
# (which runs inside `routers/projects.py` / `routers/snapshots.py` handler
# bodies) never sees them. `_SOLVER_BLOCKING_PREFIXES` below is NOT the right
# surface to reuse here: it also includes `/api/projects/`, whose write edges
# already get an endpoint-level lock CHECK-AND-ACQUIRE via
# `_enforce_project_lock` — gating them again here would just be a second,
# less contextual 409.
#
# `/api/simulation/` joined the two undo prefixes (F2): solver-config edits,
# run, abort and force_reset all land in the SAME shared `(org, project)`
# resident context, and the holder's next autosave persists them. It was left
# out originally only because the undo stack does not capture it — a different
# question from who is allowed to write.
#
# ADDING A PROJECT WRITE EDGE? Ask which guards apply, not which guard you had
# in mind. This module runs several with DIFFERENT coverage sets, and three
# separate bugs in one review came from reasoning per-guard instead of
# per-route: sibling routes inheriting an exemption; a read-only POST caught by
# an `is_write` test keyed on the verb; and `/api/projects/` sitting in
# `_SOLVER_BLOCKING_PREFIXES` (below) while absent here, so the uploads
# endpoints are guarded against a solve-in-flight but not against another
# user's edit lock. Reading any one guard makes coverage look complete.
# `tests/test_write_surface_lock_policy.py` now asks that question per route
# and per chat tool, and FAILS on a write path nobody made a decision for, so
# this comment is no longer the only thing holding the line (OPEN-ITEMS 6).
# `/api/results/` carries exactly ten write routes: the five adequacy-study
# STARTS (frontier, mc, fmea_sweep, margin_loop, coupling_loop) and their five
# aborts, which are exempted above. The starts belong here because each takes
# `PyPSAService.get_network()` — the SHARED resident network — and re-solves it
# in a worker thread, and `routers/results.py` carries no holder check of its
# own. `_refuse_if_mesh_busy` / `_publish_study` are NOT this control: they
# serialise studies against each other under the PyPSA mutation lock, which is
# thread safety, not authorization. Without this a non-holder who activated the
# same project re-solved the holder's plan and the holder's next autosave
# persisted it — the same class of defect as the requeue cross-user overwrite
# (`docs/superpowers/findings/2026-08-27-requeue-is-a-cross-user-overwrite.md`),
# and found by the per-route authorization audit
# (`docs/superpowers/assessments/2026-09-12-per-route-authorization-audit.md`,
# finding 1). Gated here rather than in the route bodies so there is one
# emitter of the `project_locked` shape for this surface rather than a third.
_FOREIGN_LOCK_GATE_PREFIXES = _UNDO_PREFIXES + ("/api/simulation/", "/api/results/")

# Paths exempt from the gate above. The rule is NOT "everything under
# `/api/simulation/queue/`" — it is an explicit allowlist: a queue route is
# exempt only when it acts on a JOB or names its project in the BODY, never
# because it merely shares the `/api/simulation/queue` prefix. A route that
# acts on the session's ACTIVE project (a hypothetical future
# `/queue/purge_all` or similar) must stay gated by default — a prefix match
# would silently exempt it the day it's added, and a destructive route
# inheriting an exemption is worse than the 409 this list exists to avoid.
# Add new siblings here only after confirming they don't resolve the active
# project.
#
#   * `POST /api/simulation/queue`                       — enqueue; names its
#     project in the BODY and runs its own holder check against THAT project
#     (`routers/solve_queue.py`), so the middleware — which can only test the
#     session's ACTIVE project — would be refusing on the wrong project's lock.
#   * `POST /api/simulation/queue/clear_finished`         — drops every org's
#     terminal jobs; cross-org by construction and super-admin-gated. Never
#     resolves the active project at all.
#   * `POST /api/simulation/queue/{job_id}/abort`         — job-scoped; carries
#     its own authorization (`_may_abort`) keyed on the job, not on the
#     caller's active project.
#
# A third, separately-worded category: a route that is a POST by HTTP
# convention but MUTATES NOTHING — a read-only diagnostic. It exists because
# the gate's `is_write` test (below, keyed on `request.method`) tests the
# VERB, not behaviour: verb != mutation. It satisfies neither "acts on a job"
# nor "names its project in the body" above, so it earns its own category
# rather than being smuggled into either existing one.
#
#   * `POST /api/simulation/preflight`                    — calls
#     `validate_for_run(n, config)` and returns the issue list. Takes no
#     PyPSA lock, calls no `n.add`/`n.remove`.
#
#     Refusing it 409 is worse than it first looks, because the endpoint is
#     not just the Validate button: `layout/Sidebar.tsx` POLLS it to drive
#     the sidebar's error/warning BADGE, and `pages/IssuesPanel.tsx` renders
#     the same response. For a non-holder the badge therefore reads ZERO and
#     the Issues panel empties — a workbench affirmatively reporting NO
#     problems, which is worse than one reporting nothing.
#
#     It presents silently because two suppressions stack: `api/client.ts`
#     lists preflight in `QUIET_MUTATION_URLS` (its 2xx traffic is noise) and
#     `project_locked` in `QUIET_TOAST_CODES` (a standing condition, not an
#     incident). BOTH ARE CORRECT AND NEITHER IS THE BUG — do not "fix" a
#     recurrence by un-suppressing either one, which keeps the wrong answer
#     and merely adds noise to it. The bug is refusing the read at all.
#
# Adding to THIS category requires confirming the handler takes no PyPSA lock
# and performs no mutation — read the handler body, don't infer it from the
# route name. `/api/simulation/run` and `/api/simulation/run_ac_pf` are
# POSTs under the same prefix that do NOT belong here: both acquire the lock
# and drive the network through `n.add`/`n.remove` via the LP/PF build.
#   * `POST /api/simulation/queue/pause`
#   * `POST /api/simulation/queue/resume`                 — these two act on
#     the ONE process-global dispatcher and resolve no project whatsoever, so
#     the active project's lock is not merely the wrong lock to test — there
#     is nothing for it to be right about. Cross-org by construction and
#     super-admin-gated (`_require_instance_scope`), exactly like
#     clear_finished. Gated, a super-admin could not pause the instance
#     because a colleague was editing an unrelated project they had open.
#   * `POST /api/simulation/queue/cancel_queued`          — sweeps the
#     caller's own QUEUED jobs, each authorized by `_may_abort` against the
#     JOB. Like abort it only ever STOPS work, so it writes nothing to any
#     project and needs no holder check of its own.
_FOREIGN_LOCK_GATE_EXEMPT_EXACT = frozenset({
    "/api/simulation/queue",
    "/api/simulation/queue/clear_finished",
    "/api/simulation/queue/pause",
    "/api/simulation/queue/resume",
    "/api/simulation/queue/cancel_queued",
    "/api/simulation/preflight",
    # The six adequacy-study ABORTS. Gated prefix `/api/results/` below covers
    # the study STARTS, which re-solve the shared network; an abort only ever
    # STOPS a running study, so it writes nothing and needs no holder check —
    # the same reason `queue/{id}/abort` and `dismiss` are exempt. Gating an
    # abort would be actively harmful: a foreign lock acquired while a study
    # runs would trap it with no way to stop it.
    "/api/results/frontier/abort",
    "/api/results/mc/abort",
    "/api/results/fmea_sweep/abort",
    "/api/results/margin_loop/abort",
    "/api/results/coupling_loop/abort",
    # Added later than the five above, and missed by this list: this comment
    # said "the five" when the Energy Hub study shipped. Its abort calls the
    # SAME `_abort_study` helper and its docstring says "Same contract as the
    # other study abort POSTs" — it only sets a stop event — so every word of
    # the reasoning above applies, and an EH study could be trapped by a
    # foreign lock exactly as described. The chat gate mirrors this set and
    # `tests/test_chat_tools_lock_gate_parity.py` now holds the two together.
    "/api/results/eh_study/abort",
    "/api/results/investment_case/abort",  # same `_abort_study` stop event (LV08 B2a)
    "/api/results/business_case/abort",  # same `_abort_study` stop event (BC 08b)
    "/api/results/front/abort",  # same `_abort_study` stop event (DC 01)
    # Stops the chained sensitivity steps (business-case 20): a foreign lock
    # must not trap a run of queued re-solves either.
    "/api/results/investment_case/sensitivities/abort",
})
#
# The job-scoped patterns are anchored to the canonical dashed-UUID shape, not
# "any non-slash segment": `_parse_job_id` (`routers/solve_queue.py`) only ever
# resolves a real job from `uuid.UUID(job_id)`, so anything else can't
# address a job regardless. Failing OUT of the exemption on a non-canonical
# id is the safe direction — the frontend only ever sends the canonical form
# it got back from the API, so a stray/odd-form segment just gets gated (a
# 409 at worst), never an accidental bypass. Anchored at BOTH ends (`$`) so a
# suffix past the verb cannot ride the exemption either.
#
# `dismiss` joins `abort` on the same terms: per-user and job-scoped
# (authorized on the job's `enqueued_by_user_id`), it hides a row from ONE
# caller's listing and touches no project.
#
# `requeue` is the one that could not simply be added. Exemption and holder
# check are a PAIR — bare `POST /api/simulation/queue` is exempt BECAUSE it
# runs its own `project_locks.get_lock` against the project named in its body,
# since the middleware can only ever test the session's ACTIVE project.
# `abort`/`dismiss` need no such check because stopping or hiding work writes
# nothing. Requeue creates a job that SOLVES AND SAVES a project, so exempting
# it without a check would start a write against a project another user holds
# with nothing testing that lock at any layer — the "destructive route
# inheriting an exemption" this whole list exists to prevent, and strictly
# worse than the wrong-project 409. `requeue_job` now carries the check
# against the project it actually resolves from the JOB; that is the
# precondition for the entry below, not an incidental extra.
_JOB_ID_RE = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_FOREIGN_LOCK_GATE_EXEMPT_PATTERNS = tuple(
    re.compile(rf"^/api/simulation/queue/{_JOB_ID_RE}/{verb}$")
    for verb in ("abort", "dismiss", "requeue")
)


def _foreign_lock_gate_exempt(path: str) -> bool:
    """True iff `path` is on the explicit queue-route allowlist above."""
    if path in _FOREIGN_LOCK_GATE_EXEMPT_EXACT:
        return True
    return any(p.match(path) for p in _FOREIGN_LOCK_GATE_EXEMPT_PATTERNS)

# Path prefixes whose write methods (POST/PUT/PATCH/DELETE) are refused with
# 409 while the LP worker is alive. These touch the in-memory network
# directly — letting them through during a solve races with PyPSA's n.add()
# and n.remove() calls inside the worker (vintage expansion, slack injection,
# load scaling, dispatch fix) and can produce HDF5 errors, dim_0 crashes, or
# silently corrupt the LP solution.
#
# Why `/api/projects/` is included even though save (POST /api/projects/{name})
# already has an endpoint-level gate:
#   * /api/projects/import_bundle (projects.py)        replaces the network wholesale
#   * /api/projects/{base}/scenarios (POST)            forks the network mid-LP
#   * /api/projects/{name}/snapshots/{id}/restore POST resets + reloads the network
#
# Each of the above mutates the live in-memory network and was unguarded
# before this middleware. The /save endpoint's own gate now double-fires
# (middleware first, endpoint second) — harmless: the middleware's 409
# returns immediately and the endpoint's gate is unreachable. We lose the
# save endpoint's more contextual error message but keep correctness.
#
# GETs are NOT gated — reads never acquire the PyPSA lock by project policy
# and the transient-row filter in _get_component already hides solver-only
# rows. So the method check below restricts the gate to mutating verbs.
_SOLVER_BLOCKING_PREFIXES = ("/api/network/", "/api/io/", "/api/projects/")
# Exempt EXACT paths to allow during a solve. Empty today — every route
# under the blocking prefixes is either a network mutation (unsafe) or
# rare enough that a 409 isn't a real UX hit (rename, delete on a
# non-active project). The set is kept as the extension point if a
# future high-frequency safe-during-solve route appears (e.g. a static
# /api/projects/{name}/layout flush — but that has dynamic path
# segments that don't fit a flat-set match, so it'd need a regex
# variant if we ever add it).
_SOLVER_BLOCKING_EXEMPT: set[str] = set()
# Suffix-exempt routes (dynamic `{id}` path segment, so they can't be listed as
# exact paths). `POST /api/projects/{id}/activate` is the B8 instant switch — a
# pure active-pointer swap that does NOT mutate the in-memory network, so it is
# SAFE during a solve. It carries its OWN, smarter guard (allow switching away
# from a queue-dispatcher solve, which keeps solving its captured ctx in the
# background; refuse only a legacy /run). Without this exemption the blanket
# middleware 409 fires first and the user can't leave a solving project — the
# whole point of the resident multi-project work.
_SOLVER_BLOCKING_EXEMPT_SUFFIXES = ("/activate",)
# Pattern-exempt routes: the regex variant the comment on
# `_SOLVER_BLOCKING_EXEMPT` anticipates, built the way
# `_FOREIGN_LOCK_GATE_EXEMPT_PATTERNS` is (compiled, anchored, `.match`).
#
#   * `/api/projects/{name}/studies[/...]` — the decision-study routes
#     (`routers/studies.py`, guided investment study S1; review v2 BC-3). They
#     read and write one JSON sidecar under the PATH project's `studies/` dir
#     and never touch the resident network, so there is nothing for the LP
#     worker to race. Without this, every study write 409s while the ACTIVE
#     project solves — which need not even be the project the study belongs
#     to. The routes carry their own authorisation (`ProjectAccessDep`) and
#     their own foreign-lock check against the PATH project; neither prefix
#     list names them, because both match with `startswith` and a templated
#     segment cannot be expressed there.
#
# Anchored at the start and closed by `(/|$)`, so `/studiesX` or a `studies`
# segment deeper in some other route does not ride the exemption. A route that
# is added under `studies/` and DOES mutate the network (S4's run) must take
# its own `_solver_in_flight_ctx` check against the context it solves.
#
#   * `/api/projects/{name}/integrated-design/goal/check` — changes nothing (a
#     POST for its body), and refuses during a solve of the PATH project itself,
#     in words for the user (`routers/integrated_design.py::_no_solve`).
_SOLVER_BLOCKING_EXEMPT_PATTERNS = (
    re.compile(r"^/api/projects/[^/]+/studies(/|$)"),
    # The start and the stop of an integrated design, which works on a private copy (DESIGN-QUEUE-1). The start says
    # itself when the open project is being changed.
    re.compile(r"^/api/projects/[^/]+/integrated-design/run(/abort)?$"),
    re.compile(r"^/api/projects/[^/]+/integrated-design/goal/check$"),
)


def _solver_blocking_exempt(path: str) -> bool:
    """True iff `path` is exempt from the solver-in-flight gate below."""
    if path in _SOLVER_BLOCKING_EXEMPT:
        return True
    if any(path.endswith(s) for s in _SOLVER_BLOCKING_EXEMPT_SUFFIXES):
        return True
    return any(p.match(path) for p in _SOLVER_BLOCKING_EXEMPT_PATTERNS)

# P27a (A1): the prefixes whose writes a LIVE-NETWORK study refuses (the
# component, profile, time-axis, cluster, vintage and import routes). A
# separate tuple, and deliberately NOT `/api/projects/`: the project routes
# keep their own endpoint-level guards, so a save still says "Cannot save the
# project …" (`_refuse_save_during_study`) and a rename / delete / layout /
# snapshot of ANOTHER project is not refused with a sentence about editing
# this network. Pinned by
# `test_live_network_untouched.py::test_save_during_a_sweep_still_gets_the_save_sentence`.
_STUDY_EDIT_PREFIXES = ("/api/network/", "/api/io/")

# Exempt from the SHUTTING-DOWN gate. `/api/simulation/abort` is step 4's own
# mechanism, and step 1 closes the gate before step 4 runs — so without this
# the sequence refuses its own abort, the flush then 409s, and the user is told
# the quit was clean. The solver gate three blocks below has had an exemption
# list from the start; this one shipped without one.
_SHUTDOWN_GATE_EXEMPT: set[str] = {"/api/simulation/abort"}

# Prefixes whose mutations should auto-invalidate solver dispatch. Narrower
# than _UNDO_PREFIXES: importing a bundle (/api/io/*) replaces the network
# wholesale with a state that may already include a solved dispatch — we
# don't want to clear that. Restoring a project snapshot is handled by the
# /api/projects/* router which also brings its own dispatch.
_DISPATCH_INVALIDATE_PREFIXES = ("/api/network/",)
# A value edit of one of these through `PUT /api/network/<route>/<name>` keeps the last run's dispatch when its
# shape still matches the network: the run reads stale by its input fingerprint instead of vanishing (pg 13).
_VALUE_EDIT_ROUTES = frozenset({"generators", "loads", "lines", "links", "storage_units", "stores"})
from services.dispatch_status import VALUE_EDIT_CLASSES as _VALUE_EDIT_CLASSES  # noqa: E402 — the Expert table's `PATCH /_bulk`; the chat seam reads it too (pg15)
_DISPATCH_INVALIDATE_EXCLUDE = {"/api/network/undo", "/api/network/undo/info"}
_AUTH_PUBLIC_PATHS = {
    "/api/auth/forgot-password",
    "/api/auth/login",
    "/api/auth/reset-password",
    "/api/auth/set-password",
    "/api/health",
}

# Undo-snapshot push coalescing now lives in services.undo_service
# (claim_push_slot) so the timer travels with the undo subsystem — the
# rationale (drag-burst collapse, granularity trade-off) is documented there.
# The middleware calls it below, before the expensive netcdf export.


# ── First-run legacy import (spec F1) ────────────────────────────────────────

_IMPORT_LOCK_NAME = "import.lock"

# A lock left behind by a KILLED process must not wedge every future launch.
# A fresh lock is trusted — that is a real second instance mid-copy — and an
# old one is reclaimed. The window is generous because the thing it guards is
# copying 100+ MB.
_LOCK_STALE_SECONDS = 3600


def _import_lock_path() -> Path:
    import app_paths

    return app_paths.app_data_dir() / _IMPORT_LOCK_NAME


def _persist_import_report(report, source) -> None:
    """
    Write the last import's outcome where a human can find it.

    Logging alone is not a channel: a project skipped as a collision is
    indistinguishable from one that was never there, and on a packaged
    windowless build nobody reads the log at all. This does not deliver a UI —
    that belongs to workstream H — but it makes "why is my project missing"
    answerable with a file path rather than a rebuild.
    """
    import app_paths

    try:
        payload = {
            "source": str(source),
            "at": datetime.now(tz=timezone.utc).isoformat(),
            "imported": report.imported,
            "already_imported": report.already_imported,
            "skipped": report.skipped,
            "collisions": report.collisions,
            "failed": report.failed,
            "warnings": report.warnings,
        }
        (app_paths.app_data_dir() / "last-import-report.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )
    except OSError:
        logger.exception("could not write the import report")


def run_first_run_import() -> None:
    """
    Import a pre-desktop project tree, once, on launch.

    **Never FAILS startup** — and the distinction matters to the desktop
    shell. Anything that goes wrong is logged and the app boots anyway:
    `tools/import_legacy` is the retry path, and an app that will not start is
    a worse outcome than an import that did not happen. But the call itself is
    synchronous inside `lifespan`, so the first request waits for the whole
    copy. A launcher showing a splash must budget for that, not for
    `/api/health` answering in the measured 2.3 s.

    **Idempotence comes from the receipts `legacy_import` writes**, not from a
    marker here. A marker is what lets a reinstall — new app-data, same
    projects folder — copy stale data over live work. It also means a launch
    with nothing to import records nothing, so a machine whose legacy root was
    not configured yet does not skip the import permanently.

    The `O_EXCL` lock stands in for the single-instance guard (D11/H1), which
    has not landed. Two launches can genuinely overlap today, and without it
    they interleave `copytree` calls into the same staging directory.
    """
    from services import legacy_import

    configured = get_settings().legacy_import_root
    if not configured:
        # No import configured. Until the packaged shell sets
        # PYPSAGUI_LEGACY_IMPORT_ROOT this is the normal path for a plain
        # checkout — a declared F1 deviation, not a silent no-op.
        return

    # Through `legacy_import.source_root_str`, not a local spelling: the
    # ledger and the receipts are keyed on this string, and the CLI resolving
    # symlinks while this did not made a second `--apply` re-copy everything.
    source = Path(legacy_import.source_root_str(configured))
    if not source.is_dir():
        logger.info("first-run import: %s does not exist; nothing to do", source)
        return

    lock = _import_lock_path()
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            age = time.time() - lock.stat().st_mtime
            if age < _LOCK_STALE_SECONDS:
                logger.info("first-run import: another instance holds the lock")
                return
            logger.warning("first-run import: reclaiming a stale lock (%.0fs old)", age)
            lock.unlink(missing_ok=True)
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except OSError:
        logger.exception("first-run import: could not take the lock")
        return

    try:
        with db_session_module.SessionLocal() as db:
            user = local_mode.get_local_user(db)
            if user is None:
                logger.warning("first-run import: no local identity; skipping")
                return
            # A manifest, exactly as the CLI writes: it is what `--rollback`
            # undoes, and it is the ledger that stops a project the user
            # DELETED from being re-imported on the next launch. Without it,
            # rollback simply does not exist on the path a real user takes.
            import app_paths

            stamp = datetime.now(tz=timezone.utc)
            manifest = (
                app_paths.app_data_dir()
                / f"import-manifest-{stamp:%Y%m%dT%H%M%S}.json"
            )
            report = legacy_import.import_all(
                db, source, local_mode.LOCAL_ORG_ID, user.id,
                apply=True, manifest_path=manifest,
            )
            if not report.records:
                manifest.unlink(missing_ok=True)
        if report.imported:
            logger.info(
                "first-run import: %d project(s) imported from %s",
                len(report.imported),
                source,
            )
        for line in report.failed + report.collisions + report.warnings:
            logger.warning("first-run import: %s", line)
        _persist_import_report(report, source)
    except Exception:  # noqa: BLE001 — a failed import must still yield an app
        logger.exception("first-run import failed; continuing without it")
    finally:
        lock.unlink(missing_ok=True)


@asynccontextmanager
def _load_skills_at_startup() -> None:
    """Read both skill roots at boot (chat harness issue 14), so a user skill
    the loader refuses (malformed, or named like a package skill) is logged
    when the app starts rather than on the first chat turn. Never fails boot:
    a broken skill costs that skill, not the app."""
    try:
        from harness import skills

        loaded = skills.registry()
        user = sum(1 for s in loaded.values() if s.source == "user")
        if user or skills.refusals():
            logger.info("startup: %d user skill(s) loaded, %d refused",
                        user, len(skills.refusals()))
    except Exception:  # noqa: BLE001 — a missing catalogue beats a dead app
        logger.exception("startup: skill registry failed to load; continuing")


async def lifespan(app: FastAPI):
    # Before the schema, the queue and every sweep: a second server on this
    # store must stop here (ONE-PROCESS-1).
    app_workers.hold_project_store(get_settings().database_url, get_settings().projects_root)
    if local_mode.is_local_mode():
        # First run on a fresh machine has no app-data directory, no database
        # and no identity. Order matters: the directories must exist before
        # Alembic opens the database file, or `upgrade` dies with "unable to
        # open database file".
        local_bootstrap.ensure_app_dirs()
        local_bootstrap.ensure_schema(get_settings().database_url)
        with db_session_module.SessionLocal() as db:
            local_mode.ensure_local_identity(db)
        # Fourth, and after the identity: imported rows need an org and a
        # creator.
        #
        # This is SYNCHRONOUS and uvicorn accepts no connection until lifespan
        # startup returns, so it delays the first request by however long the
        # copy takes — 113 MB on the tree this was written against. What it
        # never does is FAIL startup: every exception is swallowed and the app
        # boots anyway. An earlier version of this comment said "never blocks
        # startup" meaning the second thing, and a reviewer planning the
        # desktop splash reasonably read it as the first.
        run_first_run_import()
        # Local MCP exposure (issue 11): this launch's URL and bearer token,
        # for an agent on this machine. Never fails boot.
        try:
            from harness import mcp_server
            mcp_server.write_endpoint_file()
        except Exception:  # noqa: BLE001 — no endpoint file costs MCP clients, not the app
            logging.getLogger("pypsa_gui").exception("could not write the MCP endpoint file")
    elif local_bootstrap.is_default_sqlite(get_settings().database_url):
        # Web mode with no DATABASE_URL: a fresh dev checkout. Nothing else
        # creates the app-data directory, the schema or a sign-in. Never
        # fails boot, like the other startup steps.
        try:
            local_bootstrap.ensure_dev_admin()
        except Exception:  # noqa: BLE001 — a missing dev sign-in beats a dead app
            logger.exception("dev admin bootstrap failed; continuing without it")
    PyPSAService.initialize()
    # Decision-study forks a crash left behind (plan 2026-09-28 guided
    # investment study MVP-1, S9; gate S6 [N7]): throw-away tornado variants
    # and option forks whose study record is gone, and only what is provably
    # study-owned (`services/study/forks.py::sweep_leftover_forks`). BEFORE the
    # queue is reconciled: a job it re-enqueues on such a fork would make the
    # fork undeletable (`fork_solving`). Never fails boot.
    try:
        from services.study import forks as study_forks

        with db_session_module.SessionLocal() as db:
            swept = study_forks.sweep_leftover_forks(db)
        if swept:
            logger.info("startup: swept %d leftover decision-study fork(s): %s",
                        len(swept), ", ".join(swept))
    except Exception:  # noqa: BLE001 — a sweep that fails leaves forks, not a dead app
        logger.exception("decision-study fork sweep failed; continuing without it")
    # Solve-queue boot reconciliation. Placed AFTER `ensure_schema` (which runs
    # in the local branch above) so the table exists on the desktop path, and
    # after `PyPSAService.initialize()` so a resumed job has a service to build
    # contexts from. It swallows every exception — the same never-fail-boot
    # posture as `_chatbot_startup_check` and `run_first_run_import` — because
    # in web mode migrations are a deployment step this process does not own.
    try:
        from services import solve_job_store

        solve_job_store.reconcile_on_boot()
    except Exception:  # noqa: BLE001 — a queue that starts empty beats a boot that dies
        logging.getLogger("pypsa_gui").exception(
            "solve-queue boot reconciliation failed; continuing without it"
        )
    # Study harness runner (issue 02, design §6.6): AFTER the solve queue,
    # so the runs it takes over find their jobs' rows reconciled. Never
    # fails boot.
    try:
        from harness import runner as harness_runner

        harness_runner.start_default()
    except Exception:  # noqa: BLE001 — runs wait for the user instead
        logger.exception("harness runner did not start; runs advance only from chat")
    # Assistant memory §1.3 / §9 M7: drop the body of every proposal dismissed
    # 30 days ago or more (its dismissed_hash stays). Once per boot; a failure
    # leaves the bodies for the next boot and never fails this one.
    try:
        from db.session import SessionLocal
        from services import memory_store

        with SessionLocal() as _db:
            memory_store.sweep_dismissed(_db)
    except Exception:  # noqa: BLE001 — a sweep must never fail boot
        logger.exception("memory: dismissed-proposal sweep did not run")
    # Assistant memory issue 04: the dream worker. Its start settles jobs whose
    # lease lapsed (GK B D3). Off under pytest; never fails boot.
    try:
        from harness import dream as memory_dream

        memory_dream.start_default()
    except Exception:  # noqa: BLE001 — dream jobs wait for the next boot
        logger.exception("memory: dream worker did not start")
    _load_skills_at_startup()
    # Called here and not registered with `on_event`: FastAPI ignores those
    # handlers when the app has its own lifespan.
    for step in (_chatbot_startup_check, _speech_boot_sweep):
        try:
            step()
        except Exception:  # noqa: BLE001 — neither may fail boot
            logger.exception("startup step failed; continuing without it")
    # Ask macOS for the projects root NOW, on a thread, rather than letting
    # the first data request discover it is gated. On a granted machine this
    # costs microseconds; on a fresh build it is what turns an unbounded hang
    # into a 503 that names the dialog. See services/fs_permission.py — the
    # behaviour is measured, not theorised.
    #
    # Deliberately AFTER the yield-blocking work above and never awaited:
    # lifespan startup must not itself park on the consent dialog, or uvicorn
    # accepts no connection at all and even /api/chat/health goes dark.
    try:
        _projects_root = get_settings().projects_root

        def _touch_projects_root() -> None:
            _projects_root.mkdir(parents=True, exist_ok=True)
            next(os.scandir(_projects_root), None)

        fs_permission.start_probe(_touch_projects_root)
    except Exception:  # noqa: BLE001 — a probe must never break startup
        logger.exception("could not start the projects-root access probe")
    yield
    try:
        from harness import runner as harness_runner

        harness_runner.stop_default()
    except Exception:  # noqa: BLE001
        logger.exception("harness runner did not stop cleanly")
    try:
        from harness import dream as memory_dream

        memory_dream.stop_default()  # releases its lease, owner-checked (D10)
    except Exception:  # noqa: BLE001
        logger.exception("memory: dream worker did not stop cleanly")


app = FastAPI(
    title="GridSpine API",
    version=APP_VERSION,
    lifespan=lifespan,
    # Runs before every endpoint on every router: binds the caller's session to
    # its active project so the ~110 routes that name no project resolve
    # per-user instead of through a process global (Step 0b). Then refuses a
    # project viewer's write, after the binding it reads (project-viewer-role 01).
    # Last, a JSON body with an invalid character (services/request_text.py).
    dependencies=[
        Depends(bind_active_project),
        Depends(project_write_gate.check_project_write),
        Depends(request_text.refuse_invalid_characters),
    ],
)

# The Tariff model's defaults-pack stamp lookup (gridspine-library-eu 05, GK A G5-1):
# a model module holds no service imports, so the app registers it, in any import order.
stamp_currency.register()


def _json_safe(obj):
    """Replace a non-finite float anywhere in ``obj`` with its repr string,
    so the object can be serialised by a JSON encoder that refuses NaN/inf.
    Half a character (a lone surrogate) has no UTF-8 form: a question mark."""
    if isinstance(obj, str):
        return obj.encode("utf-8", "replace").decode()
    if isinstance(obj, float) and not math.isfinite(obj):
        return repr(obj)
    if isinstance(obj, dict):
        return {_json_safe(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


@app.exception_handler(RequestValidationError)
async def _request_validation_as_422(request: Request, exc: RequestValidationError):
    """Phase 12f. A pydantic refusal echoes the offending ``input`` in its
    error list, and when that input is ``inf`` or ``NaN`` (the create
    schemas refuse those in the five finite-default LP bounds) starlette's
    JSON encoder raises ``Out of range float values are not JSON compliant``
    while writing the 422 — so the client saw a 500 (measured live, S29.6).
    Same body FastAPI's default handler builds, with non-finite inputs
    rendered as their repr. A tariff stamp refusal keeps its own kind
    (gridspine-library-eu 05, GK A G5-1): pydantic reports any ValueError as
    ``value_error``, so it is re-typed ``tariff_stamp_unreadable`` here.
    An ``input`` nested too deep to write is left out."""
    errors = [_typed_tariff_stamp_error(e) for e in exc.errors()]
    try:
        return JSONResponse(
            status_code=422,
            content={"detail": _json_safe(jsonable_encoder(errors))})
    except RecursionError:
        errors = [{k: v for k, v in e.items() if k != "input"} for e in errors]
        return JSONResponse(
            status_code=422,
            content={"detail": _json_safe(jsonable_encoder(errors))})


def _typed_tariff_stamp_error(err: dict) -> dict:
    from models.commercial import TariffStampUnreadableError

    cause = (err.get("ctx") or {}).get("error")
    if not isinstance(cause, TariffStampUnreadableError):
        return err
    return {**err, "type": cause.code, "msg": str(cause)}


@app.exception_handler(SceneError)
async def _scene_error_as_its_status(request: Request, exc: SceneError):
    """SC-01a. A Site 3D scene refusal raised under a route that is not a
    scene route (an export, Save-As, scenario or snapshot copying a damaged
    scene: `integrity_error`) answers with its own status and the same
    ``{detail: {error_kind, message, …}}`` body the scene routes raise,
    never an unclassified 500."""
    return JSONResponse(status_code=exc.status, content=exc.to_body())


@app.exception_handler(ProjectLookupUnavailable)
async def _project_lookup_unavailable(request: Request, exc: ProjectLookupUnavailable):
    return project_lookup_refusal()


def _csrf_rejection(request: Request) -> JSONResponse | None:
    """
    Refuse a state-changing request that cannot prove same-origin intent.

    Two independent checks, both required — either alone is bypassable:

      1. **Origin/Referer must be allowlisted when present.** A browser always
         attaches one to a cross-origin state-changing request. A request with
         neither header did not come from a cross-site browser context, so it
         is allowed through to check 2; that is not a hole, because the CSRF
         threat model is specifically "attacker page drives the victim's
         browser", and a non-browser client attacking directly has no victim
         cookie to ride on.
      2. **Double-submit token.** The `X-CSRF-Token` header must equal the
         CSRF cookie. An attacker page can make the browser *send* the cookie
         (`SameSite=None`) but cannot *read* it to copy into a header — unless
         its origin is allowlisted and credentialed, which is exactly why
         check 1 and the CORS allowlist are the same decision.

    Requests carrying no session cookie are exempt: there is no authority to
    forge, and refusing them would turn every anonymous 401 into a confusing
    403.
    """
    # Local mode issues no session cookie, so the exemption below would already
    # let every request through — but a stale cookie left in a packaged webview
    # profile would re-arm the check against a user who has no way to obtain a
    # matching CSRF token.
    if local_mode.is_local_mode():
        return None

    settings = get_settings()
    if not request.cookies.get(settings.session_cookie_name):
        return None

    origin = request.headers.get("origin")
    if origin is None:
        origin = security.origin_of_referer(request.headers.get("referer"))
    if origin is not None and not security.is_allowed_origin(origin):
        return JSONResponse(
            status_code=403,
            content={
                "detail": "Cross-origin request rejected.",
                "code": "csrf_origin_rejected",
            },
        )

    if not security.csrf_tokens_match(
        request.cookies.get(settings.csrf_cookie_name),
        request.headers.get(settings.csrf_header_name),
    ):
        return JSONResponse(
            status_code=403,
            content={
                "detail": (
                    "Missing or invalid CSRF token. Reload the page to obtain a "
                    "fresh token, then retry."
                ),
                "code": "csrf_token_invalid",
            },
        )
    return None


# NOTE ON MIDDLEWARE ORDER — Starlette makes the LAST-added middleware the
# OUTERMOST. The three below are therefore declared innermost-first:
#
#   CORS  →  replica id  →  auth + CSRF + undo  →  routes
#
# That order is load-bearing in both directions. CORS must be outermost or a
# 401 from the auth gate returns with no `Access-Control-Allow-Origin` and the
# browser reports it as an opaque CORS failure instead of "log in" (it did,
# before this note). The replica header must sit outside the auth gate so that
# a rejected request still identifies which replica rejected it — otherwise the
# multi-replica QA cases cannot attribute a failure.
#
# Innermost of all, the decision-study body limit (F1 B2): it refuses an
# oversized `/api/projects/{name}/studies` body 413 before anything parses
# it, and leaves every other route alone. Inside the auth gate, so an
# unauthenticated request is still answered 401 first.
app.add_middleware(StudyBodyLimitMiddleware)
app.add_middleware(ResultsSourceMiddleware)  # X-Results-Source on a study-solve read (template-e2e 58)


@app.middleware("http")
async def undo_snapshot_middleware(request: Request, call_next):
    """
    Push an undo snapshot before every mutating network/io request.

    If the downstream handler returns a 4xx/5xx error the snapshot is popped
    back off so failed mutations don't consume undo slots.

    Also short-circuits with 409 when the solver worker is in-flight — gate
    sits at the top of the chain so a blocked request never costs an undo
    snapshot or a dispatch-invalidation probe.
    """
    path = request.url.path
    normalized_path = path.rstrip("/") or "/"
    is_write = request.method in ("POST", "PUT", "DELETE", "PATCH")

    is_api = normalized_path == "/api" or normalized_path.startswith("/api/")

    # ── CSRF: Origin/Referer check + double-submit token ──────────────────
    # Runs BEFORE session resolution so a forged request is refused without
    # touching the database. Scoped to state-changing methods on /api; safe
    # methods and the public auth paths (login/reset, which have no session to
    # ride on) are exempt.
    if (
        is_api
        and request.method not in security.CSRF_SAFE_METHODS
        and normalized_path not in _AUTH_PUBLIC_PATHS
    ):
        rejection = _csrf_rejection(request)
        if rejection is not None:
            return rejection

    if (
        request.method != "OPTIONS"
        and is_api
        and normalized_path not in _AUTH_PUBLIC_PATHS
    ):
        try:
            with db_session_module.SessionLocal() as db:
                if local_mode.is_local_mode():
                    # The desktop build has no login, so the seeded identity is
                    # injected here rather than resolved from a session cookie.
                    # Re-fetched per request, never cached: sessionmaker runs
                    # with expire_on_commit=True, so a cached User goes detached
                    # and reading user.id raises DetachedInstanceError inside
                    # project_registry / project_acl.
                    request.state.auth_user = local_mode.get_local_user(db)
                else:
                    request.state.auth_user = resolve_request_user(request, db)
        except Exception:
            # Misconfigured/unreachable DB must not surface as an opaque 500 on
            # every /api call (that looked like a broken workbench to reviewers
            # when auth was on without Postgres).
            logger.exception("auth database unavailable while enforcing session")
            if local_mode.is_local_mode():
                # A desktop user has no Postgres to start and no alembic to run;
                # the realistic cause is a second copy holding the SQLite file.
                detail = (
                    "Local database unavailable. Close any other running copy "
                    "of GridSpine and try again."
                )
            else:
                detail = (
                    "Auth database unavailable. Start Postgres (or use a "
                    "sqlite DATABASE_URL), run alembic upgrade head, then "
                    "restart the backend."
                )
            return JSONResponse(status_code=503, content={"detail": detail})
        if request.state.auth_user is None:
            return _authentication_required()

        # ── Session-bound active project (Step 0b) ─────────────────────────
        # Bound here for the whole request: for this middleware's own code (the
        # gates, the undo snapshot push, the dispatch-invalidation probe) and
        # for the endpoint, which runs in a task that starts with a copy of
        # this context. `deps.bind_active_project` binds the same project again
        # and refuses if this binding did not arrive.
        #
        # No binding, no request: a signed-in request whose project cannot be
        # looked up is refused here, before any gate, undo snapshot or route.
        # The one exemption is signing out (`deps.LOGOUT`): it needs no project
        # and must work while lookups fail, so nothing is looked up for it.
        try:
            # Local re-import, deliberately. Later in THIS function several
            # blocks do `from services.pypsa_service import PyPSAService`, which
            # makes the name function-local for the whole body — so the
            # module-level import is shadowed here and reading it raises
            # UnboundLocalError. The binding then silently failed (swallowed by
            # the except below) and every middleware-local read fell back to the
            # process foreground, which is precisely the bug this block exists
            # to prevent. Keep this import, or hoist every other one.
            from services.pypsa_service import PyPSAService

            if not is_logout(request):
                with db_session_module.SessionLocal() as db:
                    session_row = resolve_request_session(request, db)
                    if session_row is not None:
                        ctx, slot = active_project.resolve_for_session(db, session_row)
                        # Context, P33b box (shared with the handler's context
                        # copy, so the edit-counter bump below lands on the ctx
                        # the request ENDED on), registry slot and scratch slot.
                        PyPSAService.bind_request_scope(
                            ctx, slot, active_project.scratch_key(session_row)
                        )
                    elif not local_mode.is_local_mode():
                        # The session ended between the two lookups. The desktop
                        # app has no session and works on the process network.
                        return _authentication_required()
        except Exception:  # noqa: BLE001
            logger.exception("could not bind the session's active project")
            return project_lookup_refusal()

    # ── Shutting-down gate (workstream H, step 1) ─────────────────────
    # Set before the quit confirmation is even shown, and cleared again if the
    # user cancels. It lives here for the same reason the solver gate does:
    # this is the one place every mutating request passes through, and the
    # alternative is a check in ~30 endpoints.
    #
    # Hiding the window does NOT do this. The frontend keeps 20 refetch
    # intervals, a 5-minute autosave and a 45 s lock heartbeat running behind a
    # hidden window, and its SSE stream stays connected — so without an actual
    # gate the app carries on writing while the shutdown sequence is flushing.
    #
    # GETs pass: the window is still visible during the confirm dialog and a
    # blank workbench behind it would be alarming for no benefit.
    if (is_write
            and shutdown_service.mutations_gated()
            and path not in _SHUTDOWN_GATE_EXEMPT):
        return JSONResponse(
            status_code=503,
            content={
                "code": shutdown_service.SHUTTING_DOWN_CODE,
                "detail": (
                    "GridSpine is shutting down and is no longer accepting "
                    "changes. If you cancelled the quit, this clears itself."
                ),
            },
        )

    # ── Harness-run gate (study harness §6.6, GK B) ────────────────────
    # A run that dispatches or waits on an effectful step holds its project;
    # a foreground write to it is refused rather than racing the runner, in
    # local mode too. Same paths and exemptions as the foreign-lock gate
    # below; reads and the chat routes (stop, resume) stay open. Before the
    # solver gate: during a run's solve the user is told the run holds it.
    if (is_write
            and any(path.startswith(p) for p in _FOREIGN_LOCK_GATE_PREFIXES)
            and not _foreign_lock_gate_exempt(path)):
        from services import harness_locks
        if harness_locks.refuses_active():
            return JSONResponse(status_code=409, content={"detail": harness_locks.detail(),
                                                          "code": "project_locked"})

    # ── Solver-in-flight gate ─────────────────────────────────────────
    # Refuse writes to /api/network/* and /api/io/* while the LP worker
    # thread is alive (running OR in the post-LP restore window). Without
    # this, the request races the worker's n.add/n.remove and either
    # corrupts the in-memory network or blocks on the PyPSA lock until
    # axios times out at 30 s. Endpoint-level gates on save + preflight
    # cover those two routes with context-specific messages; this is the
    # catch-all for everything else.
    if (is_write
            and any(path.startswith(p) for p in _SOLVER_BLOCKING_PREFIXES)
            and not _solver_blocking_exempt(path)):
        from routers.simulation import _solver_in_flight
        if _solver_in_flight():
            return JSONResponse(
                status_code=409,
                content={
                    "detail": (
                        "Cannot mutate network state while a solver worker is "
                        "active. The LP build is in-flight and mutating the "
                        "in-memory network mid-solve would race with PyPSA's "
                        "internal n.add()/n.remove() calls (vintage expansion, "
                        "slack generators, dispatch fix). Wait for the solver "
                        "to finish or abort it via /api/simulation/abort and "
                        "retry — the lock-status indicator in the header polls "
                        "every 0.5 s."
                    ),
                    "code": "solver_in_flight",
                },
            )
        # ── Live-network study gate (P27a, A1) ─────────────────────────
        # Refuses an edit while a study that re-solves the user's OWN network
        # object runs (LIVE_NETWORK_STUDIES). Since template-e2e 59 (2) every
        # study solves a private copy, so the set is empty and an edit reads
        # the finished record stale instead. The request's context was bound
        # above (`bind_request_context`), so `get_solver_state()` is THIS
        # project's state.
        if any(path.startswith(p) for p in _STUDY_EDIT_PREFIXES):
            from services.project_context import LIVE_NETWORK_STUDIES
            from services.pypsa_service import PyPSAService
            from services.study_state import study_in_flight_detail
            detail = study_in_flight_detail(
                PyPSAService.get_solver_state(), "edit the network",
                keys=LIVE_NETWORK_STUDIES)
            if detail:
                return JSONResponse(
                    status_code=409,
                    content={"detail": detail, "code": "study_in_flight"},
                )

    # ── Foreign-lock gate (project-write-safety Task 6) ────────────────
    # The resident ProjectContext is shared per (org, project): both a lock
    # holder's session and a non-holder's session that `activate` the same
    # project point at the SAME in-memory network. Route-edge enforcement
    # (`_enforce_project_lock`, routers/projects.py + routers/snapshots.py)
    # covers /api/projects/* writes, but /api/network/* and /api/io/* never
    # resolve a `project` row — without this, a non-holder's component edit
    # lands in the holder's memory and the holder's next autosave persists
    # it. CHECK ONLY — never an ACQUIRE; a free/expired lock, the holder's
    # own writes, local mode, an unbound scratch context, or a request with
    # no resolved auth_user all pass through untouched. "Check only" is
    # about acquisition, not about the DB call being read-only: `get_lock`
    # prunes an expired row via `_prune_expired`, which does a DELETE +
    # commit on that path — so this still needs the same fail-open handling
    # every other DB access in this middleware gets (see the auth block
    # above), not a bare unguarded call.
    if (is_write
            and any(path.startswith(p) for p in _FOREIGN_LOCK_GATE_PREFIXES)
            and not _foreign_lock_gate_exempt(path)):
        gate_user = getattr(request.state, "auth_user", None)
        if gate_user is not None and not local_mode.is_local_mode():
            binding_uuid = None
            try:
                # Local re-import: see the UnboundLocalError note on the
                # module-level `PyPSAService` import above — several blocks
                # earlier in this function do `from services.pypsa_service
                # import PyPSAService`, which makes the name function-local
                # for this whole body.
                from services.pypsa_service import PyPSAService

                active_ctx = PyPSAService.get_active_context()
                binding_uuid = active_ctx.project_uuid
            except Exception:
                binding_uuid = None  # unbound scratch context — nothing to guard
            if binding_uuid is not None:
                from services import project_locks

                try:
                    lock_project_id = uuid.UUID(binding_uuid)
                except (TypeError, ValueError):
                    lock_project_id = None
                if lock_project_id is not None:
                    try:
                        with db_session_module.SessionLocal() as gate_db:
                            lock = project_locks.get_lock(gate_db, lock_project_id)
                            if (
                                lock is not None
                                and lock.holder_user_id != gate_user.id
                            ):
                                return JSONResponse(
                                    status_code=409,
                                    content={
                                        # I1: same object shape
                                        # `_enforce_project_lock` and the
                                        # enqueue check send, so the
                                        # frontend's `_lockFromErrorDetail`
                                        # can name the holder in the
                                        # read-only banner from ANY of the
                                        # three emitters. The top-level
                                        # `code` stays for the existing
                                        # quiet-toast keying.
                                        "detail": {
                                            "error_kind": "project_locked",
                                            "message": (
                                                "This project is being edited "
                                                "by another user. Their edit "
                                                "lock must expire or be "
                                                "released before network "
                                                "changes are accepted."
                                            ),
                                            "lock": project_locks.serialize_lock(
                                                gate_db,
                                                lock_project_id,
                                                gate_user.id,
                                            ),
                                        },
                                        "code": "project_locked",
                                    },
                                )
                    except Exception:
                        # get_lock is NOT read-only (see the comment above):
                        # _prune_expired does a DELETE + commit on the
                        # expired-lock path, so two concurrent writes racing
                        # one lock's expiry can raise a SQLAlchemy
                        # StaleDataError (the loser's DELETE matches 0 rows),
                        # and an unreachable/misconfigured DB raises here too.
                        #
                        # FAIL CLOSED (F4). This branch is NOT the same as the
                        # pass-through branches above it: a free lock, an
                        # unbound context and an absent auth_user all KNOW
                        # there is nothing to guard, whereas a DB error means
                        # the lock is UNKNOWN. Allowing the write is then
                        # exactly the case the gate exists for — a non-holder's
                        # edit landing in the holder's shared resident context
                        # — waved through because the check that would have
                        # caught it broke. The auth block a few blocks above
                        # answers an unreachable DB with 503 for the same
                        # reason.
                        logger.exception(
                            "foreign-lock gate: DB check failed; refusing "
                            "the write (lock state unknown)"
                        )
                        return JSONResponse(
                            status_code=503,
                            content={
                                "detail": (
                                    "Could not verify this project's edit "
                                    "lock, so the change was not applied. "
                                    "Retry in a moment; if it persists, "
                                    "check the database connection."
                                ),
                                "code": "project_lock_unavailable",
                            },
                        )

    should_snapshot = (
        is_write
        and path not in _UNDO_EXCLUDE
        and any(path.startswith(p) for p in _UNDO_PREFIXES)
    )

    pushed = False
    if should_snapshot:
        # Coalesce rapid bursts (a canvas drag fires many sequential PUTs) into
        # one snapshot — claim_push_slot() returns False inside the coalesce
        # window so we skip the (100ms+) export. The timer state lives in
        # undo_service so it travels with the undo subsystem.
        from services import undo_service
        if undo_service.claim_push_slot():
            try:
                from routers.network import _push_undo_snapshot
                # _push_undo_snapshot does an n.export_to_netcdf() round-trip which
                # can take seconds on a large network. Running it directly here
                # would freeze the event loop and starve concurrent GETs (notably
                # the /undo/info poll, which then hits the 30s axios timeout and
                # makes the UI look like project data has been lost). Off-load to
                # a worker thread so the loop keeps serving other requests.
                await asyncio.to_thread(_push_undo_snapshot)
                pushed = True
            except Exception:
                pass  # never crash a request because of undo machinery

    # Capture pre-mutation dispatch state. We snapshot the status BEFORE
    # `call_next` so we can compare AFTER — only invalidate if there WAS
    # dispatch beforehand. This lets us skip the clear when the network was
    # already unsolved (no `_t` data to clear) or when the mutation is the
    # very FIRST after a clear (no dispatch state to lose).
    pre_dispatch = None
    bulk_class = None
    renamed = False
    if request.method == "PATCH" and path == "/api/network/_bulk":
        try:
            bulk_class = (await request.json()).get("component_class")
        except Exception:
            bulk_class = None
    elif request.method == "PUT" and path.startswith("/api/network/"):
        # A rename drops the row's result columns, and renaming a class's only member
        # leaves no shape mismatch to see, so a rename never keeps the run (pg13).
        try:
            new_name = (await request.json()).get("name")
            renamed = new_name is not None and new_name != path.rstrip("/").rsplit("/", 1)[-1]
        except Exception:
            renamed = False
    will_check_dispatch = (
        is_write
        and path not in _DISPATCH_INVALIDATE_EXCLUDE
        and any(path.startswith(p) for p in _DISPATCH_INVALIDATE_PREFIXES)
    )
    if will_check_dispatch:
        try:
            from services.dispatch_status import dispatch_status
            from services.pypsa_service import PyPSAService
            pre_dispatch = dispatch_status(PyPSAService.get_network())
        except Exception:
            pre_dispatch = None  # treat as "unknown" → don't clear

    try:
        response = await call_next(request)
    except BaseException:
        # PG-04a F1: a write that raised may have changed the network first.
        if is_write and any(path.startswith(p) for p in _UNDO_PREFIXES):
            _bump_request_inputs()
        raise

    # ★ P33b B1: an accepted write under the undo prefixes is an EDIT — bump
    # the project's edit counter (`ProjectContext.network_revision`). Undo IS
    # an edit (it is in `_UNDO_EXCLUDE` only so it never captures itself);
    # `/undo/info` is a read. A refused write (4xx/5xx) never bumps. The bump
    # goes to the ctx the request ended on — after an undo that is the re-keyed
    # project ctx (step 0); after "New" or an io import it is the fresh draft,
    # never the project the user left.
    if (
        is_write
        and 200 <= response.status_code < 300
        and path != "/api/network/undo/info"
        and any(path.startswith(p) for p in _UNDO_PREFIXES)
    ):
        try:
            from services import dirty_state
            from services.pypsa_service import PyPSAService
            box = PyPSAService._request_ctx_box.get()
            dirty_state.bump_revision(box[0] if box else None)
        except Exception:  # noqa: BLE001 — never fail an applied edit
            logger.exception("could not bump the network revision")
    elif (
        is_write
        and response.status_code >= 400
        and any(path.startswith(p) for p in _UNDO_PREFIXES)
    ):
        # PG-04a F1: a refused write keeps the edit counter, but a route may
        # have changed the network in place before it failed (the undo pop
        # below drops the snapshot without restoring it).
        _bump_request_inputs()

    # Rollback the snapshot if the mutation was rejected by the server.
    if pushed and response.status_code >= 400:
        try:
            from services import undo_service
            undo_service.pop()
        except Exception:
            pass

    # Auto-invalidate solver dispatch on any successful /api/network/*
    # mutation when there WAS dispatch to clear. Centralising this in the
    # middleware means cascade-deletes, /bulk writes, rename, global-
    # constraint mutations, clustering, snapshot reshapes, and any future
    # /api/network/* endpoint all benefit — without each having to call
    # the invalidation helper. PyPSA's `n.add()` / `n.remove()` doesn't
    # auto-clear `_t` tables on topology mutations; without this, dispatch
    # lingers in a misleading half-state ("stale" per the Phase 4 check)
    # that the user sees as "Results tab still has numbers but the solver
    # was never re-run for this topology".
    if (
        will_check_dispatch
        and pre_dispatch is not None
        and pre_dispatch != "none"
        and 200 <= response.status_code < 300
    ):
        try:
            from services import change_log_service
            from services.dispatch_status import clear_dispatch, dispatch_status
            from services.pypsa_service import PyPSAService
            with PyPSAService.get_lock():
                parts = path.strip("/").split("/")
                kept = (
                    (request.method == "PUT" and len(parts) == 4 and parts[2] in _VALUE_EDIT_ROUTES
                     or bulk_class in _VALUE_EDIT_CLASSES)
                    and not renamed
                    and pre_dispatch == "fresh"
                    and dispatch_status(PyPSAService.get_network()) == "fresh"
                )
                cleared = False if kept else clear_dispatch(PyPSAService.get_network())
            if cleared:
                # Reset simulation lifecycle state so the StatusBar transitions
                # back to "Idle" and /results/* gates return 204 until the
                # user re-runs the solver. Use `_state_update` (lock-protected
                # multi-key write) rather than direct dict writes — the /status
                # reader polls via `_state_snapshot()` which holds the same
                # lock; without it a concurrent reader could observe
                # `status="completed"` paired with `objective=None` mid-write.
                try:
                    from routers.simulation import _state_update
                    _state_update(
                        status="idle",
                        condition=None,
                        objective=None,
                        solve_time=None,
                    )
                except ImportError:
                    pass
                change_log_service.log(
                    "dispatch_invalidated", "Network", "",
                    f"Solver dispatch cleared after mutation: {request.method} {path}",
                )
        except Exception:
            # Never let invalidation machinery crash a successful mutation.
            pass

    return response


@app.middleware("http")
async def replica_identity_middleware(request: Request, call_next):
    """
    Stamp every response with an opaque per-process id.

    Mandated test infrastructure, not diagnostics: without it a sticky proxy
    makes every multi-replica assertion pass while state is still process-local
    — the exact failure mode `smoke/qa_e2e.py` already had when it asserted on
    HTTP 200 alone. Opaque (keyed hash of pid + boot nonce) so it cannot be
    read as topology.
    """
    if local_mode.is_local_mode():
        # Replica identity is multi-replica test infrastructure. One process,
        # one machine, no proxy — the header is dead weight locally.
        return await call_next(request)
    response = await call_next(request)
    response.headers[security.REPLICA_HEADER] = security.replica_id()
    return response


app.add_middleware(
    CORSMiddleware,
    # Explicit allowlist, env-driven via `cors_allowed_origins`.
    #
    # This replaced `allow_origin_regex=r"https://.*\.cursorusercontent\.com"`,
    # and the replacement had to ship together with the CSRF check above. Under
    # the wildcard, ANY page on that domain was an allowlisted *credentialed*
    # origin: it passed the Origin/Referer check, CORS let it read the response,
    # and it could therefore read the double-submit token and forge with it.
    # `SameSite=None` means the session cookie rides along. Adding an origin
    # here grants it CSRF-forging capability — review the two together.
    allow_origins=sorted(security.allowed_origins()),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # The results pages read which solve they show and whether it is out of date (template-e2e 58).
    expose_headers=[security.REPLICA_HEADER, RESULTS_SOURCE_HEADER, "X-Results-State", io.NOT_CARRIED_HEADER,
                    io.SNAPSHOT_HEADER],
)

app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
# Admin is a multi-tenant surface, and there is no second tenant locally.
# `/api/admin/legacy-projects/{name}/claim` shutil.moves whole project
# directories, which is the one that actually matters.
#
# A router-level dependency, NOT an `if` around include_router: conftest
# imports `main` with local mode unset, so an import-time guard would register
# the router permanently and no fixture could un-register it. The guard itself
# lives in `local_mode` so the four `legacy_migrate` doors — two here, two on
# the projects router, which cannot be gated wholesale — state the reason once.
app.include_router(
    admin.router,
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(local_mode.reject_in_local_mode)],
)
# SCU 05 L4 PR4c2: live lookup admin (org admin; the kill switch super-admin).
app.include_router(
    live_fetch_admin.router,
    prefix="/api/admin/live-fetch",
    tags=["admin"],
    dependencies=[Depends(local_mode.reject_in_local_mode)],
)
# Edge Investment Case (P1 WP1.1b): the org-scoped Library.
app.include_router(library.router, prefix="/api/library", tags=["library"])
# SCU06 S1: the ENTSO-E token (super-admin) and the project's day-ahead fetch.
app.include_router(market_prices.router, prefix="/api/market-prices", tags=["market-prices"])
# The shipped (common) cost references: read-only, the same for every org.
app.include_router(library_references.router, prefix="/api/library/references", tags=["library"])
app.include_router(library_shelves.router, prefix="/api/library/shelves", tags=["library"])
app.include_router(library_regions.router, prefix="/api/library/regions", tags=["library"])
# The Parameter catalogue (expert-catalogue 01a): project-free, the same for every org and caller.
app.include_router(catalogue.router, prefix="/api/catalogue", tags=["catalogue"])
app.include_router(network.router, prefix="/api/network", tags=["network"])
# Mount /api/network/cluster from the dedicated clustering router. Sharing the
# /api/network prefix keeps the endpoint adjacent to other network mutations.
app.include_router(clustering.router, prefix="/api/network", tags=["clustering"])
# Per-period capacity bounds (vintage expansion). Sits under /api/network so
# its mutations pick up the auto-undo + dispatch-invalidation middleware.
app.include_router(vintage.router, prefix="/api/network", tags=["vintage"])
# AS-09 spectrum input: the tier-split write sits under /api/network (lock gate, auto-undo); the trace
# analysis changes nothing and sits outside it.
app.include_router(spectrum.router, prefix="/api/network", tags=["spectrum"])
# "Use this design" (issue 45) edits the network, so it is behind every gate of this prefix; it makes its own undo step.
app.include_router(integrated_design.network_router, prefix="/api/network", tags=["integrated-design"])
app.include_router(spectrum.analysis_router, prefix="/api/spectrum", tags=["spectrum"])
app.include_router(changelog.router, prefix="/api/changelog", tags=["changelog"])
app.include_router(simulation.router, prefix="/api/simulation", tags=["simulation"])
# STAGED-AC-1: every router under /api/results passes `results._whole_periods` (the results router carries it
# itself): no reader shows a period that an AC power flow alone left without a result as 0.
app.include_router(results.results_router, prefix="/api/results", tags=["results"])
# Reserve products on backup storage (DC grid readiness 06): read-only.
app.include_router(reserves.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# The plan-vs-operation gap (DC grid readiness 07 S3): read-only.
app.include_router(operational_gap.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# The generator-contingency SCUC result (DC 22): read-only.
app.include_router(scuc.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# Firm power after a unit trip and the cost split (DC 20 follow-up (a)): read-only.
app.include_router(firm_power.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# Normal and emergency co-optimisation: per-event cost, shortfall and coverage (DC 26 PR3): read-only.
app.include_router(contingency_dispatch.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# The Energy Hub study's front stage (DC 01): read-only.
app.include_router(eh_front.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# The cost per tonne of ammonia (guided-results 10): read-only.
app.include_router(product_cost.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# One party's NPV across the scenarios (site-commercial-ux 15): read-only.
app.include_router(party_scenarios.router, prefix="/api/results", tags=["results"], dependencies=[Depends(results._whole_periods)])
# Per-asset "Asset Detail" results (Phase 1). Mounted AFTER results_router so
# the more specific /api/results/asset/... prefix registers without being
# shadowed; the two routers don't share any literal path segments in practice
# but this keeps the ordering convention consistent with the rest of the file.
app.include_router(asset_results.router, prefix="/api/results/asset", tags=["asset-results"], dependencies=[Depends(results._whole_periods)])
# Assistant-assurance 06 (A5.2): results tabs' payloads with their displayed-data binding.
app.include_router(results_displayed.router, prefix="/api/results/displayed", tags=["results"], dependencies=[Depends(results._whole_periods)])
# Sequential multi-project solve queue (Phase A / C1). Sits under /api/simulation
# so it's adjacent to the foreground solve lifecycle it shares (_state, log_stream).
app.include_router(solve_queue.router, prefix="/api/simulation/queue", tags=["solve-queue"])
app.include_router(io.router, prefix="/api/io", tags=["io"])
# The Excel input workbook (IMPORTS-1): outside /api/io, since it never touches the open network.
app.include_router(workbook.router, prefix="/api/workbook", tags=["io"])
# The manual-mapping form's preview of an equipment table: a read, mounted outside
# /api/network so it takes no undo snapshot and clears no results.
from routers.network_equipment_table import preview_router as _equipment_table_preview  # noqa: E402

app.include_router(_equipment_table_preview, prefix="/api/equipment_table", tags=["network"])
# The import dialog's preview of values cited from a PDF (data-to-model slice 2): a read too.
from routers.network_document_values import preview_router as _document_values_preview  # noqa: E402

app.include_router(_document_values_preview, prefix="/api/document_values", tags=["network"])
# The cost-reference card's preview of one shipped reference on one asset: a read too.
from routers.network_library_reference import preview_router as _library_reference_preview  # noqa: E402

app.include_router(_library_reference_preview, prefix="/api/library_reference", tags=["network"])
# Its import tariff and PPA write: a solver-config write, so under the gated `/api/simulation/`.
from routers.network_document_values import commercial_router as _document_values_commercial  # noqa: E402

app.include_router(_document_values_commercial, prefix="/api/simulation/document_values", tags=["simulation"])
# Path-scoped per-project READ endpoints (B6). Mounted BEFORE projects/snapshots
# so its `{project_id}/network/...` routes (static `network` segment) resolve
# first — they don't collide with projects.py's `{name}/<static>` routes, but
# registering ahead keeps the more-specific path templates unambiguous. These
# reads resolve a SPECIFIC project's context via ProjectDep WITHOUT moving the
# active foreground; GETs aren't gated by the write-middleware.
app.include_router(project_network.router, prefix="/api/projects", tags=["project-network"])
# Compare/results-summary analytics (specific `/{name}/compare-state` +
# `/{name}/results-summary` paths) — registered before projects.router for
# clarity; the extra path segment means the `/{name}` catch-all never shadows it.
app.include_router(compare.router, prefix="/api/projects", tags=["compare"])
# `require_file_access` guards EVERY router mounted under /api/projects, because
# every route on them resolves a path under the projects root. It is a no-op
# wherever the grant is held; where it is not, it is the difference between a
# 503 that says "click Allow" and a request that never returns.
#
# That includes the FMEA worksheet sidecar: `get_worksheet`/`put_worksheet` and
# the stress-scenario pair read and write under `project.directory`, so leaving
# them off this list would have been a hole in the guarantee, not an exemption.
#
# The worksheet's specific `/{name}/worksheet` path is registered BEFORE
# projects.router so the `/{name}` catch-all never shadows it. Manual rows +
# overlays only; computed rows come from /results/copt and merge client-side.
_projects_router_guard = [Depends(fs_permission.require_file_access)]
app.include_router(
    adequacy_worksheet.router, prefix="/api/projects", tags=["adequacy"],
    dependencies=_projects_router_guard,
)
app.include_router(
    shapes.router, prefix="/api/projects", tags=["shapes"],
    dependencies=_projects_router_guard,
)
app.include_router(
    market_prices.project_router, prefix="/api/projects", tags=["market-prices"],
    dependencies=_projects_router_guard,
)
# Study reports (WP1): `/{name}/reports…` — same posture as the worksheet
# (ProjectAccessDep on every route, lock-checked delete, paths joined only from
# `AuthorizedProject.directory` + a regex-validated id). Registered BEFORE
# projects.router for the same reason. The `reports/` directory is in
# `projects._BUNDLE_DIRS`, so it travels with save-as, copy and snapshots.
app.include_router(
    reports.router, prefix="/api/projects", tags=["reports"],
    dependencies=_projects_router_guard,
)
# The project flow (project-workflow B1): `/{name}/flow` and `/{name}/flow/ack`,
# the section states over the existing checks. Same guard; before the catch-all.
app.include_router(
    flow.router, prefix="/api/projects", tags=["flow"],
    dependencies=_projects_router_guard,
)
# The DC study chain (DC chain 01): `/{name}/study-chain`, the stage records
# and their freshness, read only. Same guard; before the catch-all.
app.include_router(
    study_chain.router, prefix="/api/projects", tags=["study-chain"],
    dependencies=_projects_router_guard,
)
# The integrated design (P0): `/{name}/integrated-design`, the stored result in
# words, read only. Same guard; before the catch-all.
app.include_router(
    integrated_design.router, prefix="/api/projects", tags=["integrated-design"],
    dependencies=_projects_router_guard,
)
# Time-base fidelity (DC chain 12): `/{name}/time-base-fidelity`, read only.
# Same guard; before the catch-all.
app.include_router(
    time_base_fidelity.router, prefix="/api/projects", tags=["time-base-fidelity"],
    dependencies=_projects_router_guard,
)
# Report generation (WP3): `/{name}/reports/generate…` and the per-section
# regenerate — the LLM job over the same evidence, same guard, same lock check.
app.include_router(
    report_jobs.router, prefix="/api/projects", tags=["reports"],
    dependencies=_projects_router_guard,
)
# Charts saved from Results for the report (ui-modern 02 slice 7a): same guard and
# ProjectAccessDep as the reports; the writes are lock-checked and human-only.
app.include_router(
    report_charts.router, prefix="/api/projects", tags=["reports"],
    dependencies=_projects_router_guard,
)
# The renewable profile generator (profile_gen Tasks 6–7). Global
# presets/estimate at /api/profiles (no project path → no guard); the
# project-scoped generate/pending/apply carry ProjectAccessDep and the
# projects-root file guard like every sibling. Registered BEFORE
# projects.router so its `/{name}/profiles/...` paths beat the catch-all.
app.include_router(profiles.router, prefix="/api/profiles", tags=["profiles"])
app.include_router(
    profiles.project_router, prefix="/api/projects", tags=["profiles"],
    dependencies=_projects_router_guard,
)
# Decision studies (guided investment study MVP-1, S1). Path-scoped under the
# project so `ProjectAccessDep` authorises `{name}` from the PATH and a study id
# resolves only inside that project's `studies/` directory (review v1 B7).
# Registered before projects.router like the worksheet; exempt from the
# solver-in-flight gate by `_SOLVER_BLOCKING_EXEMPT_PATTERNS`, in neither prefix
# list (review v2 BC-3). In auth mode every route refuses until OPEN-ITEMS 1
# closes (BC-6); the refusal is the router's own dependency.
app.include_router(
    studies.router, prefix="/api/projects/{name}/studies",
    tags=["decision-studies"], dependencies=_projects_router_guard,
)
# The grid-extension break-even read (homer-parity 03d): its own router module,
# same prefix and guard as the studies; writes nothing.
app.include_router(
    grid_extension.router, prefix="/api/projects/{name}/studies",
    tags=["decision-studies"], dependencies=_projects_router_guard,
)
# The Site 3D native scene (SC-01a): the site anchor and a Site's scene,
# adoption and proposals. Same guard; before the `/{name}` catch-all.
app.include_router(
    site_scene.router, prefix="/api/projects", tags=["site-scene"],
    dependencies=_projects_router_guard,
)
app.include_router(
    projects.router, prefix="/api/projects", tags=["projects"],
    dependencies=_projects_router_guard,
)
app.include_router(snapshots.router, prefix="/api/projects", tags=["snapshots"])
# The planning → dynamics pipeline (gridspine). Its own prefix rather than
# /api/projects: the resource is a STUDY's stages, snapshots and handoff
# bundles, not the project's network, and every handler is a thin wrapper over
# services/gridspine_service.py — the same functions the copilot's tools call.
app.include_router(gridspine.router, prefix="/api/gridspine", tags=["gridspine"])
# The campus electrical study of a hub project (gridspine campus engine, plan
# C6): its own prefix, like gridspine's, for the same reason.
app.include_router(campus_electrical.router, prefix="/api/campus-electrical", tags=["campus-electrical"])
# The grid-compliance workflow (GC-09): TRGC deliverable tracker, data list,
# TSO revision log and report pack.
app.include_router(grid_compliance.router, prefix="/api/grid-compliance", tags=["grid-compliance"])
# Chatbot file uploads (Phase A) — per-project file storage at
# `projects/<name>/uploads/`. Mounted under the same /api/projects prefix
# so its routes (`/{name}/uploads`, `/{name}/uploads/{file_id}/...`) follow
# the existing project-scoped URL pattern. Phase B adds chat tools that
# consume these uploads; Phase C wires them into the Anthropic multimodal API.
app.include_router(uploads.router, prefix="/api/projects", tags=["uploads"])
# Model files (PSS/E, DGS, PLEXOS) into a new project (project-io 04): outside /api/io,
# since it never touches the open network.
app.include_router(model_import.router, prefix="/api/model-import", tags=["io"])
# Chatbot integration v6 (Phase 2 stub — no Anthropic SDK yet). SSE stream +
# confirmation card lifecycle + abort endpoint. The router is mounted under
# /api/chat; Phase 3 wires the real LLM call without changing route shapes.
app.include_router(assistant_activity.router, prefix="/api/chat", tags=["chat"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
# Local MCP exposure (chat harness issue 11): 404 unless local mode is on.
app.include_router(mcp.router, prefix="/api", tags=["mcp"])
app.include_router(dictation.router, prefix="/api/dictation", tags=["dictation"])
app.include_router(
    durable_conversation.router,
    prefix="/api/durable-conversations",
    tags=["durable-conversations"],
)
# In-app guides (P21): static tour / field-help catalogue, read-only.
app.include_router(guides.router, prefix="/api/guides", tags=["guides"])
# Address lookup for the map's click-to-place mode (visual layers plan 2,
# M3): a proxy over `PYPSAGUI_GEOCODER_URL`, 503 until it is set.
app.include_router(geocode.router, prefix="/api/geocode", tags=["geocode"])
# Desktop-only. Every route 404s in web mode; see routers/local_settings.py.
app.include_router(
    local_settings.router, prefix="/api/local-settings", tags=["local-settings"],
)
# Assistant memory (plan §4): the Memory page's API. Not a project route;
# every item is checked against its owner scope in services/memory_store.py.
app.include_router(memory.router, prefix="/api/memory", tags=["memory"])
app.include_router(memory_dream.router, prefix="/api/memory", tags=["memory"])


def _speech_boot_sweep() -> None:
    """LC-07: settle speech sessions a previous process left holding budget.

    Live-voice 01: install the LiveKit transport from the environment first, so
    the sweep can also delete the rooms it settles. Nothing runs with speech off.
    """
    from services import live_speech
    if not live_speech.enabled():
        return
    try:
        from harness.providers import hosted_speech

        live_speech.configure_transport(hosted_speech.transport_from_env())
    except Exception as exc:  # noqa: BLE001 — speech stays off; the app boots
        logger.warning("speech transport not configured: %s", type(exc).__name__)
    live_speech.start_boot_sweep()


def _chatbot_startup_check() -> None:
    """
    Soft probe — log whether ANTHROPIC_API_KEY is set so operators see a
    clear message at startup. NEVER fail boot for a missing key; the
    chatbot panel renders disabled on the frontend if the key is absent
    (chat_health() reports `anthropic_api_key_present`).
    """
    import logging
    log = logging.getLogger("pypsa_gui.chat")
    if os.environ.get("ANTHROPIC_API_KEY"):
        log.info("chatbot: ANTHROPIC_API_KEY present — chat panel enabled.")
    else:
        log.warning(
            "chatbot: ANTHROPIC_API_KEY not set. The chat panel will render "
            "disabled until the env var is configured. Set it in the "
            "backend process environment to enable the assistant.",
        )


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "pypsa_version": pypsa.__version__,
        # True for the web deployment, False for the desktop build. This field
        # is the SPA's boot contract — `AuthModeProvider` overwrites its
        # compile-time flag from it, and spa.html's pre-React gate skips
        # /api/auth/me when it is false — so flipping it is what turns the login
        # gate off locally. Remove it only together with the frontend read: an
        # older cached bundle reading a missing field falls back to "auth off"
        # and would render the web workbench with no login gate.
        "auth_enabled": not local_mode.is_local_mode(),
    }


# ── Static SPA (must be LAST) ────────────────────────────────────────────────
# FastAPI matches in registration order, and `health` above is declared AFTER
# the routers — so this has to come after BOTH or the catch-all swallows
# /api/health, which breaks spa.html's boot gate and AuthModeProvider.
#
# Mounted at the document root because every asset reference in dist/ is
# root-absolute (/assets/…, /brand.css); a sub-path mount 404s every asset.
def _dist() -> Path:
    # Read per call, not captured at import: tests point FRONTEND_DIST at a
    # tmpdir, and a frozen app points it at its bundled copy.
    return Path(get_settings().frontend_dist)


class _DistAssets(StaticFiles):
    """
    StaticFiles whose directory is resolved per request.

    The stock class captures `directory` at construction. That is wrong here in
    both directions: `frontend_dist` already points at a real tree when this
    module is imported, so a captured directory would ignore any later
    FRONTEND_DIST (tests, and a frozen app that sets it from the bundle path);
    and a checkout with no `dist/` yet must not fail at import.

    It stays a Mount rather than folding into the catch-all below because
    Starlette Mounts do NOT run app-level dependencies, and this app applies
    `Depends(bind_active_project)` to every APIRoute. Serving assets through the
    catch-all would cost a session lookup plus a project resolve for every
    JS/CSS/image on a cold SPA load.

    `lookup_path` is the right seam: it keeps Starlette's own containment check,
    which is what refuses `..` traversal out of the asset directory.
    """

    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        self.all_directories = [_dist() / "assets"]
        return super().lookup_path(path)

    async def get_response(self, path: str, scope: Scope) -> Response:
        """
        The `.gz` file the build wrote beside the asset when the client takes
        gzip, else the asset itself.

        A range request is answered from the same file a full request would be:
        the two have different ETags, and a client resuming a compressed
        download needs compressed bytes. `Vary` goes on both.
        """
        if path.endswith(".gz"):
            # Only reachable as an encoding of the asset, never as a file.
            raise HTTPException(status_code=404)
        response = None
        if static_gate.accepts_gzip(", ".join(Headers(scope=scope).getlist("accept-encoding"))):
            try:
                # Content-Type comes out as the asset's own: `guess_type` reads
                # `spa.js.gz` as JavaScript, gzip-encoded.
                response = await super().get_response(f"{path}.gz", scope)
            except StarletteHTTPException:
                pass  # no `.gz`; the plain lookup below raises any real error
            else:
                if response.status_code != 304:
                    response.headers["Content-Encoding"] = "gzip"
        if response is None:
            response = await super().get_response(path, scope)
        response.headers["Vary"] = "Accept-Encoding"
        return response

    def file_response(
        self, full_path: str | Path, stat_result: os.stat_result, scope: Scope, status_code: int = 200
    ) -> Response:
        # Set here because this is the stat the response's length comes from.
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["Cache-Control"] = static_gate.asset_cache_control(
            str(full_path).removesuffix(".gz"), age=time.time() - stat_result.st_mtime
        )
        return response


def _entry_under(root: Path, relative: str) -> Path | None:
    """
    The file `relative` names under `root`, walked one segment at a time and
    matched against the entries that are actually there — or None.

    WHY NOT `(root / relative).resolve()` plus `is_relative_to`. That is what
    this replaces and it was correct, but the path it produced was BUILT from
    the request, so its safety rested on the containment check being right, and
    CodeQL's `py/path-injection` — which does not model `is_relative_to` as a
    barrier — reported the value tainted all the way to `FileResponse`.

    Every component here comes out of `iterdir()`, so the result is a file that
    demonstrably already exists under `root`. Traversal is not rejected; it is
    unrepresentable: `iterdir()` never yields an entry named `.` or `..`, and a
    segment naming neither an existing child nor a file is a miss. Same idiom
    as `routers/snapshots._existing_snapshot_dir` and
    `gridspine_service._authorized_dispatch_dir`.

    The per-segment `iterdir()` is affordable HERE specifically: `/assets/*` —
    the hashed bundles, and the bulk of static traffic — is served by the
    `_DistAssets` mount above, so this path handles only the shallow root files
    (`favicon.ico`, `manifest.json`, and friends).

    SYMLINKS NEED THE CONTAINMENT CHECK BACK, and this is the one place it is
    load-bearing rather than decorative. An earlier version of this function
    dropped it, reasoning that a traversing segment "never matches an entry
    name in the first place". That is true of `..`; it is FALSE of a symlink.
    `iterdir()` yields a symlink as an ordinary child, so it matches by name,
    and `is_file()` follows it — so `dist/escape.css -> /etc/passwd` was
    matched, opened and served, where the code this replaced resolved it,
    failed `is_relative_to`, and 404'd. A regression, shipped, and caught by an
    independent review rather than by the tests here.

    So the walk establishes "every segment names a real entry", and the resolve
    below establishes "and the thing it finally names is still inside `dist`".
    Both are needed; neither subsumes the other. A symlink pointing WITHIN
    `dist` still resolves and is still served, which is what the old code did
    too.

    This does not reintroduce the `py/path-injection` flow. The value being
    checked comes from `iterdir()`, not from the request — the containment test
    is confirming a property of a path this function built, not laundering a
    tainted one.
    """
    current = root
    segments = [seg for seg in relative.split("/") if seg]
    if not segments:
        return None
    for segment in segments:
        try:
            match = next(
                (child for child in current.iterdir() if child.name == segment),
                None,
            )
        except OSError:
            # `current` is a file, or unreadable: either way the remaining
            # segments name nothing.
            return None
        if match is None:
            return None
        current = match
    try:
        resolved = current.resolve()
        if not resolved.is_relative_to(root.resolve()):
            return None          # a symlink out of the tree
    except (OSError, ValueError):
        return None
    return resolved if resolved.is_file() else None


_dist_assets = _DistAssets(check_dir=False)
app.mount("/assets", _dist_assets, name="assets")


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def serve_spa(full_path: str, request: Request):
    dist = _dist()
    if not dist.is_dir():
        raise HTTPException(status_code=503, detail="Frontend not built. Run `npm run build`.")

    path = "/" + full_path
    if static_gate.is_static_asset(path):
        candidate = _entry_under(dist, full_path)
        if candidate is None:
            raise HTTPException(status_code=404, detail="Not found")
        # These names carry no hash, so without a header a browser may keep the
        # previous version's brand.css and pair it with this version's app. The
        # assets app's `file_response` is used for its 304 answers.
        response = _dist_assets.file_response(candidate, candidate.stat(), request.scope)
        response.headers["Cache-Control"] = static_gate.unhashed_cache_control(path)
        return response

    # NOT request.state.auth_user: the auth middleware only sets it for /api/*
    # paths, so for an HTML route it is always None and every authenticated deep
    # link would fall through to the login document.
    authed = local_mode.is_local_mode()
    if not authed:
        try:
            with db_session_module.SessionLocal() as db:
                authed = resolve_request_user(request, db) is not None
        except Exception:  # noqa: BLE001 — a DB outage must still serve the shell
            authed = False

    kind, target = static_gate.decide_route(
        path, local_mode=local_mode.is_local_mode(), authed=authed
    )
    if kind == "redirect":
        return RedirectResponse(url=target, status_code=302)
    # The page names the hashed files, so a kept copy would ask for the previous
    # version's (why not `no-cache`: `static_gate.unhashed_cache_control`).
    return FileResponse(dist / target, headers={"Cache-Control": static_gate.NO_STORE})
