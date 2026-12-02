<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Range-encode a run's excluded snapshots (run-metrics follow-up)

Status: needs-triage
Model: claude-opus-5-5
Review: GK B + UX
Blocked by: none
Size: S
Type: task

## Problem

AA-25 (`run-metrics/2`) seals the labels of the snapshots a partly converged
AC power flow left out as one run section (`ac_pf_convergence`), bounded by
`MAX_SECTION_BYTES` (16 KiB). At the widest label
(`run_evidence.LABEL_WIDTH`) that is `EXCLUDED_LABELS_PER_SECTION` (562)
labels. A run that leaves out more is refused as
`too_many_excluded_snapshots`, never truncated, so a mostly failed run of a
year of hourly snapshots cannot be cited as checked at all.

## Scope

- Encode contiguous excluded labels as ranges (first, last, step) in the
  section and in the warning slot, so long failed stretches fit the budget.
- The required warning slot's `excluded_indices` contract (AA-13) lists
  labels; decide with GK B whether ranges need a new slot shape and policy
  version, or are expanded on read under a bound.
- Keep the refusal for what still does not fit; never truncate.
- Multi-period runs: the labels are timestep ISO only (as AC branch loading
  names them), so a run whose timesteps repeat across periods is not sealed
  and stays refused as partly converged. Decide whether labels name the period.
