# The PR that lists the pages (branch claude/integrated-design-listed, on #3397)

## UX's answer, 25 Dec (A in all three)
1. Goal: own card under today's Goal card, title "Goal of the integrated design". One stored value has one place to
   edit: today's card shows each shared value (hours without power; CO2 limit if it is the same stored value) as a line
   with its figure and a link: 3 h a year · Change it in “Goal of the integrated design” >. The link jumps to the
   field and focuses it, and so do the existing "Change" links in the reliability pages. The rest stays. Where the
   integrated goal can't be used, today's field stays editable. One line under each title: what the goal is for.
2. Run: own card under today's Run card. Each starts with a sentence: when to use it. Buttons "Run the reliability
   study", "Run the integrated design", never "Run" alone. While one runs, the other says what it waits for.
3. Results: first tab in Reliability, both modes, always listed; without a run it does not open by itself, says in two
   sentences what the run answers, links to section 9. Out of date: the tab says so.
4. Summary: the line only with a result, "Out of date" first.
5. Header Run unchanged; its tooltip says that it doesn't start the integrated design.
6. (a) every assumed input reachable, on the page or in the report (#3245); (b) unreadable design named in the report,
   no change through a comment (#3283); (c) unsaved changes warning, site type by its name (#3313); (d) a left-out
   product says what to do, "proposed goal" not for the user's own value, "its load takes electricity" clearer (#3345);
   (e) release note.
7. Pictures: section 8 and 9 with both cards, tab without run and with result, Summary line; Guided and Expert, 2 dark.

## Done locally
(b); "as first sized"; doubled check reasons; count first; "Critical bus"; quotes of "3 more products"; _in_3d.

## Split in two (25 Dec)
- PR 1: claude/integrated-design-ready (worktree $S/list), on #3397: what needs no page. (a), (b), (d) and the site type by
  name are done (UX OK #3345 @b384c822 confirms (d)). UX's own words for the critical bus still to take over.
- PR 2: claude/integrated-design-listed (worktree $S/show), on PR 1. Plan:
  - `useSharedGoal`: the goal page has the row lole/all_load//any or co2/site//any -> GoalCard and Solver settings show a
    line with a link instead of the field; a value handed over by an Improve card keeps the field.
  - store `designGoalRequest` (row id): IntegratedGoalView brings the part up and focuses the input; `openGoalNow`
    ('goal' block) leads there when the row exists.
  - Expert: own tab in Solver settings (`simparams`); Run card in IssuesPanel under Findings.
  - Unsaved changes: kept per project in a store, a toast on leaving, beforeunload, and a line on the Run card.
  - Tab id `integrated_design`: resultTabs, groups (card reliability), Results.tsx (VALID_TABS, compare map, group click
    must not open it without a result), RESULTS_TAB_ENUM, result_views + golden; harness README first.
  - Summary line under the header, "Out of date" first. Header Run tooltip. Release note. Pictures.

## Found while reading (25 Dec): a third PR in between
A result tab must be in RESULTS_TAB_ENUM (resultTabs.test.ts), and each id there needs a ResultView that reads through a
real read tool (test_result_views.py). There is no chat tool for the design yet (issue 01-read-the-design-in-chat). So:
1. claude/integrated-design-ready; 2. the assistant's read tool with its ResultView (card reliability), harness README first,
drops the read route from not_via_chat; 3. the listing.
- The design has its own lane in the solve queue: it waits for another design only, never for a study, and no study waits for
  it. So "the other says what it waits for" = nothing to wait for; check with UX: "You can run both at the same time."

## State on 25 December 2026 (stopped by the coordinator: usage limit, go on only when told)

Three stacked branches, pushed unfinished, no PR opened:
1. `claude/integrated-design-ready` (on #3397), 2. `claude/integrated-design-chat` (on 1), 3. `claude/integrated-design-listed` (on 2).

Done: two-part review of all three (standards and spec); every finding fixed or judged, each fix in 3 with a test.
Pictures from the real app in `.scratch/integrated-design/shots-listed/` (3); the result in them is the page's example file.
1: whole frontend suite 14,009 passed, 3 time limits under load (AppHeader.save, Prices), all pass alone.
2: assistant tests 4,790 passed; 5 failures in test_harness_provider_parity because `requests` is not installed here.
3: frontend tests of the touched areas pass, tsc clean before the last small commit (narrow panel, chip text; its 96 tests pass).

Not done, in this order:
- `tools/three.sh`: prepush, copy guard and extra tests of 1, 2 and 3, then tsc and the whole frontend suite of 3
  (it was started and stopped; no result). The scripts expect the worktrees `list`, `chat` and `show` in the scratch folder.
- Mutants per PR; survivors go into the PR text.
- Draft PRs in this order. Say in 3: the headroom limit in test_result_views went from 3300 to 3400 (budget 3600); nothing
  waits for another run except for a running solve; the intro of the old goal card changed (guide `hub_goal`).
  Say in 2: a long part of the tool's answer (`inputs`, about 5,400 characters in the largest example) is cut by the
  chat's own limit of 4,000, not by `more`.
- Reviewers: 1 UX, GK app, second pass; 2 Security, GK app, second pass; 3 UX, GK app, second pass. 3 lands after batch 50.
- Pictures again with `tools/listed.mjs` and `tools/shots.mjs`: vite must run on port 5173, the API refuses other origins.
