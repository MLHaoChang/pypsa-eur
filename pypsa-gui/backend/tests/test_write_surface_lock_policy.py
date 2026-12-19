"""
Every write path into the app makes an EXPLICIT edit-lock decision.

OPEN-ITEMS item 6. The edit lock ("may this caller write this project while
someone else is editing it") is enforced in three places, each a list someone
has to remember to extend:

  * `main._FOREIGN_LOCK_GATE_PREFIXES`: HTTP middleware, by path prefix.
  * in-handler `_check_project_lock` / `_enforce_project_lock`, for the
    `/api/projects/*` family, which the middleware deliberately does not gate.
  * `chat_tools._lock_gated_tool_names()`: the chat seam, derived from tool
    routes plus the hand list `_LOCK_GATE_SERVICE_CALL_MUTATORS`.

Each of those denies by omission. A new route or tool that no list mentions
is ungated, and nothing fails. That has now happened at least five times in
the handler family alone: `uploads` twice, `worksheet` and `stress_scenarios`
(`68e5f62`), `asset_health` (OPEN-ITEMS item 16, ungated for 20 days). On the
chat seam it happened again: seven tools write the upload store with no check
(item 17, found while writing this file), excluded by a docstring
justification that went stale when the HTTP upload routes gained their check.

This file turns "nobody remembered" into a failing test. Every write route
and every non-read chat tool must land in exactly one of:

  1. GATED: middleware prefix (HTTP), or the seam's own gated set (tools).
  2. HOLDER-CHECKED: the handler reaches a lock-check primitive, VERIFIED by
     following its calls (across modules, bounded) rather than taken on trust.
     A route here needs no table entry. That is the default this file wants
     to make cheap.
  3. A written POLICY entry: a category and a reason a reviewer can disagree
     with. "Not project data" is a decision, and here it is written down.
  4. KNOWN_GAPS: a real, recorded defect, pointing at its OPEN-ITEMS entry.
     A ratchet: when the gap is fixed this file fails until the entry is
     deleted, so the list can only shrink.

Why not scan handler source for the check? It was tried while writing this
file, and on this tree it reported 60 write routes as uncovered when the true
number of real gaps there was 0. It missed every check made through a helper,
including all nine report routes (`_check_lock`) and delete/rename
(`_delete_project_db` → `_enforce_project_lock`). A test that cries wolf gets
an allowlist bolted on and then means nothing. Calls are followed instead.

Why not `app.routes`? The routers are mounted lazily; `app.routes` yields 31
entries for 321 operations (the 2026-09-12 audit hit the same trap).
`effective_route_contexts()` reaches the handlers, and
`test_the_route_enumeration_is_complete` holds it to OpenAPI, so this file
cannot pass by silently enumerating nothing.

Out of scope here: the ACL ("may this caller SEE this project"). Item 6
recorded `ProjectAccessDep` adoption as "6 of 23 routers", but that figure
missed `ProjectDep` (`resolve_project_context`), a second dependency on the
same `project_registry.resolve_project`. The five large routers act on the
session's ACTIVE project, which no path-param dependency can resolve; their
ACL is established at activate. See the item-6 plan.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import re
import textwrap
from functools import lru_cache
from pathlib import Path

import pytest

import main
from smoke.json_fragments import extend, named_with_file, route_key

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_LOCK_PRIMITIVES = frozenset({"_check_project_lock", "_enforce_project_lock"})
# The same two primitives reached as `projects.<name>` (a function-local
# `from routers import projects`), as `run_sensitivity_sweep` does.
_LOCK_ATTR_PRIMITIVES = frozenset(
    {
        "project_locks.get_lock",
        "projects._check_project_lock",
        "projects._enforce_project_lock",
    }
)
_OUR_MODULES = ("routers.", "services.", "harness.")
# Any canonical uuid: `_foreign_lock_gate_exempt` matches REAL request paths,
# and its job-scoped patterns are anchored to the dashed-uuid shape.
_SAMPLE_UUID = "123e4567-e89b-12d3-a456-426614174000"

# ── categories ──────────────────────────────────────────────────────────────
LOCK_PROTOCOL = "lock-protocol"
CREATES_PROJECT = "creates-project"
STOPS_WORK = "stops-work"
NOT_PROJECT_DATA = "not-project-data"
CHAT_SESSION = "chat-session"
STUDY_NOT_LOCK_COORDINATED = "study-not-lock-coordinated"
IN_MEMORY_BOOKKEEPING = "in-memory-bookkeeping"
CATEGORIES = frozenset(
    {
        LOCK_PROTOCOL,
        CREATES_PROJECT,
        STOPS_WORK,
        NOT_PROJECT_DATA,
        CHAT_SESSION,
        STUDY_NOT_LOCK_COORDINATED,
        IN_MEMORY_BOOKKEEPING,
    }
)

_R_LOCK_PROTOCOL = (
    "the lock protocol itself. Acquire/heartbeat/release refuse a foreign "
    "holder by their own semantics, and activate MUST stay open to a "
    "non-holder: it is how a user views a project someone else is editing, or "
    "leaves one. Gating it would trap them (the middleware exempts the "
    "`/activate` suffix for the same reason)."
)
_R_CREATES = (
    "makes a NEW project (or registers an unregistered one); no lock row can "
    "exist for it yet, so there is no holder to respect. Verified for "
    "`create_scenario`: it reads the base dir and writes only the child dir."
)
_R_IDENTITY = "identity/session, not project data: no project is resolved at all."
_R_ADMIN = (
    "instance administration (super-admin, `_require_admin_actor`, refused "
    "in local mode); acts on orgs/users/mail, not on a project's stored data."
)
_R_LIBRARY = (
    "the org-level Library, not a project: series/items are referenced by "
    "projects via pinned (id, version, hash) in `library_refs.json`, never "
    "written into them by these routes."
)
_R_CHANGELOG = (
    "the org's audit trail, not a project; scoped per org (OPEN-ITEMS item 4, "
    "`tests/test_changelog_scoping.py`)."
)
_R_STOP = (
    "only STOPS work already running; it writes nothing to the project. Gating "
    "it would trap a running job under a lock taken afterwards: the same "
    "reason the middleware exempts every study and queue abort."
)
_R_LLM_SETTINGS = (
    "LLM provider settings: instance/user scope, `_require_super_admin`-gated "
    "where they are instance-wide. Not project data."
)
_R_MCP_SETTINGS = (
    "the install's MCP server list and its keys (`<app data>/mcp-servers.json`, "
    "`user.env`; chat harness issue 19), `_require_super_admin`-gated. The test "
    "route only connects and lists tools. Not project data."
)
_R_SKILL_REGISTRY = (
    "re-reads the assistant's skill files from the package and the install's "
    "`<app data>/skills/` into the in-process registry (chat harness issue 14). "
    "Writes nothing to disk and touches no project. Not project data."
)
_R_MEMORY = (
    "assistant memory (`services/memory_store.py`): app-database rows owned by a user or "
    "an org, never a project's files; no project holder applies."
)
_R_LOCAL = (
    "desktop-only (`reject_unless_local_mode` on the router); one identity, no holder."
)
_R_MCP = (
    "local MCP exposure (issue 11): acts on the caller's own `mcp-` chat "
    "session, local mode and a per-launch token only. Every tool a call runs "
    "goes through `harness.loop.dispatch_tool_call`, lock-checked at the chat "
    "seam per tool, like a turn's."
)
_R_CHAT_OWNED = (
    "acts on a chat SESSION, authorized by its owner (`session_owner_allows`, "
    "OPEN-ITEMS item 3). Any tool a turn runs is lock-checked at the chat seam, "
    "per tool; that is the second half of this file."
)
_R_RUN_STOP = (
    "the plan card's Pause or Stop on the caller's own harness run (study "
    "harness issue 08): the runner stops at its next tick and the run's live "
    "card is dropped. Writes only the run's own status (`cancel_task` for "
    "Stop), no project data, and stays open under another user's edit lock "
    "for the reason every abort does (`_R_STOP`)."
)
_R_RUN_CLICK = (
    "the plan card's Present or Resume on the caller's own harness run, its "
    "cards decided on the run's own chat session `run:<task_id>` (study "
    "harness issue 08). Lock-checked at the click: `run_monitor._recheck` "
    "refuses `project_locked` through `assistant_tasks._may_write` "
    "(`_check_project_lock`), behind the `_run_call` lambda the call-follower "
    "does not follow; each step the run then dispatches is checked again by "
    "`Runner.recheck`."
)
_R_RUN_RESEARCH = (
    "the research card's Confirm or Reject of one source row on the caller's own "
    "harness run (study harness issue 09). Writes the run record only; "
    "lock-checked at the click (`research.decide` refuses `project_locked` "
    "through `assistant_tasks._may_write`), and the value is then written only "
    "by run steps, each on its own card and checked again by `Runner.recheck`."
)
_R_CHAT_HISTORY = (
    "chat history is per-project and DOES travel into snapshots "
    "(`routers/snapshots.py`) and moves on Save-As, but it is not edit-lock "
    "coordinated on any surface: a non-holder chatting on a project they may "
    "view appends to it by design. OPEN QUESTION, not settled here: whether "
    "import/clear by a non-holder should be refused (see the item-6 plan)."
)
_R_STUDY = (
    "a planning_dynamics study: the UI opens one WITHOUT activate and without "
    "acquiring the edit lock (`frontend/src/utils/projectActions.ts`), so no "
    "holder exists to respect. Concurrent edits during a run are refused by "
    "`_refuse_while_active`; every one of these refuses a non-study project "
    "(`require_planning`). Whether studies should join the lock is an open "
    "product question, not a gap in a control that exists."
)
_R_SCENE_EXPORT = (
    'SC-04 "Export for Blender": a POST only because the body names the format and media policy. '
    "It READS one scene generation behind `ProjectAccessDep` and returns the zip; it persists nothing "
    "(test_site_scene_export asserts the project tree is unchanged), so viewers may call it and no lock applies."
)
_R_READ_ONLY_PREVIEW = (
    "a POST only to carry a body: it computes and returns, and writes nothing. "
    "`studies.preview_intake` reads the PATH project's uploads behind "
    "`ProjectAccessDep`, builds a throwaway site network (never the live one) "
    "and prices its baseline bill."
)
_R_INTENT_COMPARISON = (
    "starts a background comparison that READS the path project's saved network behind `ProjectAccessDep`, "
    "solves on private copies and keeps its rows in memory per project; it writes no network input, result "
    "or config of the project."
)
_R_NO_PROJECT = (
    "transcribes the caller's audio and returns the text; it resolves no "
    "project and stores nothing."
)
_R_ASSURANCE = (
    "settles the CALLER's own assurance record, stored per user under "
    "`app_data_dir()/assistant_assurance/<owner>/`, not in a project dir. It "
    "only READS the live network's input fingerprint to do so (`harness/"
    "effects.reconcile`, `harness/navigation.acknowledge`); no project input "
    "changes."
)
_R_DURABLE_THREAD = (
    "a durable conversation thread: an owner-scoped record under the project "
    "dir (`durable_conversations/`), reached through `resolve_project` and "
    "refused to anyone but its owner. Create/checkpoint/resume/rebind move "
    "chat-episode state and bridge credentials, never network inputs, results "
    "or config, so a non-holder's thread changes nothing the holder sees."
)
_R_SPEECH_SESSION = (
    "the speech session on a durable conversation thread (LC-07): the same "
    "owner-scoped record, read through the same owner/project/replica checks. "
    "Start/end/segment/usage move media-session state, speech tickets and "
    "parent budget charges, never network inputs, results or config; a "
    "recognised final only becomes a turn through the ordinary chat stream."
)
_R_EXPERIMENT_PLAN = (
    "records an experiment PLAN, owner-scoped, under the project dir "
    "(`experiments/`) and read back only by its owner. It executes nothing "
    "(#127: 'without hidden execution') and changes no network input, result "
    "or config."
)

# HTTP write routes the middleware does not gate and whose handler does not
# reach a lock check. Each one is a DECISION; the key is (METHOD, path template).
ROUTE_POLICY: dict[tuple[str, str], tuple[str, str]] = {
    # lock protocol
    ("POST", "/api/projects/{project_id}/activate"): (LOCK_PROTOCOL, _R_LOCK_PROTOCOL),
    ("POST", "/api/projects/{project_id}/lock"): (LOCK_PROTOCOL, _R_LOCK_PROTOCOL),
    ("POST", "/api/projects/{project_id}/lock/heartbeat"): (
        LOCK_PROTOCOL,
        _R_LOCK_PROTOCOL,
    ),
    ("DELETE", "/api/projects/{project_id}/lock"): (LOCK_PROTOCOL, _R_LOCK_PROTOCOL),
    # new projects
    ("POST", "/api/projects/import-folder"): (CREATES_PROJECT, _R_CREATES),
    ("POST", "/api/projects/unclaimed/{legacy_name}/import"): (
        CREATES_PROJECT,
        _R_CREATES,
    ),
    ("POST", "/api/projects/import_bundle"): (CREATES_PROJECT, _R_CREATES),
    ("POST", "/api/projects/from_template/{template_id}"): (
        CREATES_PROJECT,
        _R_CREATES,
    ),
    ("POST", "/api/projects/{base}/scenarios"): (CREATES_PROJECT, _R_CREATES),
    ("POST", "/api/admin/legacy-projects/{legacy_name}/claim"): (
        CREATES_PROJECT,
        _R_CREATES,
    ),
    ("POST", "/api/gridspine/projects"): (CREATES_PROJECT, _R_CREATES),
    # stops work
    ("POST", "/api/projects/{name}/reports/generate/abort"): (STOPS_WORK, _R_STOP),
    # not project data
    ("POST", "/api/auth/login"): (NOT_PROJECT_DATA, _R_IDENTITY),
    ("POST", "/api/auth/logout"): (NOT_PROJECT_DATA, _R_IDENTITY),
    ("POST", "/api/auth/forgot-password"): (NOT_PROJECT_DATA, _R_IDENTITY),
    ("POST", "/api/auth/set-password"): (NOT_PROJECT_DATA, _R_IDENTITY),
    ("POST", "/api/auth/reset-password"): (NOT_PROJECT_DATA, _R_IDENTITY),
    ("POST", "/api/admin/organizations"): (NOT_PROJECT_DATA, _R_ADMIN),
    ("POST", "/api/admin/users"): (NOT_PROJECT_DATA, _R_ADMIN),
    ("POST", "/api/admin/users/{user_id}/resend-set-password"): (
        NOT_PROJECT_DATA,
        _R_ADMIN,
    ),
    ("POST", "/api/admin/email/test"): (NOT_PROJECT_DATA, _R_ADMIN),
    ("POST", "/api/library/series"): (NOT_PROJECT_DATA, _R_LIBRARY),
    ("POST", "/api/library/series/upload"): (NOT_PROJECT_DATA, _R_LIBRARY),
    ("POST", "/api/library/meter_data"): (NOT_PROJECT_DATA, _R_LIBRARY),
    ("PUT", "/api/library/items/{kind}/{name}"): (NOT_PROJECT_DATA, _R_LIBRARY),
    ("POST", "/api/library/items/tariff/import_urdb"): (NOT_PROJECT_DATA, _R_LIBRARY),
    ("DELETE", "/api/changelog/"): (NOT_PROJECT_DATA, _R_CHANGELOG),
    ("PUT", "/api/chat/settings/api-key"): (NOT_PROJECT_DATA, _R_LLM_SETTINGS),
    ("PUT", "/api/chat/restrictions"): (
        NOT_PROJECT_DATA,
        "Changes only the authenticated user's personal restriction row for the current authorized project. "
        "It changes no shared project inputs, results or configuration and must remain usable while another "
        "member holds the edit lock. Native handlers retain their own edit-lock and ACL checks.",
    ),
    ("DELETE", "/api/chat/settings/api-key"): (NOT_PROJECT_DATA, _R_LLM_SETTINGS),
    ("PUT", "/api/chat/settings/llm/profiles/{profile_id}"): (
        NOT_PROJECT_DATA,
        _R_LLM_SETTINGS,
    ),
    ("DELETE", "/api/chat/settings/llm/profiles/{profile_id}"): (
        NOT_PROJECT_DATA,
        _R_LLM_SETTINGS,
    ),
    ("PUT", "/api/chat/settings/llm/profiles/{profile_id}/key"): (
        NOT_PROJECT_DATA,
        _R_LLM_SETTINGS,
    ),
    ("DELETE", "/api/chat/settings/llm/profiles/{profile_id}/key"): (
        NOT_PROJECT_DATA,
        _R_LLM_SETTINGS,
    ),
    ("POST", "/api/chat/settings/llm/active"): (NOT_PROJECT_DATA, _R_LLM_SETTINGS),
    ("POST", "/api/chat/settings/llm/roles"): (NOT_PROJECT_DATA, _R_LLM_SETTINGS),
    ("POST", "/api/chat/settings/llm/profiles/{profile_id}/test"): (
        NOT_PROJECT_DATA,
        _R_LLM_SETTINGS,
    ),
    ("PUT", "/api/chat/settings/mcp/servers/{server_id}"): (
        NOT_PROJECT_DATA,
        _R_MCP_SETTINGS,
    ),
    ("DELETE", "/api/chat/settings/mcp/servers/{server_id}"): (
        NOT_PROJECT_DATA,
        _R_MCP_SETTINGS,
    ),
    ("POST", "/api/chat/settings/mcp/servers/{server_id}/test"): (
        NOT_PROJECT_DATA,
        _R_MCP_SETTINGS,
    ),
    ("PUT", "/api/chat/settings/mcp/servers/{server_id}/keys/{key_name}"): (
        NOT_PROJECT_DATA,
        _R_MCP_SETTINGS,
    ),
    ("DELETE", "/api/chat/settings/mcp/servers/{server_id}/keys/{key_name}"): (
        NOT_PROJECT_DATA,
        _R_MCP_SETTINGS,
    ),
    ("PUT", "/api/local-settings/anthropic-key"): (NOT_PROJECT_DATA, _R_LOCAL),
    ("POST", "/api/memory/items"): (NOT_PROJECT_DATA, _R_MEMORY),
    ("POST", "/api/memory/dismissals"): (NOT_PROJECT_DATA, _R_MEMORY),
    ("POST", "/api/memory/dream"): (
        NOT_PROJECT_DATA,
        _R_MEMORY + " It queues a dream job row; "
        "the worker reads chats and runs and writes only proposed memory rows.",
    ),
    ("PUT", "/api/memory/dream/settings"): (
        NOT_PROJECT_DATA,
        _R_MEMORY + " It writes the caller's own automatic-review opt-in row.",
    ),
    ("PATCH", "/api/memory/items/{item_id}"): (NOT_PROJECT_DATA, _R_MEMORY),
    ("POST", "/api/memory/items/{item_id}/{action}"): (NOT_PROJECT_DATA, _R_MEMORY),
    ("POST", "/api/memory/parameters"): (
        NOT_PROJECT_DATA,
        _R_MEMORY + " Save for reuse reads "
        "the ACTIVE project's field and writes only a memory row.",
    ),
    ("POST", "/api/memory/suggestions/{item_id}/preview"): (
        NOT_PROJECT_DATA,
        "a POST only to carry a body (the target asset and item version): it plans the saved "
        "value on the ACTIVE project's network, builds the edit card on a copy, and writes "
        "nothing. The write is `/api/network/memory_parameter/apply`, behind the foreign-lock gate.",
    ),
    ("POST", "/api/local-settings/reveal-log"): (NOT_PROJECT_DATA, _R_LOCAL),
    ("POST", "/api/dictation/transcribe"): (NOT_PROJECT_DATA, _R_NO_PROJECT),
    ("POST", "/api/projects/{name}/intent-comparison"): (
        NOT_PROJECT_DATA,
        _R_INTENT_COMPARISON,
    ),
    ("POST", "/api/projects/{name}/intent-comparison/abort"): (STOPS_WORK, _R_STOP),
    ("POST", "/api/projects/{name}/studies/preview"): (
        NOT_PROJECT_DATA,
        _R_READ_ONLY_PREVIEW,
    ),
    ("POST", "/api/projects/{name}/sites/{site_id}/scene/exports"): (
        NOT_PROJECT_DATA,
        _R_SCENE_EXPORT,
    ),
    ("POST", "/api/profiles/estimate"): (
        NOT_PROJECT_DATA,
        "a POST only to carry a body: it generates a SYNTHETIC preview series "
        "in memory and returns it downsampled, writes nothing, resolves no "
        "project — the same shape as studies/preview, without even the path "
        "project.",
    ),
    ("POST", "/api/equipment_table/preview"): (
        NOT_PROJECT_DATA,
        "a POST only to carry a body (the column mapping): it reads an upload of "
        "the ACTIVE project and plans the mapping on a copy of the network, "
        "returns the edit card, and writes nothing. The write is "
        "`/api/network/equipment_table/apply`, behind the foreign-lock gate.",
    ),
    ("POST", "/api/library_reference/preview"): (
        NOT_PROJECT_DATA,
        "a POST only to carry a body (the asset, the reference and the confirmations): "
        "it plans the reference on the ACTIVE project's network, builds the edit card "
        "on a copy, and writes nothing. The write is `/api/network/library_reference/apply`, "
        "behind the foreign-lock gate.",
    ),
    ("POST", "/api/projects/{name}/studies/{study_id}/grid-extension-break-even"): (
        NOT_PROJECT_DATA,
        "a POST only to carry a body (the grid-side cost and basis): it reads the study "
        "and its stored supply-architecture table through the path project's ACL, "
        "derives a number, and writes nothing (homer-parity 03d).",
    ),
    ("POST", "/api/spectrum/trace"): (
        NOT_PROJECT_DATA,
        "a POST only to carry the upload (a power trace): it reads the trace in memory, "
        "never stores it, and returns its spectrum and a dry-run smoothing-tier split of "
        "the ACTIVE project's network; it writes nothing. The write is "
        "`/api/network/spectrum/tier_split`, behind the foreign-lock gate.",
    ),
    ("POST", "/api/document_values/preview"): (
        NOT_PROJECT_DATA,
        "a POST only to carry a body (the citations): it reads a PDF upload of the "
        "ACTIVE project in a child process, checks each quote on a copy of the "
        "network, returns the edit card, and writes nothing. The write is "
        "`/api/network/document_values/apply`, behind the foreign-lock gate.",
    ),
    ("POST", "/api/document_values/commercial/preview"): (
        NOT_PROJECT_DATA,
        "a POST only to carry a body (the citations): it reads a PDF upload of the "
        "ACTIVE project in a child process, checks each quote against the stored "
        "commercial config, returns the edit card, and writes nothing. The write is "
        "`/api/simulation/document_values/apply`, behind the foreign-lock gate as "
        "`PUT /api/simulation/solver_config` is.",
    ),
    ("POST", "/api/chat/operations/{operation_id}/reconcile"): (
        NOT_PROJECT_DATA,
        _R_ASSURANCE,
    ),
    ("POST", "/api/chat/ui-ack"): (NOT_PROJECT_DATA, _R_ASSURANCE),
    # chat session
    ("POST", "/api/chat/stream"): (CHAT_SESSION, _R_CHAT_OWNED),
    ("POST", "/api/chat/{session_id}/confirm"): (CHAT_SESSION, _R_CHAT_OWNED),
    ("POST", "/api/mcp"): (CHAT_SESSION, _R_MCP),
    ("DELETE", "/api/mcp"): (CHAT_SESSION, _R_MCP),
    ("POST", "/api/chat/{session_id}/rewind"): (CHAT_SESSION, _R_CHAT_OWNED),
    ("POST", "/api/chat/{session_id}/abort"): (CHAT_SESSION, _R_CHAT_OWNED),
    ("POST", "/api/chat/{session_id}/progress/stop"): (CHAT_SESSION, _R_CHAT_OWNED),
    ("POST", "/api/chat/{session_id}/continuations/{job_id}/dismiss"): (
        CHAT_SESSION,
        _R_CHAT_OWNED,
    ),
    ("POST", "/api/chat/{session_id}/goal"): (CHAT_SESSION, _R_CHAT_OWNED),
    ("POST", "/api/chat/runs/{task_id}/pause"): (STOPS_WORK, _R_RUN_STOP),
    ("POST", "/api/chat/runs/{task_id}/stop"): (STOPS_WORK, _R_RUN_STOP),
    ("POST", "/api/chat/runs/{task_id}/present"): (CHAT_SESSION, _R_RUN_CLICK),
    ("POST", "/api/chat/runs/{task_id}/resume"): (CHAT_SESSION, _R_RUN_CLICK),
    ("POST", "/api/chat/runs/{task_id}/research"): (CHAT_SESSION, _R_RUN_RESEARCH),
    ("POST", "/api/chat/import"): (CHAT_SESSION, _R_CHAT_HISTORY),
    ("POST", "/api/chat/skills/reload"): (NOT_PROJECT_DATA, _R_SKILL_REGISTRY),
    ("POST", "/api/durable-conversations"): (CHAT_SESSION, _R_DURABLE_THREAD),
    ("POST", "/api/durable-conversations/{thread_id}/checkpoint"): (
        CHAT_SESSION,
        _R_DURABLE_THREAD,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/resume"): (
        CHAT_SESSION,
        _R_DURABLE_THREAD,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/rebind"): (
        CHAT_SESSION,
        _R_DURABLE_THREAD,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/profile"): (
        CHAT_SESSION,
        _R_DURABLE_THREAD,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/reconcile"): (
        CHAT_SESSION,
        _R_DURABLE_THREAD,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/speech/start"): (
        CHAT_SESSION,
        _R_SPEECH_SESSION,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/speech/end"): (
        CHAT_SESSION,
        _R_SPEECH_SESSION,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/speech/segment"): (
        CHAT_SESSION,
        _R_SPEECH_SESSION,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/speech/usage"): (
        CHAT_SESSION,
        _R_SPEECH_SESSION,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/speech/output/claim"): (
        CHAT_SESSION,
        _R_SPEECH_SESSION,
    ),
    ("POST", "/api/durable-conversations/{thread_id}/speech/barge-in"): (
        CHAT_SESSION,
        _R_SPEECH_SESSION,
    ),
    # gridspine studies
    ("POST", "/api/gridspine/{name}/dispatch-source"): (
        STUDY_NOT_LOCK_COORDINATED,
        _R_STUDY,
    ),
    ("PUT", "/api/gridspine/{name}/config"): (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    ("POST", "/api/gridspine/{name}/run"): (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    ("PUT", "/api/gridspine/{name}/templates/{unit_id}/{param}"): (
        STUDY_NOT_LOCK_COORDINATED,
        _R_STUDY,
    ),
    ("POST", "/api/gridspine/{name}/readback/{hour}"): (
        STUDY_NOT_LOCK_COORDINATED,
        _R_STUDY,
    ),
    ("POST", "/api/gridspine/{name}/dispatch-source/external"): (
        STUDY_NOT_LOCK_COORDINATED,
        _R_STUDY,
    ),
    ("POST", "/api/gridspine/{name}/capacity"): (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    ("POST", "/api/gridspine/{name}/connection"): (
        STUDY_NOT_LOCK_COORDINATED,
        _R_STUDY,
    ),
}

# Non-read chat tools that are neither seam-gated nor covered through an HTTP
# write route (a tool routed to one inherits that route's decision). Mostly
# routeless (`_service_call_`), which the seam's route-derived rule cannot see.
TOOL_POLICY: dict[str, tuple[str, str]] = {
    "load_project": (LOCK_PROTOCOL, _R_LOCK_PROTOCOL),
    "propose_memory": (NOT_PROJECT_DATA, _R_MEMORY),
    "set_active_profile": (
        NOT_PROJECT_DATA,
        (
            "selects among already-configured LLM profiles; super-admin-only, "
            "matching `POST /api/chat/settings/llm/active`. Instance scope."
        ),
    ),
    "gridspine_create_study": (CREATES_PROJECT, _R_CREATES),
    "discuss_project_run": (
        CHAT_SESSION,
        (
            "binds the chat session's discussed run (and its durable thread's "
            "copy, see `_R_DURABLE_THREAD`); it never restores historical inputs "
            "onto the network and changes no project input."
        ),
    ),
    "set_requirement": (
        CHAT_SESSION,
        (
            "study harness issue 23: records a user-confirmed requirement on the chat's "
            "durable thread (see `_R_DURABLE_THREAD`); it changes no project input. Its "
            "only network write is minting the bound component's identity uid "
            "(`component_identity.uid_for`, network lock held), which no edit reads as a value."
        ),
    ),
    "start_experiment": (CHAT_SESSION, _R_EXPERIMENT_PLAN),
    "advance_experiment": (
        CHAT_SESSION,
        "arms one owned case ledger and offers an ordinary call; no case effect or execution approval",
    ),
    "refresh_experiment": (
        CHAT_SESSION,
        "checkpoints authorized job/evidence reads in the owner's ledger; no live network writes",
    ),
    "cancel_experiment": (
        CHAT_SESSION,
        "stops future owned case advancement; neither edits inputs nor aborts a job",
    ),
    "cancel_job": (STOPS_WORK, _R_STOP),
    "prepare_experiment": (
        CHAT_SESSION,
        (
            "validates an owner-scoped experiment plan on private network copies "
            "and records input/evidence fingerprints in `experiments/`. It "
            "executes no case, changes no live network or solver config, and "
            "grants no permission to dispatch a later effect."
        ),
    ),
    "gridspine_set_dispatch_source": (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    "gridspine_update_config": (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    "gridspine_run_pipeline": (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    "gridspine_edit_template_param": (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    "gridspine_export_handoff_bundle": (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    "gridspine_compute_capacity": (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
    "gridspine_assess_connection": (STUDY_NOT_LOCK_COORDINATED, _R_STUDY),
}

# Recorded, reproduced, open defects. Each MUST still be a gap. When one is
# fixed, `test_every_known_gap_is_still_a_gap` fails until its line is deleted.
KNOWN_GAPS: dict[str, str] = {}


# ── enumeration ─────────────────────────────────────────────────────────────

# A new route or tool adds its decision as a fragment instead of a row above
# (RETRO-FRAG-1): `write_surface_lock_policy.d/<branch>.json`, format in that
# folder's README. A fragment adds rows; one naming a row above fails.
POLICY_FILE = Path(__file__).with_name("write_surface_lock_policy.json")
PYTHON_TABLES = (ROUTE_POLICY, TOOL_POLICY, KNOWN_GAPS)


def _decision(_key, row) -> tuple[str, str]:
    if not (
        isinstance(row, dict)
        and set(row) == {"category", "reason"}
        and row["category"] in CATEGORIES
        and isinstance(row["reason"], str)
        and row["reason"].strip()
    ):
        raise ValueError(
            f'needs {{"category": one of {sorted(CATEGORIES)}, "reason": text}}, not {row!r}'
        )
    return row["category"], row["reason"]


def _gap(key, text):
    if not (isinstance(text, str) and text.strip()):
        raise ValueError("a known gap needs its defect as text")
    return key, text


def policy_tables(base: Path = POLICY_FILE) -> tuple[dict, dict, dict]:
    """ROUTE_POLICY, TOOL_POLICY and KNOWN_GAPS: the rows above plus the fragments'."""
    return (
        extend(
            PYTHON_TABLES[0],
            base,
            "routes",
            lambda k, v: (route_key(k), _decision(k, v)),
        ),
        extend(PYTHON_TABLES[1], base, "tools", lambda k, v: (k, _decision(k, v))),
        extend(PYTHON_TABLES[2], base, "known_gaps", _gap),
    )


