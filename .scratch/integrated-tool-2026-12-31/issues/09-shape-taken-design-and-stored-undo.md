# Shape: taken design and stored undo

Status: ready-for-agent
Blocked by: 01, 04

Package A1 of `../plan.md`, step 2 of its order. Builder track: **Shapes**. Led by: planning lead. Reviewed by: GK A2, SP18, Security when it reads a saved project.

## What

"Use this design" as a layer of its own with what it fixes; one stored undo for all shapes; what cannot be undone says so first. With one read tool and one proposal card for the assistant. Reads today's stores only: no moved field and no new store, except one undo record per project on disk (the stored undo itself; planning lead, 31 December); those come with the package that switches. Before and after for all templates only where an engine reads from it. No proposal card: a read tool is enough. The stored undo and a reader of what was taken; the separate layer comes with B6. Designs taken earlier read "taken, cannot be undone". After #3583.

## Done when

No figure changes: all templates give the same result before and after. Old projects open without repair.

## Plan answered (planning lead, 31 December 2026)

GO, with GK A2's and Security's conditions and these. Not started, no PR.

1. The stored record restores more than the input fingerprint sees (coordinates, positions on the plan, names, notes in `meta`). Each of these either counts as a later change or keeps the user's value; one test per kind.
2. The exact fingerprint survives save and reopen, shown for every template; otherwise take the inexact one (`note_of` uses it) and say why.
3. Compare with `recorded=`, so that an update of the app doesn't read "the project changed since".
4. After an ordinary undo the shape reads "not taken", after a redo "can be undone" again. An older restored version never matches by accident: compare `stored_at` and `at` too. A record without a take (crash) reads "not taken".
5. Later changes refuse the undo; an ordinary solve doesn't (test: full, stage by stage, units in vintages).
6. **Record too large or disk full (settled as GK A2 asks):** the take goes in, and the list says beforehand that it can be undone only in this session. If no undo at all can be kept, the take is refused as today.
7. **The sentence `UNDO` in `take.py` (settled as GK A2 asks):** changed in the same PR, because it becomes untrue. It promises only what the user can do: no button for the stored undo is named before task 53 brings it.
8. The undo clears results; its answer says so before it runs.
