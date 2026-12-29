<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-64 In a solve in one piece, a unit built in a later period counts as running before it is built

Status: needs-triage
Rank: B (proposed)
Found by: gatekeeper A, in the review of #3482 (E1-36)

PyPSA's `up_time_before` is 1 by default: every on/off unit ran in the hour before the study. In a solve of all periods in one piece, PyPSA counts that hour also for a unit whose build year is later. Its minimum up time then forces it on in its first period.

**Case:** two periods of 24 hours. A 10 MW unit is built in the second one, costs 200 per MWh and must run at least 30 hours once it starts. The load is 8 MW, and power can be bought at 100. The unit is forced on in all 24 hours, although buying is cheaper.

E1-38 fixed this for candidates whose size the solve chooses (`services/solver/candidate_start.py`). It leaves a unit with a size of its own as the user typed it. E1-36 fixes it for solves period by period and in windows (`services/solver/window_state.py::before_study`).

**Do:** let every on/off unit that is not in service in the first hour start from standstill, in every kind of solve. Plans that this can change must read out of date.

**Done when:** the case buys its power, and gives the same result in one piece and period by period.
