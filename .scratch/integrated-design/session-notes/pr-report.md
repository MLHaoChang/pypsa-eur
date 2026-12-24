Stacked on #3262 (the curve, c6c8d70977a349237af7f66c46f05a06245d48e8), which stands on #3250, #3245, #3228 and batch 11 (#3271). **Merge those first**; until then the diff against master shows their commits too. This PR's own part: `git diff c6c8d70977a349237af7f66c46f05a06245d48e8...HEADSHA`.

## Changes proposed in this Pull Request

The evidence report gets a chapter "Integrated design" for a project with a stored design. **Not visible to users yet:** nothing in the app stores a design so far.

- **It prints what the page says**, in the page's order: the answer with "Reliability goal reached" and "Not validated" first, before and after, what the design adds, cost against reliability with one picture, what is missing and not covered, every assumed input with value and source, the grid checks. The sentences come from `words.view`, the same function the page reads; the chapter compares no figure with a limit.
- **Only a current result has figures.** Out of date, not checkable or from another version: "Not established", with the page's reason.
- **No model writes it.** A drafted report puts a model's sentences in the place of a section's own ones, so this chapter is left out of drafting (`assemble.CODE_ONLY`), and the report page offers no "Regenerate…" for it.
- **The executive summary carries the caveat**, for example "Integrated design: Reliability goal reached. Not validated: no load flow of the outages.", or for a design that is not current "Integrated design: not established." with the reason.
- **A project without a design** has no chapter, and the hash of its evidence stays the same.
- **While the model is being changed**, the design is read again after the change; when that does not end, the report answers "The model is being changed right now", like the chapters beside it.

Also, outside the chapter:

- `docx_writer`, for every table of every Word report: a table with columns on the right no longer splits words in narrow columns; a table over several pages repeats its header on each page and keeps each row on one page; a sub-heading stays with the text after it. Users see this now, so there is a release note.
- `assemble.py`: a site type without the older reliability verdict no longer says "this report has no reliability chapters" beside this chapter. With a current design the line is left out; with one that is not current it is "No reliability verdict for this site type."
- The merge with batch 11 had conflicts in `routers/reports.py`, `routers/report_jobs.py` and `evidence.py`: the figures are now drawn inside `open_project_view`, the design's picture among them.
- `curve.py`, two remarks of GK app from #3262: the key's "(also one that breaks a rule)" now also counts a design that the page leaves out, and there is a test that only designs that can be compared count.

**Bounds:** 500 assumed inputs (the page has 50); what is left out is counted.

### Pictures

Test data. All pages: `.scratch/integrated-design/shots-report/`.

| | |
|---|---|
| ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-curve-1.small.png) | ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-curve-2.small.png) |
| ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-curve-3.small.png) | ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-not-current-1.small.png) |
| ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-check-fails-1.small.png) | ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-check-fails-3.small.png) |
| ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-two-goals-1.small.png) | ![](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/HEADSHA/.scratch/integrated-design/shots-report/report-two-goals-2.small.png) |

Below the first two rows: a grid check that fails, and two goals over three periods.

### Not in this PR

**Before the page is listed** (UX): a design that cannot be read must be named, and no model may change the chapter through a comment on it.

- A stored design that cannot be read gives no chapter and no word about it.
- With several goals, only the first has a picture; each has its table.
- A user can still change the chapter through a comment on it.
- The PDF export already refuses a text that looks like a formula, such as a product named `H$_2$`. The picture prints such a name as it is written; the export of that report is still refused.

### Checks

- **Run locally on the head:** `prepush.sh` (PASS; its two long backend groups were cut off at 600 s without a failure, so they are **not** fully covered), the report and integrated-design tests, `test_assistant_route_parity`, `test_not_via_chat`, `test_packaging_requirements`, `test_hourly_assumption_audit`, the frontend report tests, tsc.
- The hourly audit is green.
- Mutation run on `integrated_design_chapter.py`: 114 planted errors; after new tests, 5 survive, all guards for what the code before them does not produce: a current result without an answer, and a chapter without content or without a reason.
- After UX: 12 more planted errors on the changed lines, all caught.
- My own two-part review (standards, spec) found, among others: a product name with two `$` stopped the whole report, two sentences "For € … more" of different goals read as a contradiction, and a change in flight became a false reason. All fixed and tested.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`: for the tables of the Word report. The chapter gets its own with the PR that lists the page.
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude.)

Session: session_01G7qCunx2hNyejGpc4bR1LY

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunx2hNyejGpc4bR1LY
