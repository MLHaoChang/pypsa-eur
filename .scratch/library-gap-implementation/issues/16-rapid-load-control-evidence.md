<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-16: Define the event/control evidence admission and adapter gate

Status: needs-info
Type: research-and-implementation
Priority: P2
Group: R5
Blocked by: 01
Model tier: opus
Size: M
Gated: yes
Review: GK A
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

PARTLY. `.scratch/dc-template-study-chain/issues/06` (synthetic sub-second DC load, seeded generator stored as `dc_hires` artefacts) is done; 06c/06e are needs-triage; GC-11 added transient and quasi-steady sub-windows. Gap: an admission gate and adapter for measured event/control evidence. Needs the owner's scope call (RLR-527) before a builder starts.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits engine code (finance, adequacy, IC, gridspine, tariff engine or the library schema). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Millisecond workload transients cannot use the whole-second generic series store. Public controller settings lack guaranteed site applicability.

## Research assignment

Which trace/model/operating-point evidence supports a bounded native rapid-load screen, and is a separate event adapter truly required?

Candidate starting points, not import approval:

- Research PR #527 as background only; owner decision RLR-527 is current workflow authority.
- Exact measured/OEM/open model event traces with sample rate, model/controller revision, operating point and source rights. No universal preset library assumed.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `docs/agents/owner-decisions.md`
- `pypsa-gui/backend/services/library/series_store.py`
- `pypsa-gui/backend/harness/README.md`
- `.scratch/project-workflow/modular-cards.md`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Reconcile #527 with RLR-527: smoothing screen in adequacy, one backup/smoothing battery reserve, after-battery values beside existing grid rows, and Control 2 Island, ride-through & load smoothing. Do not revive the research PR as new tickets wholesale.
2. Map trace sampling, MW/kW normalization, PoC/rack boundary, ramp/event duration, uncertainty and controller/asset limits to current native screens. If subsecond evidence is needed, first propose an isolated event adapter with separate schema/time precision, consumer and independent validation; do not modify generic series canonicalization.
3. Keep unsupported high-frequency dynamics, grid-forming certification and parameter tuning as specialist handoff. Only after an explicit adapter/engine plan GO may a follow-on runtime PR use the evidence.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-16-01 | A trace has 1 ms samples. | Generic series still rejects it; no rounding/aliasing into whole seconds. |
| LG-16-02 | A bounded rectangular load step needs smoothing energy. | Independent power-times-duration/reserve oracle matches the screen with unit/efficiency limits. |
| LG-16-03 | Backup and smoothing request the same battery reserve. | Combined allocation cannot exceed the one declared reserve; no double count. |
| LG-16-04 | Operating point/controller or sample rate is missing. | No dynamic performance/certification claim or automatic operational setting. |
| LG-16-05 | User deselects the optional screen. | No new job, required field, background simulation or changed base result. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_series_store.py`
- `Relevant existing DC reserve/smoothing suites located during audit; document exact paths before scope approval`
- `test_write_surface_lock_policy.py`

## Stop conditions and handoff

This ticket first delivers research and an adapter decision; implementation is conditional. No new dynamics engine, paid media/model generation, or unsupported modelled trace labelled measured.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.
