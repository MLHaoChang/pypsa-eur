<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-02 The AC loss totals include hours whose power flow found no solution

Status: fix in #3152 (open)
Rank: A
Size: S

**What.** After an hour that did not converge, PyPSA leaves the last trial values in the flow tables. The loss summary adds them as real losses, or, where they are NaN, counts the hour as 0 MW while its demand stays in the denominator. The code assumes they are always NaN ("For lines that didn't converge the snapshot will contain NaN").

Four hours, one line, three at 60 MW (2.65 MW lost, 4.42 %), the fourth at P:

| P | Converged | Engine: total | Engine: share of demand | `validity.complete` | Right |
|---|---|---|---|---|---|
| 110 MW | 4 of 4 | 21.9 MWh | 7.55 % | true | same |
| 120 MW | 3 of 4 | 4.8e33 MWh | 1.6e33 % | **true** | 7.95 MWh over 3 hours, 4.42 %, 1 hour not solved |
| 150 MW | 3 of 4 | 7.95 MWh | **2.41 %** | false | 4.42 %, 1 hour not solved |

The first wrong row is plainly absurd; the second looks right and is about half the real share. The screen reads neither `validity` nor the convergence list beside these figures.

**Who sees it.** Results › Load Flow › Transmission losses, and "LP-modelled vs real losses", which compares the optimisation against this total.

**Line.** `pypsa-gui/backend/services/results/losses.py:128-141` and `_branch_loss`; `frontend/src/pages/results/LoadFlow.tsx:919-993`.

**Reproduce.** Two 110 kV buses, line r = 6 Ω, x = 40 Ω, load P + j20 Mvar, `run_ac_pf_stage`, `compute_losses_summary(source="ac_pf")`.

**Fix.** Mask every snapshot whose `ac_pf_convergence_list` row is not True, in losses and demand alike, and name the hours left out beside the total (`loadflow_summary` already masks this way).

**Test.** The table above.
