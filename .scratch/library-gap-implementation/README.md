<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Library gap implementation queue

This package turns the 2026-10-25 library assessment into **19 bounded research/implementation tickets** with 95 planned acceptance cases. It adds no data or runtime. It was first written by Codex on #713 against master `aba252d2`, got GK's plan OK with nine conditions (#713, comment 6423480980), and was reconciled against master `2352fe91` on 2026-12-18 (owner decision CODEX-OFF-1). [RECONCILIATION.md](RECONCILIATION.md) records what landed since, per ticket, and where each GK condition applies.

Start with [the spec](spec.md), the [source protocol](research-protocol.md), the [validation matrix](validation-matrix.md) and the [handoff](HANDOFF.md). The [baseline assessment](baseline/assessment-2026-10-25.md) is historical evidence; [plan.json](plan.json) is the dependency/case index.

## Queue

LG-02 is done (#747). Of the other 18, five are partly done and 13 are open. Blocked by names files in this folder (`01` = LG-01); `scripts/coord/frontier.py` reads it.

| Ticket | Master on 2026-12-18 | Status | Blocked by | Model tier | Size | Review |
|---|---|---|---|---|---|---|
| [LG-01](issues/01-source-consumer-register.md): Reconcile the source-to-consumer register and shipped state | OPEN | ready-for-agent | none | sonnet | M | GK B |
| [LG-02](issues/02-money-year-and-pins.md): Complete the coordinated money-year and template/study/regional repin | DONE | done (#747) | — | opus | L | GK B |
| [LG-03](issues/03-semantic-source-manifest.md): Bind interpretation-critical source semantics without rewriting numerical pins | OPEN | ready-for-agent | 01 | opus | L | GK B (plan + schema review) |
| [LG-04](issues/04-oem-equipment-and-footprints.md): Add a small model-identified equipment and footprint reference subset | PARTLY | ready-for-agent | 01, 02 | sonnet | M | GK A (campus_assets); UX if the footprint editor changes |
| [LG-05](issues/05-grid-technical-reference-gaps.md): Replace supported grid-equipment assumptions and resolve the H2 voltage-pair gap | PARTLY | ready-for-agent | 01 | opus | M | GK A |
| [LG-06](issues/06-storage-lifecycle-costs.md): Admit bounded storage cost and lifecycle references | OPEN | ready-for-agent | 01, 02 | sonnet | M | GK B |
| [LG-07](issues/07-hydrogen-lifecycle-boundaries.md): Expand hydrogen technical, O&M and replacement references | OPEN | ready-for-agent | 01, 02 | sonnet | M | GK B |
| [LG-08](issues/08-eu-complete-tariff-pilot.md): Add one complete representable European tariff pilot | OPEN | ready-for-agent | 01, 02, 03 | sonnet | M | GK B |
| [LG-09](issues/09-nam-complete-tariff-pilot.md): Add one complete US C&I tariff and stage Canadian/Mexican coverage | OPEN | ready-for-agent | 01, 02, 03 | sonnet | M | GK B |
| [LG-10](issues/10-minute-boundary-tariff-extension.md): Conditionally support minute-aligned tariff bands | OPEN | needs-triage | 01, 03 | opus | L | GK B; UX (TariffBuilder) |
| [LG-11](issues/11-historical-market-price-pilots.md): Admit exact EU and US historical wholesale-price products | PARTLY | ready-for-agent | 01, 02, 03 | sonnet | M | GK B |
| [LG-12](issues/12-ppa-and-renewable-benchmarks.md): Refresh renewable-cost/PPA benchmark editions and comparability | OPEN | ready-for-agent | 01, 02, 03 | sonnet | S | GK B; UX (LibraryReferences) |
| [LG-13](issues/13-reliability-and-maintenance-evidence.md): Separate supply-quality references from component outage/maintenance data | OPEN | ready-for-agent | 01, 02 | opus | M | GK A |
| [LG-14](issues/14-representative-demand-profiles.md): Add one bounded calibrated-model C&I demand profile set | OPEN | ready-for-agent | 01 | sonnet | M | GK B |
| [LG-15](issues/15-sector-process-reference-pilots.md): Map mining, ammonia, hydrogen and DC process data to existing example consumers | OPEN | ready-for-agent | 01, 02, 07 | sonnet | M | GK B |
| [LG-16](issues/16-rapid-load-control-evidence.md): Define the event/control evidence admission and adapter gate | PARTLY | needs-info | 01 | opus | M | GK A |
| [LG-17](issues/17-guided-expert-copilot-journeys.md): Prove bounded manual and AI library use across the existing workflow | PARTLY | ready-for-agent | 01, 03; SCU 05 L3 (#2858) | sonnet | M | GK B + UX |
| [LG-18](issues/18-regional-monetary-coverage.md): Expand local-currency cost/O&M coverage without EUR substitution | OPEN | ready-for-agent | 01, 02 | sonnet | M | GK B |
| [LG-19](issues/19-confined-official-source-lookup.md): Audit and close only missing official-source lookup controls | OPEN (audit only) | ready-for-agent | 01 | sonnet | S | GK B |

## Build order

1. **LG-01** (sonnet, ungated docs/register): first and alone. It rebaselines the inventory (GK C1).
2. **LG-03** (opus, GK B plan + schema review): the semantic manifest that LG-08/09/10/11/12/17/19 need.
3. **Data subsets, after LG-01, in parallel by reviewer area**: LG-05 (opus, GK A) and LG-04 (sonnet, GK A); LG-06, LG-07, LG-18 (sonnet, GK B); LG-14 (sonnet, GK B); LG-19 (sonnet, ungated audit of the shipped network paths against C8).
4. **After LG-03**: LG-08, LG-09, LG-11 (sonnet, GK B), then LG-12.
5. **Then**: LG-13 (opus, GK A; after DC 72 #2853 merges), LG-15 (after LG-07), LG-17 (after SCU 05 L3 merges).
6. **Conditional, not on the frontier**: LG-10 (needs-triage: only if LG-08/09 need minute bands), LG-16 (needs-info: owner scope under RLR-527).

Each ticket is one PR per reviewer area (or per admitted collection). LG-03, 04, 10, 12 and 17 name their slices in the ticket (PR-SIZE-1). A gated ticket sends its plan with an exact file allowlist to its reviewer before code (GK C5).

Skipped here: source ingestion, runtime implementation, live/paid calls and merge. Source rights, field-level suitability and independent domain/real-use calibration remain outstanding.
