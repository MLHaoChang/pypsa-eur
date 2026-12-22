# Compute the short-circuit tables once per set of online units

Status: needs-triage
Type: task

The island checks compute five tables for every hour and case, though they depend only on which units are online: `island_fault_levels`, `relay_check`, `unbalanced_fault_levels`, `earth_reference` and `earth_fault_relay_check`. Of 66 to 90 calls to each, only 3 to 6 were distinct.

## Measured

- Staged microgrid, this change alone: grid run 67 → 58 s.
- With issues 03, 04 and 06 as well: staged data centre 60-62 → 46-51 s, staged hydrogen 73-80 → 60 s.
- All grid-run CSV files were identical.

## Done when

- The cache lives inside one run and is keyed on everything the functions read, not only the online units. A test changes each input and sees a new calculation.
- Every grid-run file is identical on the staged templates.

Size: S. Risk: a cache that outlives the run or an edited campus would give wrong results. Trial patch: `island`. Engine code: GK A.

Source: `.scratch/performance-2026-12-22/README.md`.
