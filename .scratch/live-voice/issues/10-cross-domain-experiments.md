<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Typed cross-domain experimentation and resumable task advancement

Status: ready-for-agent; commercial/settings: unsupported from chat (PR1, GK B option C, 2026-12-19), adapter open pending an owner decision (options A/B below); reliability/studies: unsupported from chat (PR2, GK B option A, 2026-12-19), adapter open (option B below needs an owner decision); left: commercial and reliability adapters, GridSpine (PR3) adapter; partly done (#2986, #2997, #3008, #3033), checked 2026-12-30; left: Chat experiments now cover network and one commercial sensitivity step, reliability stays refused by owner choice, but the GridSpine kind is still not supported.
Model: Opus
Previous status: ready-for-agent
Progress: Network experiment persistence, prepare, compare, two-case admission shipped; commercial, reliability, GridSpine execution adapters and resume absent
Type: task
Blocked by: 02, 08, 09, 11

Implement steps 4 and 6 of [the plan](../../../docs/superpowers/plans/2026-10-10-live-voice-conversation.md)
using [coverage contract](../application-coverage.md). Extend numeric network
sensitivity with typed adapters for scalar/bool/enum/list/nested/unit/file/topology
changes where actual schemas permit. Preview changes/affected results and
revalidate fingerprints at commit.

Persist isolated baseline/version, cases, settings/seeds/objectives, resource/
time/cost limits, stop conditions, dependencies, job IDs and artifacts.
Advance steps through shared admission/ACL/approval/lock/budget gates; existing
start_task persists plans without executing them. No hidden framework agent or
arbitrary model code. Reconcile uncertain outcomes before retry.

Preserve baseline, expose partial/all failures, compare compatible evidence,
support verified cancellation/resume and export provenance. Refinement cannot
silently expand approval scope. Done when real small fixtures cover network,
commercial/settings, reliability/studies and GridSpine as supported by inventory,
plus typed parameters, approval, isolation, partial failure and interruption/export.
Unsupported required domains block a full experiment claim.

## Comments

2026-10-11: First slice — `services/experiments.py` persists typed experiment
plans (`start_experiment` / `list_experiments` / `get_experiment`) under
`<project>/experiments/` with domain adapters (network/commercial/reliability/
gridspine), typed changes (number/boolean/string/enum + optional unit),
request_id dedupe, owner/ACL fail-closed. `executed=false`; no hidden solves.
Catalogue/dispatcher/route/toolset/inventory. Tests:
`tests/test_experiments_persist.py`. Still open: advance cases through ordinary
tools/queues, partial failure, compare, cancel/resume, commercial/reliability/
GridSpine execution adapters.

2026-10-13: Bounded prerequisite continuation adds normalized case/attempt/time/
cost caps, owner-scoped canonical request deduplication, bounded fail-closed
checkpoint reads and explicit `prepare_experiment`. The network adapter validates
actual static targets/units/ranges and private candidates, binds authorized run
evidence and exact current/candidate input digests, and leaves execution unavailable.
Legacy plans remain readable; unsupported domains remain persistence-only.
See [the contract](../experiment-prerequisites.md) and
[remaining implementation plan](../../../docs/superpowers/plans/2026-10-13-assistant-remaining-work.md).
Case advancement, effect reconciliation, comparison/cancel/resume and additional
domain recipes remain open. This is input preflight, not domain or release approval.

2026-10-13: First single-network-case adapter adds ordinary `advance_experiment`,
`refresh_experiment` and `cancel_experiment` controls and a durable dispatch ledger.
It uses the existing confirmed one-case sensitivity/queue path; no activation,
hidden tool loop or task-rebinding exemption. Reservations survive interruption,
duplicate calls cannot resubmit, attempt/time caps stop advancement, and partial
child IDs survive. Completion requires actual terminal success, exact saved/solved
inputs and intact owner/job/run evidence. Explicit native evidence export remains
an ordinary case-project action. See [the contract](../experiment-case-advancement.md).
Two/multiple cases, compatible comparisons, explicit uncertain-effect retry
reconciliation and commercial/reliability/GridSpine adapters remain open. This
slice does not close issue 10 or establish whole-application checked coverage.

### 2026-11-05: triage sweep (AA-FILL-2), role ready-for-agent

Was: `needs-triage (owner decision SH-FOLD-1, 2026-10-28): the resumable task advancement (plan step 6) folds into the study-harness runner, `.scratch/study-harness/i`. Scope after the fold (SH-FOLD-1): step 4 only, the typed cross-domain adapters (commercial, reliability, GridSpine). Resume is in the study-harness runner (02, done). Files: `pypsa-gui/backend/services/experiments.py`, `tests/test_experiments_persist.py`. Blockers: live-voice 02, 08, 09, 11 (all ready-for-agent, none done); start after they land. Reviewers: GK B, with GK A for the GridSpine adapter.

- Status sweep 2026-12-12: Partial: network-only experiment cases landed (#127, #185, #188, #352, #353, #354). Left: commercial, reliability and GridSpine execution adapters.

**2026-12-18 audit (still open).** Compare and export now exist (`harness/experiment_comparison.py`), so those Status items are stale; cancel/resume is folded into study-harness (SH-FOLD-1). Missing: commercial, reliability and GridSpine execution adapters (`services/experiments.py:526` still returns `experiment_adapter_unavailable`) and fixtures per domain.

**2026-12-19 PR1 (commercial/settings): unsupported, adapter still open.**
Inventory from master 62447809: no chat tool recalculates commercial outputs on
an isolated copy.
- `run_investment_case` / `run_business_case` act on the live project or a Guided
  study run (chat tools `services/chat_tools.py:2994`, `:3942`; route `routers/results.py:3102`,
  run selector `_ic_run` at `:2906`); a case would change the baseline.
- `run_sensitivity_sweep` forks `solver_config` (commercial and finance carried,
  `services/workflow_tools.py:1096`) but its cases take network `_ATTRIBUTES` only
  (`:1099`); finance enters the solve fingerprint as currency only (`:666-684`).
- The isolated IC sensitivity runner (`services/ic_sensitivity.py`, typed drivers in
  `services/finance/sensitivity.py:40-139`) is "Not reachable from chat"
  (`routers/results.py:3196`) and writes no run evidence (`ic_sensitivity.py:17-18`).

GK B (108) chose option C for PR1: a commercial plan, or a commercial/finance/
business_case target beside supported ones, refuses `prepare_experiment`,
`advance_experiment` and a brief's `start_experiment` step with
`experiment_domain_unsupported` before any write, reads `planned` with an
`unsupported` reason, and reads unavailable in a comparison. Open options:
- A: a commercial adapter over the IC sensitivity seam (typed driver targets,
  assumptions-digest binding, a new carded chat tool and run evidence). A new
  execution path from chat: owner decision and Security review; overlaps
  `harness/job_holds.py`.
- B: commercial `solver_config` targets in `run_sensitivity_sweep`. Rejected by
  GK B: the outcome is the dispatch objective, not a commercial result.

**2026-12-19 PR2 (reliability/studies): unsupported, adapter still open.**
Inventory from master e5caff7e: no chat tool applies a reliability case change on
an isolated copy.
- `run_sensitivity_sweep` deep-copies `solver_config` into the fork
  (`services/workflow_tools.py:1096`), and the fork's solve honours SCUC, VOLL
  and the ENS cap. But its cases take network `_ATTRIBUTES` only (`:1099`).
- The adequacy study tools (`run_fmea_sweep`, `run_frontier_study`, `run_mc_study`,
  `run_coupling_loop`, `run_margin_loop`, `run_eh_study`;
  `harness/catalogue_tools/adequacy_studies.py`) run on a private copy
  (`services/adequacy/private_study.py`) with study-kind run evidence
  (`services/run_evidence.py:1099`). They take no case changes, run on the
  unchanged resident network one at a time, and their evidence has no input
  fingerprint pairing to a fork.

GK B (109) chose option A for PR2. A `reliability` plan, or a target whose first
segment is a reliability root, refuses the same way as commercial with
`RELIABILITY_UNSUPPORTED`. The roots are `reliability`, `adequacy`, `voll`,
`ens_cap_permyriad`, `target_lole_h`, `mc_draws`, `site_archetype` and
`redundancy`, plus the prefixes `scuc*` and `reserve_*`. Matching is on whole
segments, after an optional `solver_config.` prefix, case-insensitive.
`services/experiments.py` `UNSUPPORTED_DOMAINS` is the per-domain table, and
commercial keeps precedence. GridSpine still reads `experiment_adapter_unavailable`.
Follow-up (owner decision needed, not built):
- B: typed reliability `solver_config` targets (scuc, scuc_contingencies, voll,
  ens_cap_permyriad, reserve_*) through the `run_sensitivity_sweep` fork. This
  changes a chat tool's contract, gives LP-level reliability only (no MC/LOLE
  study per case), and is about 800–1,200 lines.
- C: a study-parameter adapter over the adequacy runners. Rejected: the cases
  are not baseline changes, the runs are serialized on the resident network, and
  it touches engine runners.
