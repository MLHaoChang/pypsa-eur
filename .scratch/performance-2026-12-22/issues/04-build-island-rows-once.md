# Build the island LP rows without repeated merges

Status: done (#3091)
Type: task

`add_island_rows` (`pypsa-gui/backend/services/solver/island.py:686`) builds each constraint by adding terms one at a time, and each addition merges everything so far. It also takes the same variable slices again for each row (`_row`, `p_store`, `headroom_up`).

## Measured on the staged microgrid

- The function takes 11.3 of 20.6 s in a sampled solve and 52.5 of 91 s in a sampled study.
- Collecting a row's terms and merging once, and reusing slices, takes the solve from 19.0 to 13.5 s.
- Inside the study, row building fell from 41.6 s to 20.1 and 22.5 s.
- The LP matrix hash was identical.
- The staged data centre gains almost nothing here, because it builds few of these rows.

## Done when

- The LP matrix, objective and dispatch are identical on every template that has island rows.
- A test pins that equality.

Size: M. Risk: low. Trial patch: `scripts/apprun/patches.py`, `rows`. Engine code, so the plan goes to the gatekeeper first.

Source: `.scratch/performance-2026-12-22/README.md`.

## Comments

**22 December 2026, GK A2 (3): plan GO with conditions** (performance 04 + 05 + 06 in one PR, one commit each; checked against master 3ec1ec89 and linopy 0.8.0).

> Q2: Not as it stands: the shares need a committed test. A comparison run outside the suite does not count (#1249 M5). See A2.
>
> 04, ISLAND ROWS
>
> A1. The single merge is right. I compared `merge(terms, dim="_term")` with the chain of `+` on flat and period snapshots: snapshot term first, static term first, static only, one term, the same variable twice, whole-number coefficients. All 12 results are identical.
>
> A2. Shares: either the reference rebuilds them on every use, as master does, or a direct test does the job. The direct test has at least three grid-forming batteries of different sizes, one fixed and one sizable, and two periods. It checks exactly, for up and down, that the row without battery s equals the full row less s's own terms, and that no period uses another's shares. The mutants "wrong battery left out" and "share from the first period" must be killed.
>
> A3. The exact comparison also covers a variant with committed gensets, one with fixed sizes only, one with `delta_p_plus` given, and the refusal when a row has no variable (same text). If a shipped template already covers one of them, name it.
>
> A4. Constants keep master's summation order; compare b with ==, not a tolerance.
>
> A5. A shared share or term is never changed after it is built: `_Lin.add` with sign 1 now puts the same object in several rows. State that in the docstring.
>
> WHOLE PR
>
> D1. Before review, put in the body: the hashes you listed, before and after, on the three staged templates, plus the single-year templates for 04. State the machine and the number of repeats beside each timing. Where there is no gain, say so.
>
> D2. After merging master, run the comparison again if #3078 has landed, since it edits the same file.
>
> D3. No stored result, fingerprint, stamp or evidence hash moves. If one does, stop and tell me.
