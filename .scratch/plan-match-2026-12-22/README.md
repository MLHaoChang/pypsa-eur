<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan match, 2026-12-22

What you asked for, against what is built and what is planned. Checked on master `f11b1555`.

## Summary

**Most of what is marked done is done.** We sampled 122 finished issues, choosing the riskier ones. Most hold up in the code. The misses share a pattern: the engine part was built, and the screen, button or setting that makes it usable was not.

**Fix these first. They can lose work or mislead a user:**

1. Creating two projects from templates at the same moment can crash the backend and leave broken projects. It was seen on 9 December, and the unsafe write is still there.
2. The Bill tab shows a "Total" for a bill the engine calls incomplete.
3. Contracts that cannot be settled vanish, and the tab can then say no contracts are set.
4. An imported line with no rating shows an assumed one as "configured", with 0 overload hours.
5. A study plan started in chat stops at its first card, with no button to continue.

**The largest hole is in the data-centre study.** Its Guided steps wait for records that nothing writes on an ordinary project, so the steps cannot complete. No issue carried that work until now.

**The plan itself was incomplete.** The tool that lists open work skipped 144 issues, 139 of them from walkthroughs. The template crash was among them.

| | Count |
|---|---|
| Open issues checked | 358 (219 listed by the tool, 139 it skipped), plus 5 more it skipped that were only read briefly |
| Already built, now marked done with the merge | 43 |
| Still open from those | 320 |
| New issues filed, all `needs-triage` | 28 |

**What this rests on.** We read code, tests and merges. Nobody ran the app or the test suites here; sessions E2E 1-7 do that. Of about 340 product decisions, roughly 100 of the 162 older ones were checked against the code, and most of the 175 newer ones only by a search. A decision built in part could still be missed.

The judgement on every open issue is in [open-issues.md](open-issues.md).

## Gaps

Each new issue holds the full evidence. Issues are named `feature/number`; `dc-template-coherence` and `dc-template-review` leave out their dates. BE is `pypsa-gui/backend`, FE is `pypsa-gui/frontend/src`.

### Wrong, lost or stuck

| Gap | Evidence | User impact | Size | Proposed fix |
|---|---|---|---|---|
| Two template creates at once can crash the backend | BE/routers/projects.py:2469 writes outside the lock BE/services/pypsa_service.py:103 calls for; `walkthroughs/e2e-2026-12-09/process/issues/01` | Server down, half-written projects | S-M | Take the netCDF lock, or write aside and rename |
| Incomplete bill shown as a total | FE/pages/results/BillTab.tsx:30-32; `guided-results/23` | A lower bound read as the full bill | S | Say there is no total, and why |
| Unsettled contracts vanish | FE/pages/results/ContractsRevenueTab.tsx:65-73; `guided-results/24` | A contract looks absent or worth nothing | S | List them with the reason |
| Assumed line rating reads as real | FE/pages/results/BranchLoading.tsx:55-90; `psse-import/08` | An unrated line looks safe | S | Show the label, leave the hours unjudged |
| Chat plan stuck at a card | BE/services/assistant_tasks.py:394-402; `live-copilot/51` | The plan cannot go on | S | A Continue button on the plan card |
| Solver prices CO2 at a fixed efficiency, reports use the hourly one | BE/services/solver/assumptions.py:813-874; `assistant-assurance/48` | Dispatch and emissions disagree | S | One basis for both |
| Gas turbines left out of the investment case's owners | BE/project_templates/eh_templates.py:2570-2592; `dc-template-study-chain/61` | Capex and returns are wrong | S | Add the two carriers |
| A unit with no failure data counts as never failing | BE/services/adequacy/occurrence.py:254-259; `dc-template-study-chain/65` | Reliability looks better than it is | M | Refuse, or name the unit |
| "Make three futures" refused on the data-centre template | BE/services/adequacy/stress_bundle.py:270-273; `dc-template-coherence/20` | The feature fails on a fresh project | M | Accept a partial month |
| PSS/E case leaves out capacitor banks and reactors without a note | gridspine/handoff/raw_writer.py:425-429; `grid-compliance/01k` | The file sent to the grid operator is incomplete | M | Write them, or list them |
| Two windows of one account edit the same project (PROJ-07) | BE/services/project_locks.py:53-101; `walkthroughs/e2e-2026-12-09/project/issues/07` | One window overwrites the other | M | Lock per session, as decided |
| Scheduled full test run failed on 20 and 21 December | `coord-tooling/10` | A data-centre regression could go unseen | S-M | Diagnose each failure |