ROUTE_POLICY, TOOL_POLICY, KNOWN_GAPS = policy_tables()


def _walk_routes(routes):
    from fastapi.routing import APIRoute

    for r in routes:
        if isinstance(r, APIRoute):
            yield r.path, r.methods, r.endpoint
        elif hasattr(r, "effective_route_contexts"):  # lazily-included router
            for c in r.effective_route_contexts():
                yield c.path, c.methods, c.endpoint


@lru_cache(maxsize=None)
def _write_routes() -> dict[tuple[str, str], object]:
    out: dict[tuple[str, str], object] = {}
    for path, methods, endpoint in _walk_routes(main.app.routes):
        for m in methods or ():
            if m in WRITE_METHODS:
                out[(m, path)] = endpoint
    return out


def _middleware_gated(path: str) -> bool:
    """Under a gated prefix. Exempt routes count too: the exemption list in
    `main.py` is itself an explicit, per-route, written decision."""
    return any(path.startswith(p) for p in main._FOREIGN_LOCK_GATE_PREFIXES)


def _middleware_refuses(path: str) -> bool:
    """Gated AND not exempt: the middleware itself refuses a non-holder here."""
    concrete = re.sub(r"\{[^}]+\}", _SAMPLE_UUID, path)
    return _middleware_gated(path) and not main._foreign_lock_gate_exempt(concrete)


