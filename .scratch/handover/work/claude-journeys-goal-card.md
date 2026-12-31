# claude/journeys-goal-card

Session `session_01G7qCumW1EjKMH9VUN6b8zK` (builder UVN6b8zK). Task from the coordinator, 31 December: the nightly template journeys in full mode were red on master at "decide: save a goal of 2 h/yr in section 8".

## Finding

The app is not at fault. Commit 6d43e22f moved the allowed shortfall into the card "Goal of the integrated design"; its old places (Guided section 8, Expert solver settings) show the value and a link to the card. The journey still typed into the old field.

## What is done

Only `pypsa-gui/frontend/scripts/template-journeys.mjs` changed. The journey now does what a user does: reads the value in the old place, follows the link to the card, ticks the row where the template proposes no hours, types, waits for the card's check and saves there. The second study run is still asserted to use the 2 h a year, and the Expert edit (3 h a year) is still read back in Guided after a reload.

Proof: full mode, all ten templates, 10 of 10 passed on this branch (31 December).

## Next step

1. PR open; gate: GK (test only).
2. When #3614 is on master: the catch near the top of the template loop (the "once per run" block) should pass `ModeClickLost` on, as #3614's builder asked.
3. Proposal, not built: in short mode run the save-and-show part of the goal step on one template (`eh_microgrid`, about 30 s), without the second study run. It needs no study and would have caught this fault in PR CI.

## Open questions

- Section 8 shows two "Save goal" buttons (the reliability card and the goal card). Passed to UX as an observation.
