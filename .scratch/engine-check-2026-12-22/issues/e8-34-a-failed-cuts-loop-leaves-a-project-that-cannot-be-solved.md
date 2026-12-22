<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-34 (C): when the cuts loop fails, its cuts stay and every later solve fails

Status: needs-triage

**What is wrong.** The loop writes its cuts to the project, then solves. When no design can meet them, the job ends "failed: infeasible". The cuts stay in force, so an ordinary solve afterwards is infeasible too. The job's error does not say that cuts are still applied, or that taking them back repairs the project.

The proposal causes it: the estimate ignores the battery's own size limit. It offers "add 373 MW" for a battery that may be 60 MW at most.

**Numbers** (`harness/e8_cuts_infeasible.py`, hub of the suite's end-to-end test, battery limited to 60 MW):

| Step | Result |
|---|---|
| Plain solve before the loop | 21,938 EUR |
| Loop | infeasible, 6 cuts applied, trial 1 "not finished" |
| **Plain solve after it** | **infeasible** |
| Plain solve after taking every cut back | 21,938 EUR |

**Lines at fault.** `services/campus_island_cuts.py` `apply_loop`: only `RequesterViewOnly` puts the files back. `services/solver/island.py` `cut_estimates`: no look at the largest allowed size.

**Fix.** On a failed solve put the files back as for a lost permission, and say so. Mark a cut whose estimate exceeds the limit as not applicable, with the reason. Test: the table above.
