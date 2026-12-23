<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-17 The grid study can miss the hour with the worst reactive power

Status: in progress (own PR, before #3273)
Rank: A
Found by: the second pass, reviewing #3273; GK A2 agrees

The grid study checks only hours chosen by their MW. In the reviewer's example the site draws 21.4 Mvar against a limit of 19.2 in an hour that wasn't chosen, and the study says "pass". The recommended compensation can be too small for the same reason.

**Do:** judge every solved hour where that is affordable (#3216 does it for the N-1 screen and the purchases); otherwise choose hours by each quantity that is judged: reactive power at the connection in both directions, voltage high and low, loading of each branch, losses. The result says which hours were checked.

**Done when:** the reviewer's example fails with the right hour named; the recommended compensation holds in every hour; the nine templates are shown before and after, with the run time.
