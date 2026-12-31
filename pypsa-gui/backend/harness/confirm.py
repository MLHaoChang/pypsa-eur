"""
The confirmation gate: which safety tiers get a card (and the Guided
write-tier rule), the auto-approve exemption, the parallel-destructive
refusal, the harness run's approval envelope (`services/run_envelope.py`,
study harness issue 03) and the blocking gate itself.

Moved from harness/loop.py (the former services/chat_service.py) on
2026-10-05, chat harness issue 08, by AST selection of whole top-level
nodes; the loop re-imports every function and class, so `chat_service.<name>`
is the same object, and forwards every tunable here (PEP 562), so a read
through the alias is live. A tunable is patched on THIS module (see
harness/README.md, "Splitting the loop").
"""
from __future__ import annotations

from collections.abc import Generator, Iterable
from typing import Any
import copy
import logging
import os
from harness.session import ChatSession
from harness import session as harness_session


# Safety tier strings recognised by the M7 parallel-destructive pre-scan.
# These match the textual `Safety: <tier>` markers in chat_tools_schema.py
# tool descriptions. Any tool whose tier is in this set requires confirmation
# AND must not appear alongside another such tool in a single turn.
DESTRUCTIVE_TIERS = frozenset(["destructive", "execution", "execution_long_running"])


# Guided mode (G3, P25 gate B1): "the assistant does the steps, you confirm" —
# every CHANGE confirms, so `write` joins the card there. Expert keeps
# DESTRUCTIVE_TIERS exactly. The M7 parallel pre-scan keeps DESTRUCTIVE_TIERS
# in both modes: several Guided writes in one response are not refused, they
# are carded one after the other (dispatch is sequential and blocks on each).
GUIDED_CONFIRM_TIERS = DESTRUCTIVE_TIERS | frozenset(["write"])

# Write-tier tools Guided gates as Expert does (LC-16 OJ-21, "one card, one
# approval in Expert or Guided"): each stores a record and changes nothing in
# the project, and the tool that applies it carries the approval card.
# SC-07 S1 (GK B G4): site_scene_cancel discards the caller's own unapplied preview.
GUIDED_UNCARDED = frozenset(["preview_project_changes", "site_scene_cancel"])

# A tool name absent from the catalogue gets the card in every mode.
UNKNOWN_TOOL_TIER = "destructive"


def _confirm_tiers(guided: bool) -> frozenset[str]:
    """The tiers that go through the confirmation card this turn."""
    return GUIDED_CONFIRM_TIERS if guided else DESTRUCTIVE_TIERS


def confirmation_policy(tier: str, *, guided: bool = False, external: bool = False,
                        restriction_mode: str = 'standard') -> str:
    """
    Current gate disposition, also used by the read-only access view.

    ``policy`` still needs a durable approval record; it is not an unconditional
    execution grant. External non-read calls never inherit native exemptions.
    """
    if restriction_mode not in {'standard', 'confirm_changes', 'read_only'}:
        raise ValueError('unknown restriction mode')
    if tier != 'read' and restriction_mode == 'read_only':
        return 'blocked'
    if tier != 'read' and restriction_mode == 'confirm_changes':
        return 'user'
    if tier not in _confirm_tiers(guided) and not (external and tier != 'read'):
        return 'none'
    if tier in AUTO_APPROVE_TIERS and not external:
        return 'policy'
    return 'user'


def confirmation_revision() -> tuple:
    """Server-derived effective rules; a changed set invalidates open decisions."""
    return (DESTRUCTIVE_TIERS, GUIDED_CONFIRM_TIERS, GUIDED_UNCARDED, AUTO_APPROVE_TIERS,
            harness_session.CONFIRMATION_TTL_SECONDS)


def _is_guided(ui_context: Any) -> bool:
    """The turn's mode, from the same allow-listed key `_format_ui_context`
    reads: exactly the string 'guided'; anything else is Expert."""
    return isinstance(ui_context, dict) and ui_context.get("ui_mode") == "guided"


