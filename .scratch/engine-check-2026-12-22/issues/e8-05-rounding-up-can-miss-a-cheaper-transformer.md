<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-05 (D): the transformer is always rounded up, and a cheaper size below is not tried

Status: ready-for-agent

**What is wrong.** The loop takes the next library size above the solved one. A smaller size with a lower import peak can meet every check at a lower cost, and the user is not told it was not tried.

**Numbers.** Brute force over the library, campus of E8-01, each size fixed from the start and every check passing: 63 MVA 230.4M, 80 MVA 156.2M, **100 MVA 78,958,498**, 125 MVA 80,590,177 EUR/yr (transformer included). The loop chooses 125 MVA, 2.1 % above the cheapest. With the transformer at 10,000 EUR/MVA/yr it chooses 125 MVA and that is the cheapest (69,340,177 against 69,959,117).

**Choice for the owner.** (1) Also solve the size below and keep the cheaper one that passes, one or two more solves; (2) keep rounding up and say so beside the result; (3) leave as is.

## Comments

Owner's choice, 22 December 2026 (LOOP-SIZE-DOWN-1): (1). Its own PR, after E8-01 to E8-04.

Also try the library size below and keep the cheaper one that passes every check; one or two more solves are accepted.
Compare full costs with the transformer in both. The size below goes through every check from scratch, with its own
cuts. If it fails, is infeasible or runs out of rounds, the larger stays and the result says so. The result names both
sizes and both costs. A stop during the extra solve keeps the larger size. Test: the four-size brute force at 100,000
and at 10,000 EUR/MVA a year.
