<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 77 Torsional bands: unread resonance, assumed names, plain name for the shaping toggle

Status: needs-triage
Review: GK A
Blocked by: none (DC 08 engine #2995 and UI #3006 are merged)
Size: S
Source: DC 08 (#2995, #3006) follow-ups, collected in the 2026-12-21 status sweep
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

Five small gaps left after DC 08 (torsional bands feed the load-side shaping). Each is independent; one PR can take
all five.

1. **A resonance row with no series-resonance frequency (`f_er`) and no flag leaves `resonance_unread` unset.** The
   band is then read as if its resonance had been checked. A row with neither an `f_er` nor a flag must set
   `resonance_unread` true so the band reads "resonance not read", never a silent pass.
   (`gridspine/static/ssti_uif.py`, `gridspine/drivers/campus_study.py`, `services/solver/load_smoothing.py`.)
2. **`torsional_bands._valid` does not check the assumed names.** It requires `assumed` to be a list, not a list of
   known input names. An unknown or non-string entry passes, and a row can then carry an assumed input the UI cannot
   word. Check each entry against the set of names the engine can emit.
3. **An assumed mode is not named.** When a mode frequency is itself assumed (not read from the machine data), the
   row's `assumed` list does not say so, so the "(assumed ...)" wording of the pass or cut omits it. Add the mode to the
   assumed list and the sentence.
4. **The `torsional_shaping` toggle has no catalogue plain name.** The setting reads by its key in the UI and the
   chat. Add the plain name to the settings catalogue, as the sibling smoothing settings have.
5. **gridspine `bands[].note` text is unchanged.** The note still carries the engine wording. Make it a whole sentence
   in the band-reason words the UI uses (UX 57 wording in #3006), so the Expert table and the export read the same.

## Acceptance

- A band row with no `f_er` and no flag reads `resonance_unread` true (test; hand-mutate the default back, the test fails).
- `_valid` refuses an `assumed` entry outside the known names (test per refusal).
- An assumed mode appears in the row's `assumed` list and in its sentence (test).
- `torsional_shaping` has a plain catalogue name; the catalogue plain-name test covers it.
- `bands[].note` is one whole sentence; the existing band-table tests are updated, byte-equal when no bands exist.
- Release-note fragment. Templates byte-identical, state the before/after.