# ── verification: does a function reach a lock check? ───────────────────────


def _function_ast(fn):
    return ast.parse(textwrap.dedent(inspect.getsource(fn))).body[0]


def _local_imports(node) -> dict[str, tuple[str, str]]:
    out = {}
    for n in ast.walk(node):
        if isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                out[a.asname or a.name] = (n.module, a.name)
    return out


def _resolve(name, fn, local):
    if name in local:
        mod, attr = local[name]
        try:
            return getattr(importlib.import_module(mod), attr, None)
        except Exception:
            return None
    return getattr(fn, "__globals__", {}).get(name)


def _proxied(fn):
    """
    The chat_tools helper a dispatcher fragment's call-time proxy stands for
    (`def _x(*a, **k): return _ct()._x(*a, **k)`, RETRO-FRAG-1), or None.
    """
    code = getattr(fn, "__code__", None)
    if (
        code is None
        or not getattr(fn, "__module__", "").startswith("services.chat_dispatchers.")
        or code.co_names != ("_ct", fn.__name__)
    ):
        return None
    from services import chat_tools

    target = getattr(chat_tools, fn.__name__, None)
    return target if inspect.isfunction(target) else None


def _lock_check_path(fn, depth: int = 0, seen: set | None = None) -> list[str] | None:
    """
    The call chain from `fn` to a lock-check primitive, or None.

    Follows calls by NAME into functions defined in `routers.*`/`services.*`/`harness.*`
    (module globals AND function-local imports), up to six levels deep. It
    does not follow a function passed as an argument; a handler that checks
    the lock that way needs a ROUTE_POLICY entry saying so. That is a false
    negative, the safe direction: it asks for a reason, it never hides a gap.
    """
    seen = set() if seen is None else seen
    fn = inspect.unwrap(fn)
    key = (getattr(fn, "__module__", ""), getattr(fn, "__qualname__", ""))
    if depth > 6 or key in seen:
        return None
    seen.add(key)
    target = _proxied(fn)
    if target is not None:
        chain = _lock_check_path(target, depth + 1, seen)
        return [fn.__name__, *chain] if chain else None
    try:
        node = _function_ast(fn)
    except (OSError, TypeError, SyntaxError):
        return None
    local = _local_imports(node)
    for n in ast.walk(node):
        if not isinstance(n, ast.Call):
            continue
        if isinstance(n.func, ast.Attribute):
            if ast.unparse(n.func) in _LOCK_ATTR_PRIMITIVES:
                return [fn.__name__, ast.unparse(n.func)]
            continue
        if not isinstance(n.func, ast.Name):
            continue
        if n.func.id in _LOCK_PRIMITIVES:
            return [fn.__name__, n.func.id]
        target = _resolve(n.func.id, fn, local)
        if inspect.isfunction(target) and target.__module__.startswith(_OUR_MODULES):
            chain = _lock_check_path(target, depth + 1, seen)
            if chain:
                return [fn.__name__, *chain]
    return None


