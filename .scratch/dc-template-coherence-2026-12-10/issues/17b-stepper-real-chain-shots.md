<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study chain stepper: shots on the staged template after a real chain run

Status: done
Blocked by: 01, 17 (PR #2733)
Type: enhancement
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17](17-study-chain-stepper-in-results.md), last acceptance criterion.

## Problem

PR #2733 was built in a container with no app environment, so its shots show the stepper on a mocked chain response. The criterion asks for shots on the staged template after a real chain run.

## Acceptance criteria

- [x] On `eh_datacenter_staged` after a chain run (01), shots of §10 Results in Guided and Expert, light and dark: a chain mid-way (done / out of date / not run) and one failed stage.
- [x] Each done stage's link opens the view the stage map names, and the Back pill names the stepper (Expert) or the Results card (Guided); note any link that lands elsewhere.
- [x] Guided: the Dynamics "Control ›" link scrolls to the Control chapter (it does nothing when the chapter is not rendered; UX (50) note).
- [x] Only `.small` copies are committed (`scripts/coord/shots.sh`).

## Result

Shots: `../shots/17b/`, `.small` copies only. Booted the app, created two `eh_datacenter_staged` projects and ran "Three futures" on each (load-growth forks; see finding 1). The stage records live on the fork projects, so the shots are of the forks.

- `midway-{guided,expert}-{light,dark}`: fork 2 after its network was edited and saved (one generator's rating): Inputs done, Load / Time base / Reliability / Capacity planning out of date (with reasons), the rest not run.
- `failed-{guided,expert}-{light,dark}`: fork 1, same edit, plus Resilient dispatch failed ("Failed: stopped."), Dynamics and Report not run. The failed attempt was written with the app's own `mark_attempt(…, "stopped")`: the abort route fired after the quick runs had finished, so no real stage was left failing.
- `link-*`: where the links land.

Links, on a fork with all stages done and fresh. Only Reliability (RAM) and Capacity planning are real records; Dispatch, Dynamics and Report were written with `record_stage` (no runner writes them on this template), so those three checks test the link, not a real run.

| Link | Guided | Expert |
|---|---|---|
| Adequacy › | Reliability › Adequacy; Back pill "Back to Results"; Back returns to the stepper | same view; Back pill "Back to Study chain"; Back returns to the stepper |
| Capacity expansion › | Capacity expansion › Build; "Back to Results" | Capacity expansion tab; "Back to Study chain" |
| Dispatch › | Capacity expansion › Operation › Dispatch; "Back to Results" | same; "Back to Study chain" |
| Reports › | Hand-off › Reports; "Back to Results" | same; "Back to Study chain" |
| Control › / Grid-forming › | **nothing happens** (finding 2) | Control › Grid-forming; "Back to Study chain" |

Pills name the stepper in Expert and the Results card in Guided, as the criterion says.

## Findings (not fixed here)

1. **"Three futures" by the default stress members refuses on this template** (time base has partial months in some periods): "The stress futures need whole days covering a whole calendar year in each investment period". The chain run used three load-growth forks (0.9, 1.0, 1.2) instead. Only Inputs, Reliability (RAM) and Capacity planning get records; Load and Time base are skipped, and Dispatch, Dynamics and Report have no runner, so a real chain on this template never reaches "Done" for them.
2. **Guided "Control ›" is inert on every template.** The stepper scrolls to `[data-testid="hub-chapter-control"]` (`StudyChainStepper.tsx:124`), but `ChaptersSection.tsx:136` renders the chapters as `hub-chapter-investment`, `-grid_plan`, `-reliability` and `-operation`; Control is only the operation tile's line `hub-chapter-operation-control`. Nothing carries `hub-chapter-control`, so `querySelector` returns null and the click does nothing, although Dynamics is Done. The unit test mocks the element, so it passes. A fix would point the link at `hub-chapter-operation-control` (shown only when Control is in scope) or add the chapter id.
3. **A done stage opens a view that says "Not run yet".** Capacity planning and Reliability are Done in the chain, but their Results tabs show "Not run yet" (the chain's records come from the fork runs, and the open project holds no solved result). The link lands on the right tab; the tab and the pill disagree.
4. **The stepper hides the link of an out-of-date stage** (by design in the issue), so after any network edit the only way to a stale result is the tabs.
