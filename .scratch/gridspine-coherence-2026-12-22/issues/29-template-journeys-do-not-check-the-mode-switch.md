<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 29 The template journeys do not check that the mode switch took effect

Status: needs-triage
Size: S
Review: none beyond the usual
Source: CI on #3092, 2026-12-22, job 157784840155
Evidence: the failure screenshot shows Guided after the click on "Expert"; two local runs of the same journey on the same commit passed

## What

`chooseMode` in `template-journeys-lib.mjs` clicks "Guided" or "Expert" and goes on. In CI the page was still in Guided after a reload and the click, so "Results > Operation: Run the solve without a location …" looked for a sidebar row that Guided does not have. It looped for 661 s and ended with "locator.click: Timeout 30000ms exceeded", which names neither the mode nor the row. What swallowed the click is not known.

## Fix and acceptance

- [ ] `chooseMode` waits until the button reads `aria-pressed="true"`, and fails with the mode's name if it does not
- [ ] It does not click again without saying so: if the app itself drops the click or goes back to Guided, that is a bug to file, not to hide
- [ ] The step fails within a minute when the Results row never appears

## Files

`pypsa-gui/frontend/scripts/template-journeys-lib.mjs`, `pypsa-gui/frontend/scripts/template-journeys.mjs`
