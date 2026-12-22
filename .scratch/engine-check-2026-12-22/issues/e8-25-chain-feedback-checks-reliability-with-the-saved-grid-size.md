<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-25 (A): the chain feedback loop checks reliability with the saved grid connection, not the planned one

Status: needs-triage

**What is wrong.** After a full-year pass, or once the sizing loop has frozen it, the grid transformer has a fixed size. The feedback loop hands the reliability check only the sizes of assets that are still extendable, so the transformer is missing. The check then reads the size that the project's last solve left in the saved file. The full-year pass is on by default.

**Numbers** (`harness/e8_chain_ram.py`, single-year data-centre template with a sized grid link, target 99 %):

| Saved size | Planned size | The loop's check | Same check with the planned size |
|---|---|---|---|
| 58 MW | 10 MW | 99.44 %, **pass** | 87.97 %, **fail** |
| 58 MW | 30 MW | 99.45 %, pass | 87.98 %, fail |
| never solved | 63 MW | 87.98 %, **fail** | 99.45 %, **pass** |

Second route, by hand, without the balance-of-plant blocks. The site needs 37.9 MW; four gensets of 10 MW are each out 3 % of the time, the grid link 0.2 %, the site transformer 0.5 %. A 63 MW link gives 0.995 x (1 - 0.002 x (1 - 0.97^4)) = 99.48 %; no link gives 0.995 x 0.97^4 = 88.09 %; a 10 MW link needs three gensets with it, 98.96 %. So 10 MW misses 99 % by the exact count too.

The 87.98 % at 30 MW is on the strict side on purpose: the app does not credit gensets on one fuel line beside a grid connection that covers part of the load (its issue 55). The exact count there is 99.48 %.

**Effect.** The loop can end "converged" on a plan that misses its target, or run its rounds and end "ram fails" on one that meets it. The firm floor it hands to the next round is wrong in the same way (10 MW instead of 62.7 MW in the third row). Users reach this loop only with PR #3059, which is open.

**Lines at fault.** `services/study_chain/feedback_template.py`: `capacities` skips assets that are not extendable; `fixed` writes `p_nom` but leaves the old `p_nom_opt`, which `copt.solved_capacity` reads first.

**Fix.** Take every size of the solved copy that was extendable in the project, frozen ones too, and write both columns. Test: the three rows above.
