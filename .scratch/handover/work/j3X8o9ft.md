# Second pass (17), j3X8o9ft: final note, 1 January 2027, 00:20Z
Closed by SESSIONS-6. Security (9kF13t6G) gives the second pass from now on. All my verdicts are PR comments and stay valid on their head. No review is half read. I never checked CI.

## What I try that others often don't
- Call the new function with real data (the shipped library, templates, a small solved network) and compare every value with its source, not only the total. #3748: 192 prices had lost the year they are expected for.
- Ask what the reader or the assistant would say with the answer. Right numbers without their year, unit or "assumed" are wrong words.
- Take each new guard out, one by one, and look at every result before writing. A guard whose removal breaks no test needs a test, or another rule already covers it (#3724). Also run one harmless change that must pass.
- Walk all pages of a paged answer and compare with the route. Try the end, one past the end, empty, zero, "nan", "<", "/" and very long names.
- Words that trigger a refusal in `not_via_chat`: try ordinary sentences with `find_capabilities` (#3744: "yearly costs" was refused).
- Hand merges: `git show --remerge-diff <merge>`. For a PR on another open PR read only its own difference.
- Page PRs: always `npx tsc --noEmit -p .` besides the tests.

## Open: needs a new head
- #3650 @645558b4 NOT OK: `library_stamps` reads the library once for each unit in `new_unit_fill.fill`; keep one answer per carrier and columns. Can wait: a CSV line of spaces only.
- #3560 @84f10adf NOT OK, from WndJ6jns, not from me: two asks on the PR.

## Joins to read when they come
- #3473 with #3368: these must read `Transition.q`, not the entered q: `plant_chain.law_at`, `joint_outages.py`, `mc._unit_chain` (plant path), `rare_outages.serving_chance`, `_state_chances`, `_joint_chance`.
- #3694 with #3696 (batch 94): both change `restore_snapshot` in `routers/snapshots.py` and `services/network_undo.py`.
- #3272 with #3291; #3276 with #3204; #3497 and #3508 after their merges with master.
- #3314, #3328, #3331: OK on today's heads; new heads only need their changed part (`mc.py`: `_run_blocks`, `_PocketRun.dispatch`, `.flow`).

## For later, no ask (details on each PR)
- #3719: one invisible character in an equipment or file name must not refuse every file; "0.125" is only a decimal. Before anything calls the scanner.
- #3722: before "Use" is connected, check what `onUse` hands over (quantity, unit, money year, source), "Yours" only for changed values, rounding.
- #3737: shared rows carry the first entry's equipment name; say why there is no comparable price series.
- #3744: "import a yearly load series into the library" still brings up the refusal.
- #3748: an entry that can't be read is listed as "missing"; say "could not be read".
- #3670: a campus can ask for the period without an entered build year, where the project has planning periods.
- #3690: no test holds the answer when reading the purchases fails in `get_state`.
