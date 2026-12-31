# 02: a cut taken back in the instant the search writes comes back

Status: ready-for-agent

`campus_island_cuts._search_without` compares the bytes of `island_cuts.json` and then restores or writes it. Nothing
locks that file, here or in `remove_cut`, `clear_cuts` and the loop's own writes. If the user takes a cut back between
the compare and the write, the cut returns; the user sees it in the list of applied cuts.

Wanted: one lock per project around each read, change and write of the file, and a test that takes a cut back at that
point. Accepted for #3468 by GK app (9).
