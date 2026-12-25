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
