Status: ready-for-agent; partly done (#3309), checked 2026-12-30; left: Critical hours now have words, but a dash is still used instead of the dot and an empty Short circuit table still shows only headings.

# Electrical design results: raw reason keys, and an empty Short circuit table

`pypsa-gui/frontend/src/pages/CampusElectricalPanel.tsx`, `ResultsSection`.

1. **Critical hours** prints the engine's reason keys after an em dash: "2030 · h158 — max_consumption_mw".
2. **Short circuit** shows table headers with no rows when the run has no fault levels.

## Acceptance

- [ ] Each reason key in `gridspine/ranking/campus.py` and `select.py` has words, and a test fails when a key has none
- [ ] "·" separates the hour from its reason
- [ ] With no fault levels, one sentence replaces the empty table, with a test

Found by UX (58), checked in the code by UX (59) on 2026-12-22; not seen in the running app. Start after #3037 merges: it changes the same page.
