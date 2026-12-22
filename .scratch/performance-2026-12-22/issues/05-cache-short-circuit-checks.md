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

## Comments

**22 December 2026, GK A2 (3): plan GO with conditions** (performance 04 + 05 + 06 in one PR, one commit each; checked against master 3ec1ec89 and linopy 0.8.0).

> Q1: Yes, digest the whole Campus. The five functions read only the campus and `online`; `_sources` walks `campus.units` and only tests membership in `online`, so a frozenset is a safe key.
>
> 05, FAULT TABLES
>
> B1. The cache may only save time, never fail a run. If the campus cannot be pickled, compute without it. Test that.
>
> B2. `island_static_hour` called on its own, without `kept`, works as before.
>
> B3. The shared frames are read only: a test compares them before and after a study of several hours.
>
> B4. Your field test must go red when the key is reduced to the online set alone, and when the pandapower net is left out of the digest. Show both mutants.
>
> B5. A function that raises raises the same error as on master, and nothing is kept for that key.
>
> WHOLE PR
>
> D1. Before review, put in the body: the hashes you listed, before and after, on the three staged templates, plus the single-year templates for 04. State the machine and the number of repeats beside each timing. Where there is no gain, say so.
>
> D2. After merging master, run the comparison again if #3078 has landed, since it edits the same file.
>
> D3. No stored result, fingerprint, stamp or evidence hash moves. If one does, stop and tell me.
