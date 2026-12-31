## Changes proposed in this Pull Request

**On top of #3177 and of the PR for E1-22.**

A split battery (cells, charger, discharger) with size limits per period is solved as one asset per period. The rows that hold its parts together still named the project's own three assets, fixed at 0 then. The solve could build a discharger without cells, or had no solution.

- **Three rows per period** (`services/solver/split_storage.py`): the power tie, the hours and the C-rate, on the sums of the assets that stand in that period. Periods with the same assets share their rows. A battery without such limits keeps its rows and their names.
- **A part that is missing in a period**: without cells only the power tie holds there. The checks before the run and the run's log name it: "no storage in 2040: its cells have reached the end of their life". A part that stands at size 0 is not missing and keeps all rows.
- **Period by period**: what is already built enters as a fixed number. A difference within 1e-3 MW (MWh) or 1e-5 of the size counts as 0; below 0.1 MW the limit is 1 % of the size, because a supercapacitor holds a few kWh. Sizes that break a limit beyond that stop the run with the battery, the period and the limit.
- **After every such solve** the stored sizes are checked against the three limits. A plan that breaks one is an error, not a result.
- **Still refused, by name**: such a battery with the smoothing or backup reserve, the converter's reactive power oversize or the grid-readiness sizing limits.

**Shipped templates: no change.** None uses limits per period.

**Stored plans and studies.** A plan of a project with such a battery reads out of date (`solve_rules.RULES`, "split_storage_per_period"). Its reliability studies already do since #3177: any limits per period on a link or a store reach them, and since then such a battery was refused.

## Tests

- `tests/test_split_storage_stages.py`: the engine review's cases and 12 random sets of limits, each solved over the whole horizon, period by period, and period by period with a look ahead, and checked per period on the stored sizes alone; cells that retire while new ones stand; a period without cells; a part at size 0; a chain of three periods with a small difference; short peaks that press on the minimum hours or the C-rate; a look ahead at cells not decided yet; sizes that cannot hold; the check after the solve; the three refusals.
- Each of these faults makes a test fail: no tie, no minimum hours, no maximum hours, no C-rate, retired cells counted, rows for the first period only, a part held at 0 in a look ahead taken as built, no rule for small remainders.
- `scripts/coord/prepush.sh`: PREPUSH_RESULT

Release note: `doc/release-notes.d/claude-split-battery-per-period.md`. Issue: `.scratch/engine-check-2026-12-22/issues/e1-21-staged-split-battery-does-not-hold-together.md`.

Session: session_01G7qCunu65TwcJf3FSH2pXE

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunu65TwcJf3FSH2pXE
