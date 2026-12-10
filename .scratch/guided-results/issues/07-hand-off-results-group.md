<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 Results › Hand-off is an empty group: move Reports, Exports and the Specialist packet into it (R6)

Status: in-review (live check done 2026-12-10; study Hand-off row fix); audit 2026-11-28: built on master (0cfee78d); left: the live-app end-to-end check on a planning → dynamics project (per-hour bundle), which needs a container with pixi or a live backend
Blocked by: none (template-e2e 30 is done, #1963)
Design: `.scratch/project-workflow/card-workspaces.md` §3.6 and §8 row R6. Owner decisions: RES-CARDS, CARD-WS, HOLISTIC-1.
Source: gap review 2026-11-21 (`.scratch/gap-review-2026-11-21/README.md`), design map.
Model: sonnet. Review: UX.

## Problem

`CARD_GROUPS` in `frontend/src/pages/results/groups.ts` ends with `{ id: 'handoff', label: 'Hand-off', question: 'What leaves the tool', tabs: [] }`. The Hand-off card shows nothing. Reports (`pages/ReportsPanel.tsx`) and the Export chooser (`pages/ImportExport.tsx` and the past-run export) live elsewhere, with duplicate entry points (design audit #10, #16). The planning → dynamics per-hour bundles are reachable only in `GridspinePanel`.

## User-visible impact

The results journey ends at a card that says "What leaves the tool" and offers nothing. Users look for reports and exports in two or three places.

## What (card-workspaces.md §3.6)

- **Reports** tab: today's Reports panel, the same component moved. Section 10's sidebar Reports row opens it.
- **Exports** tab: the one Export chooser (bundle, NetCDF, CSV, Excel, MATPOWER, the results workbook), the same component moved. The sidebar "Export…" opens Hand-off › Exports, not a standalone dialog. Per-view CSVs stay on their views.
- **Specialist packet** tab: on a planning → dynamics project, the dispatch source, ranked snapshots, assumptions ledger and per-hour bundles. On a project with a campus Grid study, the campus PSS/E bundles once `grid-compliance/23` lands; until then the tab says what it will hold.
- The last tab of every other group ends with "Next: Hand-off › Reports ›". Hand-off is always on (`locked_reason="Always on."`).
- Remove the duplicate entries the moves make redundant. No second Reports or Export component.

## Acceptance criteria

- [ ] `CARD_GROUPS.handoff.tabs` holds reports, exports and specialist_packet. `cardPlaceOf` finds them, and a vitest pins the group order and that no view sits in two groups.
- [ ] The sidebar Reports row and "Export…" open these tabs (vitest on the navigation targets). No other entry opens a separate Reports or Export surface.
- [ ] Guided section 10 "Results & reports" links to Hand-off › Reports.
- [ ] `template-journeys.mjs` still passes: its "Download report" step finds the button in its new home; update the selector only, never the assertion.
- [ ] End to end in the real app: on a data-centre project after a run, open Results › Hand-off. Generate and download the report, export the results workbook and the bundle. On a planning → dynamics project, download one per-hour bundle from Specialist packet.

## Likely files

`pypsa-gui/frontend/src/pages/results/groups.ts`, `pypsa-gui/frontend/src/pages/Results.tsx`, `pypsa-gui/frontend/src/pages/ReportsPanel.tsx`, `pypsa-gui/frontend/src/pages/ImportExport.tsx` (the chooser part), `pypsa-gui/frontend/src/layout/Sidebar.tsx` (entry points), `pypsa-gui/frontend/src/pages/GridspinePanel.tsx` (bundle list, reused).

## Comments

- 2026-11-24: built in 0cfee78d (Hand-off tabs, `ExportsTab`, `SpecialistPacketTab`, sidebar and `Export…` retargeted, groups vitest).
- 2026-11-24 end-to-end check (owner: CHECK FIRST), `template-journeys.mjs --mode short --template eh_datacenter` against the fixture backend on master `5e8cbcdc9`, a solved data-centre template (solve 38 s): PASS 19/19. "Download report (.docx) delivers a file" passed from its Hand-off home. "Input workbook (Excel)" delivered `eh_datacenter-short-input-workbook.xlsx`, 30,495 bytes, a valid zip with 20 parts and an About sheet. NOT delivered: "Results workbook (Excel)" after a Guided study (journey gap 30, xfail; already filed as `.scratch/template-e2e/issues/30-guided-run-results-workbook-empty.md`, needs-triage). Not checked: the bundle download and the per-hour bundle on a planning → dynamics project (the journey does not cover them; no live API/Vite app and no such project in this container), and no screenshots taken. Status therefore back to ready-for-agent until the owner decides on 30 and the missing checks.
- 2026-11-24 live-app attempt (coordinator: try once): `pixi` is not installed in the builder container, so `pixi install --frozen` could not run. The backend did start from the existing venv (`uvicorn main:app`, `/api/health` 200), but I did not build a planning → dynamics project with ranked hours, so the bundle and per-hour bundle downloads are not checked: no live app with such a project in the builder container. Vite was not started. The router's bundle test (`tests/test_gridspine_router.py`, service mocked) is not a substitute.

## Audit (2026-11-28)

- 2026-11-28 audit: the build is on master and the 2026-11-24 fixture-backend walk passed 19/19. The only open item is the live check of the per-hour bundle on a planning → dynamics project; the 2026-11-24 attempt stopped because the builder container had no `pixi`. No code is left. Anything found by the check becomes its own issue. Model: sonnet, in an environment with pixi (the cloud dev container boots the API and Vite).

## Live walk (2026-12-10, master 84cc5ae3, real API + Vite, planning → dynamics project `pd-small`, 336 h, k=3, 12 ranked hours)

- Per-hour bundle: `pd-small_bundle_h3.zip` downloaded from the Specialist packet table, a valid zip (13 files: .raw, .dyr, contingencies.csv, ledger.json/.md, manifest.json, dispatch/loads/lf/screening CSVs). PASS.
- FAILED first: on a study project the sidebar offered only "Planning → dynamics" (SectionRows.tsx `ResultRows`), Guided §10 was disabled and no route opened Results, so Hand-off › Specialist packet could not be reached. Fixed: the study sidebar gets a "Hand-off" row opening Results with only Hand-off (Reports, Exports, Specialist packet); Compare, the solve pill and "Back to Results" are hidden for a study. Vitest in `Results.uiMode.test.tsx`.
- Screenshot: `.scratch/guided-results/shots/07-study-handoff-specialist-packet.small.png`.
- Not walked: Reports / Exports on a study (the tabs open; no report generated), data-centre report/bundle (covered by the 2026-11-24 journey).
