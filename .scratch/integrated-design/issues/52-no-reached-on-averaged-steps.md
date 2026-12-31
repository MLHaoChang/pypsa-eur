<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 52 A goal can't read "reached" on averaged time steps

Status: ready-for-agent when the time-step PR (branch claude/fine-step-weights) and #3583 are on master
Size: S
Blocked by: the time-step PR, #3583
Review: GK A2, SP18
Source: planning lead's condition on the time-step plan, 31 December; its builder found that `integrated_design/reliability.py` shows no note on the time steps beside its hours. Read in code, nothing run

## What is wrong

A project may calculate in steps of 3 h, 6 h or a day while its uploaded load is hourly. The time-step PR then uses the mean of each step. A mean is never above the highest hour, so the hours without supply come out too low, always in the same direction. The Monte Carlo study says so beside its figure; the integrated design doesn't and can read "reached".

## Wanted

1. When a series the reliability figure reads was averaged, "reached" becomes "not decided". The reason names the step and the highest load, averaged and uploaded, in MW. The test for "was averaged" is the one from the time-step PR, never a second one. For loads it is `services.user_timeseries.averaged_load_peaks(n)`: (highest averaged MW, highest uploaded MW) or None. It speaks of loads only. An averaged availability (solar, wind, `p_max_pu`) hides the calm hours in the same direction, so it counts too: extend that function's module for it, with the lowest value of the step and of the upload, and test a site where only the availability was averaged.
2. "Not reached" stays: a goal missed on the better-looking figures is missed on the hourly ones too.
3. The hours without supply before and after stay visible, with the note beside them, also on the Run page, in Results, in the report and in what the assistant reads.
4. The check before the run says it as well, so that nobody waits hours for "not decided". It doesn't block the run. The next step it names: calculate in hourly steps.
5. Steps longer than 1 h without a finer series behind them: nothing was averaged, so the verdict stays and the note says how long the steps are.
6. Results stored before read as out of date only where a series was averaged.

## Values that must come out

A load of 10 MW with one hour of 16 MW a day and 12 MW of supply that never fails:

- hourly: 1 h a day without supply; a goal of 0 h is not reached;
- in daily steps: highest load 10.25 MW, 0 h without supply; today "reached", then "not decided", with 10.25 and 16 MW named;
- the same load uploaded as daily values of 10.25 MW: verdict stays, with the note on the step.

## Templates

No change where the project's step is the step of its data. The PR lists the step of each of the nine templates and shows that no verdict moves.

## Not in it

Reading the original hours in the reliability engines: B5 a of the one plan (`.scratch/averaged-step-peaks/issues/01`). When that is built, this rule goes out for each study that reads the original hours.