# Tools no policy, task, brief or run envelope ever approves: the user's card only.
# RP-20 (RP20-CHAT-1): only the user says a series with no record is the network's own.
# Excel input workbook 06 (IMPORT-FLOW-1): an import is shown as its preview and approved by the user.
CARD_ONLY_TOOLS: frozenset[str] = frozenset({"site_scene_apply", "confirm_unrecorded_series", "import_input_workbook"})

# Assistant memory §2.2, §9 M4: a memory proposal is only ever the user's own
# card, in Guided and Expert. A write-tier tool Expert would run uncarded, so
# this set also lifts it past the `none` policy, and no auto-approve tier,
# saved rule, task, brief or run envelope stands in for the card.
# Business case 08b (GK B (54) Q1, #1072): a price is only ever the user's own, bound at
# their card; no policy, task, brief or run envelope applies one.
# DC chain 38 (GK B (95) B2): the study basis is the user's choice, like a price;
# no policy, task, brief or run envelope sets a criterion or the boundary.
# SCU 05 L4 PR4c1 (GK B (106) Q1): every live fetch is the user's own card, in every
# mode; no auto-approve tier or run envelope approves one.
# Live-voice 24 (GK B (109) C1): an investment-case sensitivity step from chat is
# the user's own card, bound to the saved project and its case.
ALWAYS_CARD_TOOLS: frozenset[str] = frozenset({"propose_memory", "set_business_case_lines",
                                               "apply_business_case_preset",
                                               "set_study_criterion", "reset_study_criterion",
                                               "set_study_boundary",
                                               "live_fetch_tariff",
                                               "run_investment_sensitivity_step"})

# Per-tier auto-approve policy (#18). A comma-separated list of safety tiers
# (intersected with DESTRUCTIVE_TIERS — only destructive/execution tiers are
# confirmable) that the runtime auto-approves WITHOUT the human round-trip.
# Default empty → every destructive tool still shows a confirmation card (zero
# behavioural change). The M7 parallel-destructive pre-scan is UPSTREAM of this
# and is NOT relaxed — auto-approve drops the human wait, not the serialisation
# invariant. Read at call time via the module attribute so a test can
# monkeypatch AUTO_APPROVE_TIERS directly.
AUTO_APPROVE_TIERS: frozenset[str] = frozenset(
    t.strip().lower()
    for t in os.environ.get("PYPSA_GUI_CHAT_AUTO_APPROVE_TIERS", "").split(",")
    if t.strip()
) & DESTRUCTIVE_TIERS


