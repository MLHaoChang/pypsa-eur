<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-09: Add one complete US C&I tariff and stage Canadian/Mexican coverage

Status: in-progress (PR for the LIPA 284 Secondary user-scoped pilot; no value ships; Canada/Mexico staged as written follow-ups)
Type: research-and-implementation
Priority: P1
Group: R3
Blocked by: 01, 02, 03
Model tier: sonnet
Size: M
Gated: yes
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. The eh_site URDB import path exists (offline fixture, `.scratch/study-harness/issues/35`); there is no US tariff library item and no complete US C&I schedule.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits tariff engine and URDB import (`tariff_engine.py`, `services/library/urdb.py`). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

#524 describes six collections; URDB alone does not prove a complete current utility tariff or broad NAM coverage.

## Research assignment

Which exact US utility schedule has a representable C&I tariff and independent published evidence; what province-specific Canadian/Mexican requirements remain?

Candidate starting points, not import approval:

- Existing URDB adapter and #524 LIB01; exact official utility/regulator schedule matching the selected URDB revision.
- Province/utility-specific Canadian and verified Mexican official sources are follow-up candidates, not first-pilot deliverables.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/library/urdb.py`
- `pypsa-gui/backend/services/library/items.py`
- `pypsa-gui/backend/services/commercial/tariff_engine.py`
- `pypsa-gui/backend/tests/test_tariff_engine_urdb.py`
- `pypsa-gui/backend/tests/fixtures/investment_case/us_tariff_demand_charge.json`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Reconcile LIB01/NAM-0 with ticket 01, then select one exact eligible schedule, URDB version and official-source revision. Enumerate tiering, TOU, demand integration/ratchets, taxes, riders, export and minimum-bill clauses.
2. Normalize with existing URDB/tariff paths using source spans and explicit USD/timezone/effective dates. Unsupported clauses remain partial/refused; do not replace them by zero. Source rights govern common versus user-scoped publication.
3. Validate independent monthly and annual bills, including a peak that differs between 15-minute and hourly demand integration. Record a precise next-province requirement list without claiming Canada/Mexico are integrated.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-09-01 | An official schedule and URDB record disagree. | Exact revision discrepancy blocks admission until reconciled; no preferred-number guess. |
| LG-09-02 | A short spike has different hourly and 15-minute billing peaks. | Independent demand-interval oracle matches the chosen tariff semantics. |
| LG-09-03 | Ratchet/minimum-bill/rider is required but unsupported. | Partial/refusal is explicit; total is not sold as complete. |
| LG-09-04 | Compare an eligible USD tariff and a CAD/EUR reference. | No silent currency fallback or unchecked conversion. |
| LG-09-05 | Save/reload/export the admitted tariff in its permitted org. | Identity, source edition, eligibility and all native billing terms persist; other org access is refused. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_tariff_engine_urdb.py`
- `test_tariff_engine_demand.py`
- `test_library_items.py`
- `test_library_router.py`
- `test_settlement_references.py`

## Stop conditions and handoff

One complete US schedule is the bounded first deliverable. No broad NAM coverage claim and no live API key or paid tariff service required for CI.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Delivery record (2026-12-19)

Owner decision LG09-LIPA = A (user-scoped only, nothing in common_items, no LIPA or URDB value ships); GK B (106) plan GO. Delivered: the importer notes `rider_adj_folded_into_rate:<field>` when `adj` riders are added to a rate; a synthetic URDB-shaped fixture and `test_lg09_nam_tariff.py` execute LG-09-01 (disclosure plus the recipe's literal tolerances), -02 (15-minute 21 000.00 vs hourly 9 000.00 on literal hand values; `tariff_engine.py` untouched), -03 (mincharge plus rider: total None at the engine), -04 (USD tariff refused for CAD/EUR, nothing converted) and -05 (import, reload, other org refused). Rule for LG-09-01: disclose, never silently match; official numbers are the user's own input to `research/lg09_recipe.py`. "Complete" stays delivery charges only: riders and the annual minimum demand true-up are excluded. Research record, earlier decision: NEEDS INFO. Candidate: LIPA Rate Code 284 Secondary, 2026 (URDB label `697801cf0f1fa7fd8d0e7b48`, bulk file sha256 `2b408c25...20b4`; official tariff PDF sha256 `edba84c9...8186`, Leaf 227/228/99). Field/source map, rights evidence, oracle plan and the Canadian/Mexican requirement list are in `research/lg09-nam-tariff-pilot.md`. URDB is user-scoped by standing owner decision and the LIPA site terms bar republication, so no value is admitted until the owner clears it. Even then the bill is delivery-only: riders and the annual minimum demand true-up are excluded. LG-09-01..05 stay planned.