### Built, but no way to use it

| Gap | Evidence | User impact | Size | Proposed fix |
|---|---|---|---|---|
| Study-chain stage records | BE/services/run_profiles.py:865-890; `dc-template-study-chain/78` | The Guided study cannot be completed | L | Design, then one slice per stage |
| Mix comparison and the plan-reliability loop | engines #3020 and #3030, no route or screen; `dc-template-study-chain/21`, `/32` | Neither can be started | M each | Already planned |
| Measured load trace | BE/services/dc_hires_measured.py:140; `dc-template-study-chain/79` | Only synthetic traces | M | Upload on the load card |
| Lifecycle cost and battery wear | FE/pages/results/investment/InvestmentCaseView.tsx:423-425; `dc-template-study-chain/80` | Replacement year is hidden | M | Show the block |
| Linked days and firm power settings | BE/services/asset_schema/settings.py; `dc-template-study-chain/81` | Cannot be switched on | M | Expert controls |
| Voltage-control results | BE/services/campus_electrical_service.py:1193; `grid-compliance/40` | No P-Q verdict on screen | M | Campus section and scorecard rows |
| Report pack reads two of eight packages | BE/services/grid_compliance/sources.py:37; `grid-compliance/39` | Finished work reads "pending" | M-L | One source per package |
| Web research switch | BE/db/models.py:33; `library-gap-implementation/21a` | Off for everyone | S-M | One admin page, shared with #3031 |
| Undo an automated run's edits | BE/harness/run_handoff.py:397-487; `study-harness/65` | No one-step undo | M | Offer the stored preview |
| Achieved renewable fraction | BE/routers/results.py:1003; `homer-parity/07` | Target set, result unseen | S | Show it beside the target |
| "Explain these results" | FE/pages/results/GroupHeader.tsx:28-30; `project-workflow/23` | No entry from Results | S | Mount the button |
| Library changes on open | BE/routers/projects.py:4188; `project-io/23` | Works on old data unawares | S | List them once |
| Password reset when signed out | FE/auth/logoutRedirect.ts:11-15; `accounts-onboarding/04` | Cannot find the reset | S | Link from the static page |

### Asked for, not built

| Gap | Evidence | User impact | Size | Proposed fix |
|---|---|---|---|---|
| Planning years at creation (E1-stages) | BE/routers/projects.py:2116-2145; `project-workflow/20` | Only chat can choose years | M | Two fields and a preview |
| User-added charts (DASHBOARD-1) | `project-workflow/22` | No charts of their own | L | Spec first |
| Compare base with eight cases | FE/pages/CompareView.tsx:95-96; `project-workflow/24` | Two at a time | M-L | After S5 |
| Sensitivity-case banner (PWS5-TE23-1) | `project-workflow/S5`; its blocker is done | Users may edit a case unawares | M | Start now |
| Scope cards call finished studies unavailable | BE/services/flow_scope.py:112-131; `project-workflow/21` | Studies look missing | L, first slice S | Link to where each runs |
| Rack breakdown after creation (DC-COH-D1) | BE/services/dc_load_update.py:71-86; `dc-template-coherence/30` | Recreate to correct it | M | Edit it in section 4 |
| Sheets for Bill, Contracts, Products, Grid risk | BE/services/results_workbook/__init__.py:239-242; `results-workbook/05` | Cannot be exported | M | One builder each |
| Sensitivity chapter in the network report | BE/services/reports/network_chapters.py:30-37; `live-copilot/52` | Cases missing from reports | M | One chapter |
| Stages and time in run progress | FE/utils/runStatus.ts:35-70; `run-progress/07` | "Running" for a long time | M | Serve the stage |
| Add a shunt in the app | FE/api/network.ts:238; `project-workflow/25` | Only imported ones exist | S-M | Palette and form |
| Viewer-role check in CI | `project-viewer-role/11` | A permission slip could ship | S | Add to the browser job |

**Reported by one reader, not re-checked, so not filed:** outage-rate sources can only be entered through chat; a decision study's per-option workbook has no button; maintenance windows and common-cause groups are Expert-only and Guided does not say so; no upload template for tariffs (K3) and no tariffs outside the Netherlands (L6); two suggested next steps after each result (COPILOT-1); the CO2 price path in section 7 (LIFE-CO2); weighted peak billing (P2e).

## Decisions that disagree

