<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Run-metrics partial-convergence warnings (run-metrics/2)

Status: done
Model: claude-opus-5-5
Review: GK B + UX
Blocked by: none
Size: M
Type: task

## Problem

AA-13 (#1831) added the required warning slot (receipt policy "5") and emits it
from one profile only, `ac-branch-loading/1`: a window with a non-converged or
unknown AC power-flow snapshot keeps an `ac_pf_convergence` warning slot first in
`result_slots`, whatever metrics are asked.

The run-level key results (`run-metrics/1`, `harness/assurance_shapes.py`) do
not warn when the run they summarise only partly converged. GK B4 dropped this
from AA-13 (its slice S2): adding a warning to `run-metrics/1` would change a
reviewed contract, so it needs a new `run-metrics/2` input and profile version.

## Scope

- Decide which run-level sources count as partial convergence (AC power flow
  after LOPF, and any others the run manifest records).
- Add `run-metrics/2` that emits the required warning slot from AA-13, leaving
  `run-metrics/1` as it is; additive contract snapshot only.
- Test first: a partly converged run keeps its warning slot whatever metrics are
  asked, and `request_complete` stays false. Kill a mutant that drops it.
- Browser: reuse AA-13's warning row and `WARNED_LABEL`; UX review.

## Outcome

- Sources: the run manifest records one run-level convergence source, the AC
  power flow after LOPF (`ac_pf_converged_count` / `ac_pf_total_snapshots`). A
  non-optimal LOPF is sealed `failed`, and no other convergence is recorded.
  Partly converged = both counts valid, 0 <= k < n. "Not known to have
  converged" stays refused: it has no snapshot labels to name.
- `publish_foreground_run` seals an `ac_pf_convergence` section (counts + the
  labels of the snapshots that did not converge) for a partly converged run.
- `get_run_evidence` on such a run (section matching its counts) is captured
  as `run-metrics/2`; one that leaves out more than
  `EXCLUDED_LABELS_PER_SECTION` (562, the widest labels the 16 KiB section
  holds) is refused as `too_many_excluded_snapshots`, never truncated
  (follow-up: issue 50); every other run stays `run-metrics/1`
  byte for byte, and section/compare reads stay strict. The receipt is policy
  "5" with the `ac_pf_convergence` warning slot alone in `result_slots` and
  `request_complete` false.
- Tests: `tests/assurance_acceptance/test_p5_run_partial_warning.py`;
  browser: `CheckedEvidenceCard.test.tsx` (AA-25 case); shots in
  `.scratch/assistant-assurance/shots/aa25/`.
