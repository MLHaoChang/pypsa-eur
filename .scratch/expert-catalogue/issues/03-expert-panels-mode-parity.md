<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 — Expert panels and Guided cards on one `CatalogueField`: depth, groups, lens, readiness, mode parity

Status: done (#2194, #2197); 03a Expert panel, 03b Guided cards, renames, label removal, parity; UX 37 follow-ups in 13-exp-cat-03b-follow-ups.md
Type: task
Gated: yes (UX (23))
Spec: [spec.md](../spec.md) §4.1, §4.2, §4.4 (panels and readiness), §10.1 "Mode parity"
Depends on: 01, 02. Starts after #1565 (PropertiesPanel, AssetFields, assetSchema) and THEME-LIGHT (b) merge.

## What

1. `src/catalogue/CatalogueField.tsx`: plain name, unit, input by kind, range check, Assumed chip, (i) → guide drawer, provenance chip, short help at Advanced; `data-testid="param-<entry id>"`.
2. `layout/properties/AssetFields.tsx` and `layout/PropertiesPanel.tsx`: groups and order from the asset type, depth selector (Essentials · Basic · Advanced · Full detail; saved per user, a search reveal opens a group temporarily without changing it), folds with ▸/▾, group summaries with the Assumed chip and one legend line, in-panel filter ("/" hint visible), lens filter with the "Showing for · Clear" chip (never hides Essentials entries or Guided blockers); the per-type `hidden=` props go (types declare their groups).
3. Guided cards (`pages/hubDesign/cards/*`) and `components/FieldDrawer.tsx` render `CatalogueField` for catalogued entries; `depth: essentials` decides what a card shows. The "Also in Expert ›" link switches mode only on click, through `withReturn`.
4. Readiness "needs" per lens function: each missing entry by plain name with "›" via `openParameter` (both modes).
5. Apply the frontend side of slice 01's rename diff table (word maps, Results, legends, reports) so no word has two names.
6. Remove `utils/fieldLabels.ts` `FIELD_LABELS` and `ledgerFieldLabels()` once callers read entries (`FieldDrawer`, `ProvenanceChip`, `runWords`, `GridReadinessScorecard`, `AssumptionsCard`); template ledgers keep values, ranges, sources.
7. Mode-parity test (spec §10.1) over every template fixture, plus the static "no label for a catalogued model name in `pages/hubDesign/` or `layout/properties/`" test.

## Likely files

`frontend/src/catalogue/CatalogueField.tsx`, `layout/properties/AssetFields.tsx`, `layout/PropertiesPanel.tsx`, `pages/hubDesign/cards/*`, `components/FieldDrawer.tsx`, `utils/fieldLabels.ts`, `hooks/useFieldLabels.ts`, `components/ProvenanceChip.tsx`, `components/runMonitor/runWords.ts`, `components/gridReadiness/GridReadinessScorecard.tsx`, `pages/hubDesign/AssumptionsCard.tsx`, tests beside each.

## Acceptance

- Mode parity: identical plain name, unit, value and Assumed mark in Guided and Expert for every shared entry, every template.
- "Expert never shows less than Guided" holds (Basic ⊇ Essentials) and is tested; no lens removes an Essentials entry or a Guided blocker (test).
- Shots per state in Guided and Expert: each depth, a folded group summary, the lens on Load flow with a "needs" line, a field refusal, an Assumed chip with its key.
- If over PR-SIZE-1, split: 03a Expert panel (1, 2, 4), 03b Guided cards + renames + label removal + parity (3, 5, 6, 7). Both land before template-e2e's Expert pass.

## Keeping both modes in step

This slice is where both modes switch to the one component, in one PR; the parity test guards it from then on.

## Comments

- GK B (65), 2026-11-17 16:41Z, at the #1634 OK: T3 carries here as a named condition. `options_plain` is display only. A test shows the stored value stays the raw option through a card edit and save (round trip), and an unknown stored option reads as itself and is flagged, never blank or coerced.
- UX (25), 2026-11-17 16:18Z, DGS-EXTRAS-1: a field hidden by `reveal_when` gets a one-line reason (for example "Shown when AC control is Slack"), not a silent disappearance. This is one frontend change for every reveal_when field, and it lands here.
- 2026-11-21, slice 02c (raw-name guard): `pypsa-gui/frontend/src/uiCopyGuard.allow.json` has rows naming this slice as the fix. Files: `layout/PropertiesPanel.tsx` (field labels, profile note; held by #1787 #1786 #1778 #1773 #1772 #1626), `pages/SolverSettings.tsx` (#1757), `pages/modelHorizon/StepPeriodEconomics.tsx` (#1795), `pages/results/LoadFlow.tsx` (#1801, includes the "Gen MC" header), the Results formula tips in `AggregatedOverview.tsx`, `CapacityExpansion.tsx`, `Curtailment.tsx`, `Economics.tsx`, `StorageCycling.tsx`, and the technical subtitles in `utils/decisionVocabulary.ts`. Remove each row (and its key in `PINNED_ALLOW_KEYS`) as its words change; a stale row fails the guard.

- 2026-11-28 (te 05 hand-off): about 40 rows of `uiCopyGuard.allow.json` still allow raw names that belong to this slice. Tracked with the other raw-names follow-ups in template-e2e 53.
