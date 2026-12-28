<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-22: Both sizing loops ignore the project's common-cause groups and maintenance windows

Status: ready-for-agent
Rank: A
Area: E4, sizing loops

**What is wrong.** The Monte Carlo run on the Reliability tab draws the project's common-cause groups and maintenance windows. Both sizing loops leave them out and only note "stored, not modelled here". They can call a goal met that the tab's run then misses.

**Fix.** The loops use the run's own functions (`mc_loop_runner.project_outages`). A group that names equipment that is gone stops the loop with the run's message. An edit of the groups or windows makes a loop's result out of date.

**Tests.** The loop simulates the same fleet as the tab's run, with a group and with a window, with and without a grid behind a link. Windows that break the goal end a loop's "met".