def _route_is_covered(key) -> bool:
    _method, path = key
    return (
        _middleware_gated(path)
        or _lock_check_path(_write_routes()[key]) is not None
        or key in ROUTE_POLICY
    )


# ── HTTP routes ─────────────────────────────────────────────────────────────


def test_the_route_enumeration_is_complete():
    """
    Guard on the guard. If the enumeration silently returned fewer routes,
    every assertion below would pass on the routes it never saw, which is the
    lazy-router trap the 2026-09-12 audit recorded.
    """
    spec = main.app.openapi()
    openapi_writes = {
        (m.upper(), p)
        for p, ops in spec["paths"].items()
        for m in ops
        if m.upper() in WRITE_METHODS
    }
    enumerated = set(_write_routes())
    missing = sorted(openapi_writes - enumerated)
    assert not missing, f"write routes in OpenAPI this file never sees: {missing}"
    assert len(enumerated) > 100, (
        f"only {len(enumerated)} write routes enumerated; the app has ~160. "
        f"Has the router mounting changed shape?"
    )


def test_every_write_route_has_a_lock_decision():
    """
    THE test. A write route that no mechanism covers and nobody has written a
    reason for fails here, which is the moment `put_asset_health` would have
    been caught (it landed with no `db`/`user` parameter at all).
    """
    undecided = sorted(k for k in _write_routes() if not _route_is_covered(k))
    assert not undecided, (
        "these write routes reach no edit-lock decision:\n  "
        + "\n  ".join(f"{m} {p}" for m, p in undecided)
        + "\n\nEach needs ONE of: a gated prefix in "
        "`main._FOREIGN_LOCK_GATE_PREFIXES`; a call (direct or through a "
        "helper) to `_check_project_lock` / `_enforce_project_lock`; or a "
        "ROUTE_POLICY entry in this file with a category and a reason. If it "
        "writes another user's project data, it is the first of those two."
    )


