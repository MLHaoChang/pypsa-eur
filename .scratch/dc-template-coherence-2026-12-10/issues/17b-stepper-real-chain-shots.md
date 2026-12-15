<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study chain stepper: shots on the staged template after a real chain run

Status: ready-for-agent
Blocked by: 01, 17 (PR #2733)
Type: enhancement
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17](17-study-chain-stepper-in-results.md), last acceptance criterion.

## Problem

PR #2733 was built in a container with no app environment, so its shots show the stepper on a mocked chain response. The criterion asks for shots on the staged template after a real chain run.

## Acceptance criteria

- [ ] On `eh_datacenter_staged` after a chain run (01), shots of §10 Results in Guided and Expert, light and dark: a chain mid-way (done / out of date / not run) and one failed stage.
- [ ] Each done stage's link opens the view the stage map names, and the Back pill names the stepper (Expert) or the Results card (Guided); note any link that lands elsewhere.
- [ ] Guided: the Dynamics "Control ›" link scrolls to the Control chapter (it does nothing when the chapter is not rendered; UX (50) note).
- [ ] Only `.small` copies are committed (`scripts/coord/shots.sh`).
