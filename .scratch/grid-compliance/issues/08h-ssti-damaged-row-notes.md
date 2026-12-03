<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-08h SSTI notes: a damaged row reads the one plain line

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: GK A
Blocked by: GC-08g
Size: S
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A for the GC-08 note contract)
Owner decision: GC-TEXT-1, UX-RULES-1122
Likely files: `pypsa-gui/backend/services/adequacy/grid_readiness.py`, `pypsa-gui/backend/tests/test_grid_readiness_ssti.py`

**Confidentiality (GC-TEXT-1).** Cite only the public grid code (SAGC / TRGC by SE / NGSA) and generic engineering.

## Why

GC-08g moved the UIF and series-resonance disagreement and unreadable-value notes to `_ssti_unchecked`. Three
damaged-output notes still show raw column keys (such as `f_comp_hz`) on the card. GK A2 asked for them to join.

## What to build

1. The UIF row's "worst row has no <columns>" note, the series-resonance row's "least-margin row has no <columns>"
   note, and the "wrote no torsional margin for a series resonance" note read through `_ssti_unchecked`. The cause
   stays in the log and the tests.
2. Leave alone (GK A2): the profile-moved note (the user re-runs with the current profile) and the "not
   evaluated" notes (they carry the engine's reason, which inputs change).

## Done when

- Those three notes read the one plain line, each test that pins one asserts the line and the logged cause, and
  GK A OKs the text.