def test_no_route_policy_entry_is_stale_or_redundant():
    """
    The table stays exactly the set of exceptions. An entry for a route that
    no longer exists, or that is now gated or verifiably lock-checked, is a
    reason nobody needs and the next reader would trust.
    """
    routes = _write_routes()
    gone = sorted(k for k in ROUTE_POLICY if k not in routes)
    assert not gone, (
        f"ROUTE_POLICY names routes that no longer exist: {named_with_file(POLICY_FILE, ('routes',), gone)}"
    )
    gated = sorted(k for k in ROUTE_POLICY if _middleware_gated(k[1]))
    assert not gated, f"ROUTE_POLICY names middleware-gated routes: {gated}"
    checked = sorted(k for k in ROUTE_POLICY if _lock_check_path(routes[k]))
    assert not checked, (
        f"these now reach a lock check; delete their ROUTE_POLICY entries: {checked}"
    )


def test_every_policy_entry_carries_a_category_and_a_reason():
    for table in (ROUTE_POLICY, TOOL_POLICY):
        for key, (category, reason) in table.items():
            assert category in CATEGORIES, f"{key}: unknown category {category!r}"
            assert reason and len(reason.strip()) >= 12, f"{key}: no real reason given"


def test_the_verifier_sees_through_helpers():
    """
    Pin the property the test rests on. If `_lock_check_path` stopped following
    calls, every helper-checked route would turn into a 'needs a reason' miss.
    That would fail loudly above, but here it fails with the actual cause.
    """
    routes = _write_routes()
    assert _lock_check_path(routes[("POST", "/api/projects/{name}/reports")]), (
        "local helper `_check_lock`"
    )
    assert _lock_check_path(
        routes[("POST", "/api/projects/{name}/reports/generate")]
    ), "cross-module helper"
    assert _lock_check_path(routes[("DELETE", "/api/projects/{name}")]), (
        "`_delete_project_db`"
    )
    assert _lock_check_path(routes[("PUT", "/api/projects/{name}/asset_health")]), (
        "OPEN-ITEMS item 16"
    )
    from services import chat_tools

    via_proxy = _lock_check_path(chat_tools.DISPATCHERS["campus_set_library"])
    assert via_proxy and via_proxy[1] == "_gridspine_project_for_write", (
        f"a moved dispatcher through its chat_tools proxy (RETRO-FRAG-1): {via_proxy}"
    )


