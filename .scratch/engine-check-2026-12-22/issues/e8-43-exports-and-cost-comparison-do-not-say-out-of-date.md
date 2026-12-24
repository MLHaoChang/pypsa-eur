<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-43 Exports and the cost comparison give out-of-date figures without saying so

Status: needs-info (first: what #3153 leaves over)
Rank: to be set by GK A
Builder: session_01G7qCumoRjVJL4V4emAYVm8, after #3153
Found by: session_01G7qCunu65TwcJf3FSH2pXE while checking E1-62 on master, confirmed as an issue of its own by GK A (74), 2026-12-24

After an input changes, the result pages mark the results as out of date. Exported files and the cost comparison give the same figures without that word.

#3153 (approved, not merged) makes exported files say so. So first list, on #3153's newest head: every export and the cost comparison, with what each says for a result that is out of date, for a run that ended without a plan, and for a project without results.

**Do:** each one that is silent says it in the same words as the pages (one shared function), or refuses where the pages refuse. No figure disappears without a reason.

**Tests:** every export route and the cost comparison, with an input changed after the solve; unchanged output when the results are current; a register so that a new export can't be forgotten.