def find_parallel_destructive(tool_calls: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Return the list of tool_use blocks in `tool_calls` whose safety tier is
    destructive / execution / execution_long_running, if there are TWO OR
    MORE. Empty list when the model emitted at most one destructive call —
    serial confirmation flow is OK.

    Each tool_use block is `{tool_use_id, name, args, safety_tier}`. The
    pre-scan looks at `safety_tier`; callers populate it by looking up the
    tool's `Safety: <tier>` marker in chat_tools_schema.TOOLS at request
    time (Phase 3 will derive this from the description; Phase 2 stub
    accepts an explicit `safety_tier` per block).
    """
    destructives = [
        b for b in tool_calls
        if (b.get("safety_tier") or "").lower() in DESTRUCTIVE_TIERS
    ]
    if len(destructives) <= 1:
        return []
    return destructives


def _safety_tier_for(tool_name: str) -> str:
    """
    Resolve a tool's safety tier (read / write / destructive / execution /
    execution_long_running) by grepping the documented `Safety: <tier>`
    marker in its description.

    A name that is NOT in `TOOLS` resolves to "destructive": the card in
    Expert and Guided, and the parallel-destructive refusal. It used to
    resolve to "read" (no card), so a handler registered without a
    declaration, or a tool that arrives at runtime, would have run
    unconfirmed (tests/test_uncatalogued_tool_tier.py).

    A tool that IS in `TOOLS` but carries no marker still resolves to
    "read". That default is fail-open and left as-is deliberately: what
    keeps it safe is `test_every_tool_safety_marker_resolves_to_known_tier`
    (tests/test_chat_tools_dispatch.py), which asserts every TOOLS entry
    carries a marker resolving to its own literal tier — so a missing marker
    is a CI failure rather than a silent runtime fail-open.
    """
    # Lazy import — keeps services.chat_service import-light when only the
    # Phase 0/2 helpers are needed.
    from harness.catalogue import TOOLS
    for tool in TOOLS:
        if tool["name"] == tool_name:
            desc = tool["description"]
            for tier in ("execution_long_running", "execution", "destructive",
                          "write", "read"):
                if f"Safety: {tier}" in desc:
                    return tier
            return "read"
    return UNKNOWN_TOOL_TIER


def _open_project(tool_name: str) -> str | None:
    """The project the server has open, for a `save_project` card (CHAT-COPY-1).

    A forced save over any other project also replaces its chat, so the card
    says that unless this is the project being saved. The browser cannot tell:
    a network import in another tab leaves it showing a project the server no
    longer has open.
    """
    if tool_name != "save_project":
        return None
    from services.pypsa_service import PyPSAService

    return PyPSAService.get_active_context().loaded_project


def _results_dropped(tool_name: str, args: dict[str, Any]) -> list[str]:
    """The kinds of stored results a `save_project` call may remove, for its card."""
    if tool_name != "save_project" or not (args.get("replace_results") or args.get("force")):
        return []
    from fastapi import HTTPException

    from routers.projects import results_a_save_drops
    from services.chat_tools import _acting

    try:
        with _acting() as (db, user):
            return results_a_save_drops(str(args.get("name", "")), db=db, user=user)
    except HTTPException:  # nobody signed in: the save itself refuses
        return []


def _confirm_destructive_tool(
    session: ChatSession,
    *,
    tool_use_id: str,
    tool_name: str,
    args: dict[str, Any],
    tier: str,
    tool_results_collector: list[dict[str, Any]],
    guided: bool = False,
    external: str | None = None,
    restriction_mode: str = 'standard',
    restriction_snapshot: dict | None = None,
    edit_card: dict | None = None,
    sweep_card: dict | None = None,
    map_card: dict | None = None,
    repeat_card: dict | None = None,
    workbook_card: dict | None = None,
    fetch_card: dict | None = None,
    step_card: dict | None = None,
) -> Generator[tuple[str, dict[str, Any]], None, bool]:
    """
    Gate a destructive tool on the user's confirmation. Returns whether to
    proceed.

    Yields `tool_pending_confirmation` (carrying the token and TTL), BLOCKS on
    the decision, and on anything but approval emits `tool_error` and pairs an
    `is_error` result for this `tool_use_id`. That pairing is not optional:
    Anthropic requires one result per `tool_use`, and a gap surfaces on the NEXT
    turn as an SDK 400 rather than as a permissions problem.

    Returning False aborts THIS tool, not the turn — the turn loop carries on
    with the remaining tool calls.

    Not every destructive tool is gated: `AUTO_APPROVE_TIERS` exempts some, and
    dropping either half of `tier in DESTRUCTIVE_TIERS and tier not in
    AUTO_APPROVE_TIERS` fails in a different direction — one blocks exempt tools
    on a prompt nobody sent, the other runs destructive tools unprompted.

    In Guided mode (`guided`) the `write` tier is gated too
    (`GUIDED_CONFIRM_TIERS`, P25 gate B1); `AUTO_APPROVE_TIERS` never contains
    `write`, so a Guided write always asks.

    An external MCP tool (`external` is its server id; issue 19, owner
    decision Q20) is gated whenever its tier is not `read`, in Expert as in
    Guided, is never auto-approved, and its card says which server it is.

    Phase E of `docs/superpowers/plans/2026-09-09-chat-turn-loop-decomposition.md`;
    see `tests/test_chat_confirmation_gate_seam.py`.
    """
    revision = confirmation_revision()
    policy = confirmation_policy(tier, guided=guided, external=bool(external),
                                 restriction_mode=restriction_mode)
    if policy == 'blocked':
        yield from _deny(tool_use_id, tool_name, 'user_restriction',
                         'Your saved project rule blocks non-read tools.', tool_results_collector)
        return False
    # Study harness issue 23: an edit that breaks a confirmed requirement never
    # runs without the user's card (only a run's session reaches here with one).
    violated = edit_card is not None and bool(edit_card.get("requirement_violations"))
    from harness import requirements as _requirements
    # A requirement is only ever the user's own confirmation: never admitted unattended.
    # Issue 04 S5 (P4): repeating a held job call is only ever the user's own card.
    # SC-07 S3 (GK B N1): a 3D site apply is only ever its own card, in a task or not.
    confirm_only = violated or tool_name == _requirements.TOOL or repeat_card is not None \
        or tool_name in CARD_ONLY_TOOLS or tool_name in ALWAYS_CARD_TOOLS
    from harness import approvals, change_set

    # LC-47: a change-set member was decided on the set's one card.
    member = change_set.held(session, tool_use_id)
    if member is not None:
        return (yield from change_set.member_gate(
            session, member, tool_use_id=tool_use_id, tool_name=tool_name, tier=tier, args=args,
            edit_card=edit_card, link=approvals.links(session, args),
            restriction_snapshot=restriction_snapshot, tool_results_collector=tool_results_collector))
    if policy == 'none' and not confirm_only:
        return True

    link = approvals.links(session, args)
    if policy == 'policy' and not confirm_only:
        # Issue 18: the log says why no card appeared, and an approval that
        # cannot be put on record does not run (fail closed).
        if approvals.decided(session, call_id=tool_use_id, tool=tool_name, tier=tier,
                             outcome="approved", by="policy", link=link):
            return True
        yield from _deny(tool_use_id, tool_name, _UNAVAILABLE["error_kind"],
                         f"approval for {tool_name!r} could not be recorded",
                         tool_results_collector)
        return False

    # Study harness issue 03: on a harness run's own session only, a granted
    # approval envelope may stand in for the card (the `policy` path, on
    # record as `by="envelope:<id>"`, fail closed). It returns None for every
    # other session and for a call it does not cover: the card below.
    from services import run_envelope
    # Issue 23: nor may the envelope admit it; on a run's session it falls to the card.
    if confirm_only:
        admitted = None
    else:
        admitted = run_envelope.admit(session, call_id=tool_use_id, tool=tool_name, args=args, tier=tier,
                                      external=external, edit_card=edit_card)
    if admitted == "admitted":
        return True
    if admitted == run_envelope.CHANGE_CAP_KIND:
        # Issue 05 (C2): an L2 round's change cap is spent; nothing runs, no card.
        yield from _deny(tool_use_id, tool_name, _CHANGE_CAP["error_kind"],
                         f"this round's changes are spent; {tool_name!r} did not run",
                         tool_results_collector)
        return False
    if admitted == "unavailable":
        yield from _deny(tool_use_id, tool_name, _UNAVAILABLE["error_kind"],
                         f"approval for {tool_name!r} could not be recorded",
                         tool_results_collector)
        return False

    pc = session.issue_confirmation(
        tool_name=tool_name, args=args, safety_tier=tier,
    )
    if not approvals.asked(session, call_id=tool_use_id, tool=tool_name, tier=tier,
                           token=pc.token):
        # A card nobody can audit is never shown.
        session.withdraw_confirmation(pc.token)
        yield from _deny(tool_use_id, tool_name, _UNAVAILABLE["error_kind"],
                         f"approval for {tool_name!r} could not be recorded",
                         tool_results_collector)
        return False
    from harness import attention
    attention.confirmation(session, pc, tool_use_id)
    card = {
        "tool_use_id": tool_use_id,
        "tool_name": tool_name,
        "args": copy.deepcopy(args),
        "safety_tier": tier,
        "confirmation_token": pc.token,
        "ttl_seconds": harness_session.CONFIRMATION_TTL_SECONDS,
    }
    if external:
        card["external"] = {"server": external}
    if edit_card is not None:
        card["edit_card"] = copy.deepcopy(edit_card)
    if sweep_card is not None:
        card["sweep_card"] = copy.deepcopy(sweep_card)  # LC-17, harness/sweep_card.py
    if map_card is not None:
        card["map_card"] = copy.deepcopy(map_card)  # homer-parity 03b, harness/system_map_card.py
    if repeat_card is not None:
        card["repeat_card"] = copy.deepcopy(repeat_card)  # issue 04 S5, harness/job_holds.py
    if workbook_card is not None:
        card["workbook_card"] = copy.deepcopy(workbook_card)  # excel-input-workbook 06, harness/workbook_card.py
    if fetch_card is not None:
        card["fetch_card"] = copy.deepcopy(fetch_card)  # SCU 05 L4, services/library/live_fetch_tool.py
    if step_card is not None:
        card["step_card"] = copy.deepcopy(step_card)  # live-voice 24, services/ic_sensitivity.py card_view
    open_project = _open_project(tool_name)
    if tool_name == "save_project":
        card["open_project"] = open_project
    results_dropped = _results_dropped(tool_name, args)
    if results_dropped:
        card["results_dropped"] = results_dropped
    yield "tool_pending_confirmation", card
    decision = session.wait_for_decision(pc.token)
    if decision == 'approve' and confirmation_revision() != revision:
        decision = 'revoked'
    if decision == 'approve' and _open_project(tool_name) != open_project:
        decision = 'revoked'  # the card's sentence about the chat may no longer hold
    if decision == 'approve' and _results_dropped(tool_name, args) != results_dropped:
        decision = 'revoked'  # nor the one about the stored results
    if decision == 'approve' and restriction_snapshot is not None:
        from harness import restrictions
        try:
            restrictions.require_current(restriction_snapshot, session)
        except Exception:  # A failed required policy read cannot approve work.
            decision = 'revoked'
    guard = getattr(session, 'decision_guard', None)
    if decision == 'approve' and guard is not None and not guard(tool_name, args):
        # The harness runner's session re-checks its project, owner and locks
        # after the decision, under the project's locks (harness/runner.py).
        decision = 'revoked'
    outcome, by = _DECISION_OUTCOMES.get(decision, ("unavailable", "system"))
    recorded = approvals.decided(session, call_id=tool_use_id, tool=tool_name, tier=tier,
                                 outcome=outcome, by=by, link=link)
    attention.confirmation(session, pc, tool_use_id, outcome if recorded else 'unavailable')
    if decision == "deny" and tool_name == "site_scene_apply":
        live = _cancel_denied_scene_preview(args)
        _reopen_denied_scene_prepare(session, args, live)
    if decision == "approve" and recorded:
        return True
    if decision == "approve":
        error_kind = _UNAVAILABLE["error_kind"]
        message = f"approval for {tool_name!r} could not be recorded"
    else:
        error_kind = _REFUSALS.get(decision, _UNKNOWN)["error_kind"]
        message = f"{decision} on confirmation for {tool_name!r}"
    yield from _deny(tool_use_id, tool_name, error_kind, message, tool_results_collector,
                     told=USER_DECLINED if decision == "deny" else None)
    return False


# ALT-02: what the model reads after the user's no. The bare kind was read as
# a limit of the app ("one confirmable change per turn"), and the call was sent
# again. The kind stays the first line (`routers/memory.py` reads it there).
USER_DECLINED = (
    "The user read the confirmation card for this call and declined it. Nothing was "
    "changed. No limit of the app caused this. Do not send this call again in this "
    "turn: an identical call is refused without a card. Tell the user that it was "
    "not applied because they declined, and go on with whatever does not depend on it.")


# The refusal each decision ends in. Written as `{"error_kind": ...}` literals
# so tests/test_tool_error_kind_manifest.py sees every kind this gate emits.
_REFUSALS: dict[str, dict[str, str]] = {
    "deny": {"error_kind": "confirmation_denied"},
    "expired": {"error_kind": "confirmation_expired"},
    "aborted": {"error_kind": "aborted"},
    "revoked": {"error_kind": "confirmation_revoked"},      # issue 18
}
_UNKNOWN: dict[str, str] = {"error_kind": "unknown_decision"}
# Issue 18: an approval that could not be put on record does not run.
_UNAVAILABLE: dict[str, str] = {"error_kind": "approval_unavailable"}
# Issue 05 (C2): an L2 round's third change, refused at envelope admission
# (`run_envelope.CHANGE_CAP_KIND`; a literal here so the kind manifest sees it).
_CHANGE_CAP: dict[str, str] = {"error_kind": "round_change_cap"}

# Issue 18: what `wait_for_decision` returned, as (outcome, by) for the log.
_DECISION_OUTCOMES: dict[str, tuple[str, str]] = {
    "approve": ("approved", "user"),
    "deny": ("rejected", "user"),
    "expired": ("expired", "ttl"),
    "aborted": ("aborted", "session"),
    "revoked": ("revoked", "system"),
}


def _cancel_denied_scene_preview(args: dict[str, Any]) -> bool:
    """Site-scene issue 11: a Deny on a `site_scene_apply` card cancels the card's own preview.

    It is the owner-scoped G4 cancel (`site_scene_cancel`, the one `cancel_task` uses), so another
    owner's or project's id, an applied, cancelled or expired preview, is a no-op. The preview's
    own status stays the single truth Resume reads. A failure is logged and never undoes the Deny;
    the preview then ends at its TTL.
    Returns True when the preview may still be live (the cancel raised, or left it ready or
    applying), so a plan keeps it for its own cancel (site-scene issue 13, GK B P2)."""
    try:
        from services.site_scene import chat as scene_chat
        result = scene_chat.cancel(args.get("site_id"), args.get("proposal_id"))
    except Exception:  # noqa: BLE001 — the Deny is already recorded; fall back to the TTL
        logging.getLogger(__name__).warning(
            "denied site_scene_apply card: its preview was not cancelled", exc_info=True)
        return True
    return not isinstance(result, dict) or result.get("status") in ("ready", "applying")


def _reopen_denied_scene_prepare(session, args: dict[str, Any], preview_live: bool) -> None:
    """Site-scene issue 13: inside a plan, the denied card's prepare step is offered again
    (`assistant_tasks.reopen_prepare_after_denied_apply`), or the plan ends with a typed reason.
    No task lock is held here: `harness/loop.py` runs this gate before `begin_step`, outside any
    `with assistant_tasks._LOCK`. A failure is logged and never undoes the Deny."""
    try:
        from services import assistant_tasks
        assistant_tasks.reopen_prepare_after_denied_apply(session, args, preview_live)
    except Exception:  # noqa: BLE001 — the Deny is already recorded
        logging.getLogger(__name__).warning(
            "denied site_scene_apply card: the plan's prepare step was not reopened", exc_info=True)


def _deny(tool_use_id: str, tool_name: str, error_kind: str, message: str,
          tool_results_collector: list[dict[str, Any]], told: str | None = None,
          ) -> Generator[tuple[str, dict[str, Any]], None, None]:
    """The refusal: a `tool_error` frame and the paired `is_error` result
    (Anthropic requires one result per `tool_use`). `told` is a sentence of
    ours for the model, on the line after the kind."""
    from harness.outcomes import denied
    yield "tool_error", {
        "tool_use_id": tool_use_id,
        "tool_name": tool_name,
        "error_kind": error_kind,
        "message": message,
        "_outcome": denied(error_kind),  # issue 04 S4a: refused before any effect
    }
    tool_results_collector.append({
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "is_error": True,
        "content": f"{error_kind}\n{told}" if told else error_kind,
    })