# ── chat tools ──────────────────────────────────────────────────────────────


def _tool_tables():
    from services import chat_tools
    from services.chat_tools_schema import TOOL_ROUTES, safety_tier_for

    nonread = sorted(n for n in chat_tools.DISPATCHERS if safety_tier_for(n) != "read")
    return chat_tools, TOOL_ROUTES, nonread, chat_tools._lock_gated_tool_names()


def _tool_write_routes(TOOL_ROUTES, name) -> list[tuple[str, str]]:
    return [
        (m.upper(), p)
        for r in TOOL_ROUTES.get(name, ())
        if isinstance(r, tuple)
        for m, p in [r]
        if m.upper() in WRITE_METHODS
    ]


def _tool_is_covered(name, chat_tools, TOOL_ROUTES, gated) -> bool:
    if name in gated:
        return True
    # A tool that checks the lock in its own body is holder-checked, the same
    # rule the HTTP routes get above, and verified the same way. Without this
    # the main test and the ratchet below disagreed: the ratchet counted an
    # in-body check as a fix, while this function did not count it as a
    # decision. That only surfaced with the first real in-body fixes: #76's
    # `_check_foreign_lock("export")` inside `_save_agent_export`, then
    # OPEN-ITEMS 18's `_gridspine_project_for_write`. Until then every
    # covered tool was either seam-gated or routed.
    if _lock_check_path(chat_tools.DISPATCHERS[name]) is not None:
        return True
    writes = _tool_write_routes(TOOL_ROUTES, name)
    routes = _write_routes()
    return bool(writes) and all(k in routes and _route_is_covered(k) for k in writes)


