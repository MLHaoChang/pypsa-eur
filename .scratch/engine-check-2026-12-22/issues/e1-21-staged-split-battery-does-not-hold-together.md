<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-21 · A split battery with limits per period does not hold together

Status: ready-for-agent

Rank A. Found by the engine review.

**What happened.** A split battery (cells, charger, discharger) with size limits per period is solved as one asset per period. The rows for its power tie, its hours and its C-rate still named the project's own three assets, which are fixed at 0 then. The solve could build a discharger without a charger or cells, or had no solution.

**Fix.** The rows hold in each period, on the sums of the assets that stand in it. The solve stops by name where sizes already built break a limit, and the stored sizes are checked after each such solve.

**Left for later.** A battery with limits per period cannot yet carry the smoothing or backup reserve, the converter's reactive power oversize or the grid-readiness sizing limits. The run is refused and names which.
