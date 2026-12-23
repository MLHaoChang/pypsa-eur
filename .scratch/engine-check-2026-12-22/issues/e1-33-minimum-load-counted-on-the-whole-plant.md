<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-33 Minimum load counts on the whole plant for each running module

Status: ready-for-agent
Rank: B (wrong plan on a user's own project; no shipped template has such a plant)
Found by: the builder of E1-32

For a fixed on/off plant of several modules, the solver library counts the minimum load on the whole plant for each running module. A 10 MW module of a 20 MW plant must then run at 8 MW instead of 4 (minimum 40 %).

**Case:** load 4 MW, `p_nom` 20, `p_nom_mod` 10, `p_min_pu` 0.4: the unit stays off, although one module could carry the load.

**Do:** check the installed library version and its newer releases first. If it's a fault there, correct the rows as E1-32 does for the ramp rows, for generators and links. If it's intended there, state the minimum load per module in the form and convert.

**Done when:** the case runs one module at 4 MW; random cases agree with trying every on/off pattern; the maximum output and the ramp rows are checked for the same mix-up.