def test_every_write_tool_has_a_lock_decision():
    """
    The chat seam's half. A tool is covered when the seam gates it, or when
    every write route it maps to is covered (it inherits that decision; the
    `_route` wiring that makes an in-handler check actually run is held by
    `test_chat_tools_handler_dependencies`). Anything else needs a
    TOOL_POLICY reason or a KNOWN_GAPS entry. Routeless tools always do.
    """
    chat_tools, TOOL_ROUTES, nonread, gated = _tool_tables()
    undecided = [
        n
        for n in nonread
        if not _tool_is_covered(n, chat_tools, TOOL_ROUTES, gated)
        and n not in TOOL_POLICY
        and n not in KNOWN_GAPS
    ]
    assert not undecided, (
        f"these non-read chat tools reach no edit-lock decision: {undecided}\n"
        "Gate them at the seam (`chat_tools._lock_gated_tool_names`), route them "
        "through a lock-checked handler, or add a TOOL_POLICY reason. If the tool "
        "writes another user's project data, it is one of the first two."
    )


def test_no_tool_reaches_a_gated_route_around_the_seam():
    """
    The middleware is HTTP-only; a tool calls its handler in-process. So a tool
    mapped to a route the middleware REFUSES non-holders on must be gated at the
    seam, or it is a way around the middleware with nothing to notice.
    """
    chat_tools, TOOL_ROUTES, nonread, gated = _tool_tables()
    bypass = sorted(
        (n, k)
        for n in nonread
        if n not in gated
        for k in _tool_write_routes(TOOL_ROUTES, n)
        if _middleware_refuses(k[1])
    )
    assert not bypass, f"tools that reach a middleware-gated route ungated: {bypass}"


