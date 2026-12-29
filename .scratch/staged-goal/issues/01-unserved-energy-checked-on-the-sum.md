<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 (D): "unserved energy limit met" is checked on the sum of all periods

Status: needs-triage

`eh_study.py` (`ens_met`), `redundancy.py:633` and `levers.py:411` compare the unserved energy of all periods with the
limit of all periods. A bad period could hide behind a good one.

It does not give a wrong answer today: the solve holds the limit in every period, so a plan that solved meets it in each
of them. It would matter once a plan is checked against a limit it was not solved with.

**Fix.** Compare per period, as the solve does.
