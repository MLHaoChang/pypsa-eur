<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-29 (B): a mix scenario's firm floor counts a held unit at the base plan's size

Status: needs-triage

**What is wrong.** A mix scenario holds the technologies outside its mix at the size already built. `apply_mix` sets the "may grow" flag to false and leaves the solved size of the base plan in place. The reliability stage runs before planning and reads that solved size. The firm floor it hands to planning is then based on a unit the scenario does not have. Nothing in the record says so.

**Numbers** (`harness/e8_mix_floor.py`: data-centre template, 10 MW combined-cycle unit in place that may grow, base plan built 80 MW, mix `scgt_heavy`; the solved size is set by hand, not by a solve):

| Target | Held at | Counted as | Cover handed to planning | Cover with 10 MW |
|---|---|---|---|---|
| 99.9 % | 10 MW | 34.8 MW (80 MW cut to what its path carries) | **74.6 MW** | 49.8 MW |
| 99.999 % | 10 MW | 34.8 MW | **84.6 MW** | 59.8 MW |

By hand at 99.9 %: the two largest units are 39.8 and 34.8 MW against 39.8 and 10 MW. Here the scenario is made to build 24.8 MW too much, so the mixes are not compared on equal terms.

**Line at fault.** `services/study_chain/mix.py` `apply_mix`: `df.at[name, flag] = False` without clearing the solved size; `copt.solved_capacity` then prefers it.

**Fix.** The second half of E8-28's fix (`p_nom` for a fixed asset) closes this one too. Test: the two rows above.