def test_no_tool_policy_entry_is_stale_or_redundant():
    chat_tools, TOOL_ROUTES, nonread, gated = _tool_tables()
    for table, label in ((TOOL_POLICY, "TOOL_POLICY"), (KNOWN_GAPS, "KNOWN_GAPS")):
        gone = sorted(n for n in table if n not in chat_tools.DISPATCHERS)
        assert not gone, (
            f"{label} names tools that no longer exist: {named_with_file(POLICY_FILE, ('tools', 'known_gaps'), gone)}"
        )
    covered = sorted(
        n for n in TOOL_POLICY if _tool_is_covered(n, chat_tools, TOOL_ROUTES, gated)
    )
    assert not covered, (
        f"these are covered now; delete their TOOL_POLICY entries: {covered}"
    )
    both = sorted(set(TOOL_POLICY) & set(KNOWN_GAPS))
    assert not both, f"a tool is either decided or a known gap, not both: {both}"


@pytest.mark.parametrize("tool", sorted(KNOWN_GAPS))
def test_every_known_gap_is_still_a_gap(tool):
    """
    The ratchet. A fixed gap that stays listed here is a false record, and the
    next person to read this file would believe the hole is still open, or
    worse, re-open it to "match". Delete the entry in the fix's commit.
    """
    chat_tools, TOOL_ROUTES, _nonread, gated = _tool_tables()
    fixed = (
        _tool_is_covered(tool, chat_tools, TOOL_ROUTES, gated)
        or _lock_check_path(chat_tools.DISPATCHERS[tool]) is not None
    )
    assert not fixed, (
        f"{tool!r} is lock-checked now ({KNOWN_GAPS[tool]}). Delete its "
        f"KNOWN_GAPS entry, and close the OPEN-ITEMS entry in the same change."
    )


def test_the_commercial_document_values_apply_is_gated_as_the_solver_config_save():
    """Data-to-model slice 2, PR-B (gatekeeper): the tariff and PPA write from a PDF sits
    outside /api/network, behind the same foreign-lock gate as `PUT /api/simulation/
    solver_config`, and its chat tool is gated at the seam."""
    from services import chat_tools

    for path in (
        "/api/simulation/document_values/apply",
        "/api/simulation/solver_config",
    ):
        assert any(path.startswith(p) for p in main._FOREIGN_LOCK_GATE_PREFIXES), path
        assert not main._foreign_lock_gate_exempt(path), path
    assert "apply_commercial_document_values" in chat_tools._lock_gated_tool_names()
