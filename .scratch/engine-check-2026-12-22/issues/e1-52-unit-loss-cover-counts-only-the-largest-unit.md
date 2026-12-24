<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-52 The unit-loss cover can miss the loss of a running unit

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd), after E1-48
Rank: A (GK A)
Found by: the builder of #3362, on master, 2026-12-24

`services/solver/scuc.py`, `auto_contingencies`: the automatic list holds only the largest on/off unit by size, over all periods, whether that unit runs or not.

Reported run: 100 MW load, three units of 60 MW, periods 2030 and 2040; all three run, any one may fail. With a fourth of 80 MW built in 2040 only two run in both periods: in 2030 the 80 MW unit is not built yet, in 2040 it stays off. If one of the two fails, 40 MW are missing. By reading, a plan without periods has the same fault as soon as the largest unit stays off.

**Do (GK A picks):** (a) list every on/off unit in service in the period, or (b) the largest per period plus those that run. Exact and complete goes before fast (ACCURACY-FIRST-1); measure the extra solve time on the templates that use the cover. The page names what is covered. Plans solved before read out of date (engine revision number from the merge lead).

**Tests:** the run above by hand (loss of each running unit leaves no unserved load); the largest unit off without periods; templates before and after.

**Ruling GK A, 2026-12-24:** rank A, option (a): every on/off unit in service in the period, and the same for batteries.
