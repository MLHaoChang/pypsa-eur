<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-26 · A · The fee of a contract on new plant cancels in the comparison

Status: ready-for-agent; partly done (#3192), checked 2026-12-30; left: The follow-up is not built: the app never asks 'Signed for this project?' for a contract on plant already standing, so a fee signed for the project still cancels out (the case only says it is not counted).

**Wrong.** The investment case compares the project with the site as it stands today. That comparison removed the plant the project builds but kept the contracts on it. A fee that does not depend on the plant's output (a lease, energy as a service by the year, a baseload contract) was then on both sides and cancelled. On `eh_microgrid_staged`, a lease of 1,000,000 EUR a year on `pv_new_2035` changed the NPV by 0.

**Right (finance ruling, 22 December).**

- All of a contract's plant is removed from the comparison: the contract goes too, in the comparison's solve and in its cash. The lease above, for 10 years from 2035, adds 3,340,211 EUR at 2 % growth a year.
- A part of the plant stays, or it stood before: the contract stays whole on both sides, never pro rata. The case says that its fixed fee does not count towards the investment.

**Follow-up, not built.** The app can't know whether a contract on standing plant was signed for the project. Ask it per such contract ("Signed for this project?"), as E1-14 asks for equipment ("already there or bought?"), and let the answer decide.