| Decisions | What follows |
|---|---|
| D3-KEEP, then GRID-04a | SAGC now ships with assumed limits, but automated data-centre runs accept only a profile the user published. Question 2. |
| DC14-DU-1, then DC-COH-D1 | One puts the campus layout in the create form, the later one empties that form. Question 4. |
| THEME-LIGHT-1 | You chose light by default. The app follows the computer's setting first. Question 6. |
| BC20-TORNADO-1, then TRIAGE-1201 | The later one was built. Only the older row needs a "replaced" note. |
| DC27-SCOPE-1 | `dc-template-study-chain/27` still describes one PR; update it before a builder starts. |

## Build order

Steps 1 to 3 can start now. Within a step, work runs side by side unless a file is shared.

1. **Safety and wrong figures.** Template-create lock; `guided-results/23` and `/24`; `psse-import/08`; `live-copilot/51`; `assistant-assurance/48`; `dc-template-study-chain/61` and `/65`; `coord-tooling/09` and `/10`.
2. **Finish what is in review.** #3039 and #3038 (agree the "chain fingerprint" both later PRs need), #3043 and #3045, #3033, #3031, #3037.
3. **Small links to finished work.** `accounts-onboarding/04`, `homer-parity/07`, `project-workflow/23`, `project-io/23`, `project-viewer-role/11`, `library-gap-implementation/21a` (after #3031), `project-workflow/S5`, the first slice of `/21`.
4. **Data-centre chain, first half.** `21` routes, `27` backend, `49`, the design for `78`, and coherence `20`.
5. **Data-centre chain, second half.** `32`, the screens of `21` and `27`, the rest of `47` and `50`, then `28`, then `29`, then `30` and `34`, and last `39`. `78` must land before `39`. `28` also waits for `49`, and `34` also for `27` backend and `32`; their files do not say so.
6. **Views and exports.** `dc-template-study-chain/79` to `/81`, `grid-compliance/39` and `/40`, `results-workbook/05` (after `guided-results/23` and `/24`), `live-copilot/52`, `study-harness/65`.
7. **Larger promises.** `project-workflow/20`, `/22`, `/24`, `/25`, `run-progress/07`, coherence `30`.

**Files that collide: one PR at a time**

| Files | Work | First |
|---|---|---|
| `solve_queue.py`, `routers/projects.py`, chat catalogue | template lock, chain `21`, `32`, `project-workflow/20` | template lock, then `21` |
| `study_chain/bundle_chain.py` | chain `21`, `78` | `21` |
| `gridspine/handoff/campus_bundle.py` and its byte-pin test | #3038, chain `47`, `28`, `74` | #3038 |
| `gridspine/readback/judge.py` | chain `49`, `29` | `49` |
| `study_chain/feedback.py` | chain `32`, `29` | `32` |
| `CampusElectricalPanel.tsx`, `campusElectrical.ts` | `grid-compliance/40`, `dc-template-review/28` | either |
| `InvestmentCaseView.tsx` | chain `80`, open finance walkthrough fixes | either |
| `flow_scope.py` | `project-workflow/21` | alone |

## Waiting on someone outside the code

- **Keys:** hosted voice (`live-voice/01`) and the ENTSO-E check (`site-commercial-ux/06`). The voice price table is refused as out of date from about 8 January 2027.
- **Licences:** PSS/E for `grid-compliance/25` and `/33`; PSS/E, PowerFactory and PSCAD for `dc-template-review/11`.
- **Reference:** a PowerFactory export naming the shunt loss attribute (`grid-compliance/17`).
- **Rights:** DEA's answer on 79 cost rows; the LBL 2026 workbook (`library-gap-implementation/12`).

## Questions for the owner

Sent to the coordinator, most consequential first.

1. **What gets built first?** Wrong figures and the crash, then the data-centre chain (recommended); the data-centre chain first; or both at once with more sessions.
2. **Can an automated data-centre run use the shipped SAGC profile, whose limits are assumed?** Yes, with every verdict labelled assumed (recommended); or no, the user must publish a profile first.
3. **When a client's data-request answer is uploaded, what happens to the model?** Mark the row "not in the model yet" (recommended); or rebuild the network from it.
4. **What stays in the data-centre create form?** Template and location only, with racks and layout edited in section 4 (recommended); or keep both and also make racks editable.
5. **User-added charts (DASHBOARD-1): when?** After the data-centre chain (recommended); now; or drop.
6. **Which theme on first open?** Follow the computer's setting, as today (recommended); or always light.
7. **External engines (G3, battery wear first): still wanted?** Park until the chain is finished (recommended); start now; or drop.
