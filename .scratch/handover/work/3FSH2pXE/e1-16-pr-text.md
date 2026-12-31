## Changes proposed in this Pull Request

**On top of E1-14's PR.**

The investment case compares the project with the site as it stands today. That site was solved under the project's own CO2 limit, minimum renewable share and minimum clean energy share. Without the investment it often cannot meet them, so it switched load off, and the project was credited with that load at the value of lost load. In one example the NPV read € 154 m instead of € 2 m.

- **The comparison leaves the three climate targets out** (`services/results/baseline.py`), also a CO2 cap typed as a network constraint. Physical limits stay: the grid connection, the island rows, energization. Owner decision CASE-TARGETS-1.
- **The case says so**: "The CO2 limit of the project does not apply to the site as it stands today. The comparison assumes that the site may go on as it is."
- **Load that the site leaves unserved** is named with its true cause (the connection is full in those hours, or plant and supply are too small) and its value a year. Load that the project leaves unserved and today's site serves is named too, against the project.
- **Stored cases** of projects with such a target read out of date (`case_rules`, "targets_left_out").

### Shipped templates

No template has one of the three targets. Measured on this branch without and with the change: NPV, IRR, investment and every asset's cost are the same in all nine investment cases, and no note is added.

## Tests

- `tests/test_comparison_without_targets.py`: the compared site is the same with and without a target; a limit that the plan nearly meets hardly moves the NPV; all three targets leave the comparison and nothing else does; the cause of unserved load; the sentences.
- `InvestmentCaseView.test.tsx`, `financeModel.test.ts`: the notes and the out-of-date reason.
- `scripts/coord/prepush.sh`: PREPUSH_RESULT

## Not covered

- The NPV without the unserved load is not shown beside its note yet.

Release note: `doc/release-notes.d/claude-comparison-without-targets.md`. Issue: `.scratch/engine-check-2026-12-22/issues/e1-16-comparison-site-held-to-the-climate-targets.md`.

Session: session_01G7qCunu65TwcJf3FSH2pXE

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunu65TwcJf3FSH2pXE
