## Since the first review (taken over by a new builder session)

**The UX review's three asks, all on the notes**

1. Warn: the note now says in words what the study proposes before the entry to copy, names the view as the page does, and ends with a sentence of its own: "The site needs more compensation. The study proposes a capacitor bank of 10.9 Mvar in 1 step. To include it, open the campus file on the Grid study page in the Text view, add this line under "campus": compensation: […] Then run the campus study again." The other kinds read "a STATCOM of … Mvar", "a shunt reactor of … Mvar" and "2 shunt reactors of … Mvar each". With a list that exists already: "add this to its compensation list: …".
2. A study without any solved hour says so once: "No hour of the campus study has a load-flow solution."
3. Another limit: "The last campus study was held to another reactive limit than this grid code sets. Run the campus study again."

**The red check** (`test_every_unguarded_third_party_import_is_pinned_for_the_build`): the proposal imported a gridspine module outside the guard its caller has. The caller now imports it inside the guard and hands it over.

**Merge of master**, by hand in four files, both sides kept: `grid_readiness.py` (master's `study_corrected` beside this PR's `campus_outdated`), `campus_compliance.py` (`own_exchange` beside master's `cut` hours), `pilot_evaluation.py` (30 rows now: one passes, 29 are not checked, the reactive row among them before any campus run) and the digest test (the two scorecard digests follow the row; the chapter digests are master's).

**Tests run on the merged head, all passing:** `test_reactive_range_from_the_campus_study.py` (with new cases for the three texts and for the proposal's words), `test_grid_code_byte_identity.py`, `test_packaging_requirements.py`, `test_pilot_evaluation.py`.

**Still open:** it lands after #3269, as before: without it the wind and solar template reads a false pass. No gatekeeper verdict yet. The nine-template table above was made before the merge and is not repeated here.
