# The mark of a smoothing battery (E6-18): work in progress, no PR yet

On hold until the approved changes are live. Delete this file before the PR.

Done: the setting (`smoothing_tier`, kind "mark", on storage units and stores), the box on both cards, the sizing's note, guide text, catalogue ids and names.

Left:
- `test_smoothing_battery_mark.py::test_the_mark_is_set_and_removed_and_nobody_else_gets_one` fails in its last line: after removing the mark the fingerprint is not the first one. Find out why (perhaps the first save adds columns of its own; then take the first fingerprint after a save without the mark).
- tests in `tests/test_smoothing_storage_unit.py` (one sentence changed), then tsc, frontend tests for the box: hidden, shown, set with a role that doesn't fit, never cleared, sent only when changed, on a store, keyboard focus.
- Does a page show the sizing's note (the intent comparison)? If so, add the links; if not, tell UX that there is no place for them yet.
- Tell UX: a store with its own charger and discharger and no role is named as "could be one by its battery role" too.
- Pictures for UX, release note, prepush, planted faults, reviews: GK A2, second pass, UX.
