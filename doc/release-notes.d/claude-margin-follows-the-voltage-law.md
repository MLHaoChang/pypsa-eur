<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

* **pypsa-gui (adequacy, results):** In a ring of lines or transformers, the reserve margin counts only what can arrive when power splits by impedance. Before, power could choose its way, so a weak line beside strong ones was counted as if they were independent. The check, the solve and the results use the same rule. The results use the impedances of the sizes that were built. When such a line holds the figure down, the check and the results name it and say so. A plan that this can change reads out of date. Networks without a ring keep their figure. Reactive power and the angle of phase-shifting transformers aren't counted.
