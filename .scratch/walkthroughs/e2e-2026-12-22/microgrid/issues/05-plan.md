# Issue 05: plan for the island settings and the campus file

Status: ready-for-agent; partly done (#3167), checked 2026-12-30; left: When a unit setting differs between the island settings and the campus file, the integrated design's off-grid verdict does not name it beside the verdict, and the two 'apply recommended settings' approval cards do not say the last campus run becomes out of date.
Review: GK GridSpine (12), 2026-12-22: go with the conditions below, no second plan round

An edit of the island settings reaches the campus file, so the last grid run reads out of date and a rerun uses
the edit. Hand edits in the campus file are kept.

1. Compare field by field. "Before" is what the old settings would have drawn.
   - The edit does not change the field: the campus value stays, no note.
   - It changes the field and the campus holds the old drawn value: replace it.
   - It changes the field and the campus holds a third value: keep it; name unit, field and both values.
   - It changes `control`: take the block whole, replaced when all its fields equal the old drawing, else kept
     and named.
2. The run records a fingerprint of the settings, and `_stale` pins it. A run with island tables but without the
   record is out of date, with that reason in words. Existing runs show this once; the PR body says so.
3. A run reads the campus file and the settings together, under the settings lock, and passes the settings on.
4. At the run, settings and campus are compared and the differences kept with the run. A limit or requirement
   that differs: the checks held to it read "not judged: two values, a in the island settings and b in the campus
   file", in the summary too. A unit field that differs is named beside the island verdict, with both values and
   which part used which.
5. `campus_island_tuning.apply_settings` and `control_strategy.apply` write both files too, through
   `write_island_files`: reuse it (both files or neither). After each, a droop edit still reaches the campus file.
6. The fast frequency response preset is sized from `p_mw`, which `refresh_ratings` changes without the block:
   never name as a hand edit what nobody edited.
7. `xd_pp` stands on the unit, outside its island block, and follows the same rule.
8. A refused attach keeps out only its own unit. Saving the settings never fails for want of a solved network;
   the reason goes into the notes.
9. `draft_notes.json` holds what the draft skipped: do not overwrite it. A note goes when its difference is gone.
10. The file is written only when something changed, after `check_campus`. Compare values, not text.
11. The edit card names the campus file as changed and the campus run as out of date before the user approves
    (Security (15) sees this part). An edit during a run shows through the pin of point 2.

Tests: droop and RoCoF edits arrive; droop arrives beside a hand-edited current limit, which stays; RoCoF 2 to 0.5
with a hand value of 1 is not judged; a unit missing from the network leaves the others; a change only for a unit
outside the draft makes the run out of date; an undone edit restores the values; every template with island
settings, a split layout and a UPS: saving unchanged settings leaves the campus file alone; no campus file; an edit
during a run; a 100 kW site.

Expected conflicts: #3110 and #3120 in `campus_electrical_service.py`.
