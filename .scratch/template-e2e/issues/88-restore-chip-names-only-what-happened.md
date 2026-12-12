<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Restore chip and withheld verdict name only what happened

Status: needs-triage
Model: claude-opus-5-5
Review: UX, GK A
Blocked by: none
Size: S
Type: task
Source: te 59 item 2, UX (47) note on #2671 and GK A (53) nit @15a43dfb (2026-12-12)

## What to build

Two loose ends in the loops' restore copy (LoopPanel, MarginLoopPanel, `margin_loop_runner`, `coupling_loop_runner`):

1. `restoredWord` (LoopPanel.tsx) returns `restored (${restore})` for any word it does not know. A `base_restore_status` of `raised: …` under `base_restored: true`, or any future word, reads "restored (final)", which says the plan was put back when it was not. Give each word the backend can write its own text, and make the fallback say nothing it cannot know.
2. The withheld verdict and chip always say "your network was edited during the run". `final_apply_allowed` also withholds on a changed solve sidecar (a save) and on an unreadable basis (`study_basis_changed` is None). Name the cause only where it binds (GK A (52) ruling 1): an edit when the revision moved, a saved solve file when the sidecars changed, "could not confirm the project is unchanged" when the basis is unknown.

## Acceptance criteria

- [ ] `restoredWord` has no branch that prints "restored" for `raised: …` or an unknown word; a vitest pins each word.
- [ ] The withheld record carries its cause, and the verdict and chip name that cause; one backend test per cause (revision, sidecar, unknown basis) in margin and coupling.
- [ ] UX re-OK on the copy.
