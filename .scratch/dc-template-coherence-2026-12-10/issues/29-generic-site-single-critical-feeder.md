<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 29 The generic site template's critical bus has one feeder, so it reads "Not certified"

Status: in progress
Type: template
Review: GK A (adequacy engine), UX (visible verdict)
Confidentiality: SAGC-1. Public standards and generic engineering only.
Source: DC COH 28 (#2781), coordinator decision A on its pilot test.

## Problem

In the generic EH site template (`project_templates/eh_site.py`), the critical bus hangs on one feeder, `critical_feeder`, with 0.005 unavailability and a 72 h repair. Behind that feeder its only own supply is a UPS with minutes of energy (no `eh_bess_role`, so the MC credits it hourly and samples the pocket), which cannot carry it through an outage of hours.

Before DC COH 28, the certification held this site at "inconclusive" under a 43.8 h/yr single-feeder bound (a medium review finding). Issue 28 makes the Monte Carlo sample that outage. Against a 2 h/yr goal the site now reads "Not certified" at about 43 h/yr (CI 27–59 h/yr in the harness pilot). That finding is high severity and stops a Guided run at the result gate.

This is the honest verdict, but the template is a starting point users open. A hospital site that fails certification out of the box on its own feeder design should at least be a deliberate choice.

The harness pilot test (`tests/test_harness_run_eh_site_v2.py`, `_reliable_critical_feeder`, used by every pilot that runs this template to the hand-off) now gives its own site a feeder as reliable as two in parallel, so it checks the hand-off rather than this verdict. `tests/test_energy_hub_critical_feeder.py::test_the_generic_site_template_fails_certification_on_its_one_feeder` pins today's template verdict.

## Owner decisions

| Id | Date | Decision |
| --- | --- | --- |
| EH29-FEEDER-1 | 2026-12-16 | Add a second (N-1) feeder to the critical bus of `project_templates/eh_site.py`, same 0.005 unavailability and 72 h repair each (about 0.22 h/yr by hand). Not a genset or battery, not a description-only change. |

## Options to triage

- A second (N-1) feeder to the critical bus. With 0.005 unavailability each, the pair gives about 0.22 h/yr.
- Supply of its own on the critical bus that the hourly MC credits (a standby genset, or a battery with an hourly role).
- Keep one feeder and say in the template's description that it certifies only with a second supply.

## Acceptance criteria

- The chosen design and its certification verdict against the template's default goal, with the hand check.
- The pilots' feeder patch (`_reliable_critical_feeder`) is removed if the template itself certifies.
- Any verdict or description text the user sees has a UX OK.

## Carried from #2781 (UX 51, non-blocking)

- In the held-certification finding, say "The study did not resolve these hours." once, after the last pocket, not once per pocket.
- In the certification note, write "Its expected hours" when the closed-form list names one feeder.

## Result (EH29-FEEDER-1)

The template's critical bus now has two feeders, `critical_feeder` and `critical_feeder_2`, each from `site_mv`, each sized to twice the critical peak, each 0.005 unavailability and 72 h repair.

Hand check against the template's 2 h/yr goal: the bus is cut off only while both feeders are out, so 0.005 x 0.005 x 8760 h = 0.22 h/yr. That is about a tenth of the goal, so the certification verdict is "pass". The UPS (minutes of energy) cuts this a little further. The pass is pinned by `test_energy_hub_critical_feeder.py::test_the_generic_site_template_certifies_on_its_two_feeders` (upper confidence limit under 2 h/yr), which replaced the one-feeder "fail" test. The pilots' `_reliable_critical_feeder` patch is removed.

The two UX (51) items carried from #2781 are done: "The study did not resolve these hours." once after the last pocket; "Its expected hours" when the closed-form list names one feeder.
