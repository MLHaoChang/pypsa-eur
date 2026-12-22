<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-24 (B): the joint optimisation is compared with a least-cost figure that leaves out what was not met

Status: needs-triage

**What is wrong.** The page prints "Joint optimisation X/a against least cost Y/a". Y leaves out every need the least-cost run could not meet, and the page does not say so. The engine knows it (`c8_feasible: false`), but no screen reads that field.

**Numbers.** 27.2 MW, band 9.04 Mvar (`harness/e8_campus_joint.py 12 1`): joint 217,059 EUR/a against least cost 73,809 EUR/a. The second figure has no bank and fails at the connection point; the reader sees a joint optimisation that costs three times as much.

**Fix.** With `c8_feasible` false, write "the least-cost choice does not pass: no comparison" instead of the figure. Test on the page with that flag false.
