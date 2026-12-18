<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13: Separate supply-quality references from component outage/maintenance data

Status: done (PR 1 of 1: research record, register record, characterisation tests; no value admitted)
Type: research-and-implementation
Priority: P2
Group: R5
Blocked by: 01, 02
Model tier: opus
Size: M
Gated: yes
Review: GK A
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Delivery record (2026-12-18, base master `c762ac51`)

- Plan: GK A (61) GO on option (b) with conditions L1-L8: research record, register record and characterisation tests; no reference file or new module, since no native consumer reads a service index.
- Research: [lg13-reliability-sources.md](../research/lg13-reliability-sources.md). Map A (service indexes): EIA-861 2025 `Reliability_2025.xlsx` (zip sha256 `f59f6c73…a396`, member `44384751…1e45`), State Totals rows 41/47/49 transcribed; GO on rights (`rel-eia861` cleared common), NEEDS INFO on edition status (landing page 503), no consumer, so research-only. Map B (component FOR/MTTR): NO GO, no source with usable rights and FOR semantics. `CARRIER_DEFAULTS` unchanged; each row NEEDS INFO under G13-6. No money value (C2 not applicable).
- Register: `rel-eia861` research record added to `.scratch/gridspine-library-eu/source-register.json`; register and inventory regenerated with `build_register.py` (`--check` clean): `research_only`, clearance `common`.
- Tests: `pypsa-gui/backend/tests/test_adequacy_lg13_reliability_evidence.py`, 18 cases, all through native consumers. They characterise existing behaviour, so they passed on first run (no red phase: nothing native changed).
  - LG-13-01: executed for the library (no default cites SAIDI/SAIFI/CAIDI/EIA-861). The EIA load, refusal and CAIDI oracle stay planned, no consumer.
  - LG-13-02: executed (schema and `asset_health` refuse EAF/EUOF/EFOR by name; no component schema takes a planned or maintenance rate, so `MCInputs.planned_out` stays the only maintenance model).
  - LG-13-03: executed (q 0.1 on 50 MW, q 0.2 on 30 MW through resolve, fleet and COPT; hand table 0.72/0.18/0.08/0.02, abs 1e-12).
  - LG-13-04: executed (sub-1 `p_max_pu` with the flag: rate 0, one 100 % state; without: default 0.02).
  - LG-13-05: executed (a private `asset_health` record moves neither the library nor another asset).
  - G13-5: the whole `CARRIER_DEFAULTS` dict pinned as literals.
- Regressions run: `test_adequacy_occurrence.py`, `test_adequacy_profiled_units.py`, `test_adequacy_copt.py`, `test_adequacy_time_basis.py`, `test_adequacy_benchmarks.py`, `test_dc_grid_supply_outage.py` plus the new file: 112 passed; `test_library_source_register.py` passed.
- Follow-ups (needs-triage, GK A): [13a](13a-grid-supply-rate-from-service-index.md) templates derive grid-supply FOR/MTTR from CEER SAIDI/SAIFI; [13b](13b-imported-planned-basis-refusal.md) an imported basis such as "EAF" is assumed FOR instead of refused.
- Not done: no service-quality reference ships; no sourced component override; maintenance cost/event research beyond "no admissible source"; independent domain calibration.

## Reconciliation with master (2026-12-18)

OPEN. Only adjacent work exists: DC 72 adds user-entered planned-outage windows (`MCInputs.planned_out`, maintenance editor). No service-quality reference and no sourced FOR/MTTR set. DC 72 (open PR #2853) touches the adequacy MC inputs; plan around it and touch none of its files while it is open.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits adequacy (`services/adequacy/occurrence.py` and the MC inputs). Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.


GK A's conditions on #2861 (comment 7831814272), verbatim:

- **G13-1 Metric semantics.** The MC's two-state model takes FOR = forced hours / (service + forced hours) and an MTTR. EFORd, EAF/EUOF or any metric that includes planned or maintenance outage is never used as FOR. A source with only those metrics refuses for that use (LG-13-02).
- **G13-2 No double count with DC 72.** Planned-outage windows (`MCInputs.planned_out`, #2853) stay the only maintenance model in the MC. A sourced rate that includes planned downtime is refused as a forced rate, never applied alongside windows (GK A (56) 3).
- **G13-3 Common cause.** A sourced rate that includes common-mode events is not combined with the β split (GK A (45)). It is split once, or refused.
- **G13-4 Same capacity.** Sourced overrides credit units at the capacity the adequacy engines use (GK A (43) 5).
- **G13-5 Pins.** New default rates are a new versioned default. Saved projects and pinned studies keep their rates and digests (C3 also applies here: add it to the ticket).
- **G13-6 Citation.** NERC GADS class defaults cite the report year, the averaging window and the unit size class per row. MTTR states whether it is a mean or a median, and the exponential-repair assumption is disclosed.

## Observed gap (as of aba252d2)

Class-average outage defaults and public service indexes do not provide campus-specific failure/repair distributions or maintenance event data.

## Research assignment

What service-quality cohorts and component exposure/event/repair observations are actually available with usable terms and native semantics?

Candidate starting points, not import approval:

- https://www.eia.gov/tools/FAQs/faq.php?id=1194&t=6
- Existing EIA-861/OEB/Enedis terms records and official cohort documentation.
- Exact NERC class-default citations already in occurrence.py; customer/OEM maintenance evidence only under explicit org permission.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/adequacy/occurrence.py`
- `pypsa-gui/backend/services/adequacy`
- `pypsa-gui/backend/tests/test_adequacy_occurrence.py`
- `pypsa-gui/backend/tests/test_adequacy_profiled_units.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Build two explicitly separated field maps: service indexes for supply screening and asset failures/repairs for native outage models. Preserve cohort/exposure, planned/forced event definitions, censoring, age/weather, repair clock and common-cause limits.
2. First admit a bounded service-quality reference under current scope permissions. Add component overrides only when actual FOR/EFORd/MTTR semantics and admissible observations support them; otherwise retain screening defaults labelled approximate.
3. Validate a small availability/COPT oracle and VRE profile guards. Research maintenance cost/event schedules separately from forced outages and battery ageing; no rate derived merely from SAIDI/SAIFI.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-13-01 | Supply data contains SAIDI/SAIFI only. | It is display/screening reference, not silently converted into UPS/genset FOR/MTTR. |
| LG-13-02 | An outage source includes planned downtime or censored events. | Exposure and event definition are retained; incompatible target parameter use refuses. |
| LG-13-03 | A two-unit system has explicit independent failure probabilities. | Exhaustive small-state probability oracle matches native availability output. |
| LG-13-04 | A VRE trace already includes outages. | Native no-double-count guard remains effective. |
| LG-13-05 | A maintenance record is org-private or lacks cohort evidence. | It stays private/reference-only and is not promoted into a universal common failure law. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_adequacy_occurrence.py`
- `test_adequacy_profiled_units.py`
- `test_adequacy_copt.py`
- `test_adequacy_time_basis.py`
- `test_adequacy_benchmarks.py`

## Stop conditions and handoff

Adequacy plan review precedes engine edits. Sparse public BESS/site failure evidence is an allowed NO GO; no synthetic component observations or implicit independent-failure claim.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.
