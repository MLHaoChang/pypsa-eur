<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-34 The band pass reads checked, and its note names capacitors plainly

Status: needs-triage
Model: claude-opus-5-5
Review: GK A
Size: S
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2)
Owner decision: GC-SCOPE-1, GC-TEXT-1
Likely files: `pypsa-gui/backend/harness/grid_readiness_calculations.py` (`disposition`),
`gridspine/drivers/campus_study.py` (`ssti_screens_campus`, `no_resonance`), and their tests

**Confidentiality (GC-TEXT-1).** Cite only the public grid code (SAGC / TRGC by SE / NGSA) and generic engineering.

## Why

Follow-up from GC-08d2 (PR #2314, GK A2 OK). GC-08d2 lets the series-resonance row pass when a run's only series
rows are far-side band rows. The row's `project_value` is then the text `SUBSYNC_NO_RESONANCE` ("no series
resonance in the scan band"), and it has no rule.

1. `harness/grid_readiness_calculations.disposition` puts every row with a value that is not a number in its
   `unknown` disposition. The assistant's notes then say "not checked; an input is missing" next to a
   deliberate pass.
2. The engine's band note names the capacitors as a Python list repr: "series capacitor(s) ['SC1'] scanned".
   This predates GC-08d2, and the scorecard and the pack show it as written.

## Done when

- The calculations harness gives a text-valued pass (the GC-08d2 band pass) its own disposition. Its words say
  the run found no resonance to take a margin on, never that an input is missing. A test pins it.
- The band note names the capacitors in plain words (for example "series capacitor(s) SC1, SC2 scanned"), with no
  brackets or quotes. The scorecard and pack tests that pin the note follow it.
