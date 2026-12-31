<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-21 The campus PSS/E case leaves out capacitor banks and shunt reactors without a word

Status: done (#3285); merged 2026-12-24, checked against master 2026-12-30
Rank: A
Size: S

**What.** `write_raw` never wrote the network's own shunts. A campus with a capacitor bank or a shunt reactor gave `.raw` files without it, and no README or manifest said so. Only the EMT pack listed it. With 10 Mvar in on the test campus, bus MV1 is at 1.059 pu in its load flow and at 1.041 pu in the file.

**Who sees it.** Everyone who gives the PSS/E case or the v35 pack of a campus with such equipment to another study.

**Fix (this branch, `claude/psse-campus-shunts`).** One FIXED SHUNT record per bank or reactor in every `.raw`: GL and BL at 1.0 pu, for the steps that are in; status 0 for one with no step in. Both READMEs and manifests name each of them.

**Test.** The `.raw` read back gives the bus voltages of the campus's load flow of the same hour (`tests/gridspine/test_raw_shunts.py`).

**Left open.** The hour is written before any reactive correction: every bank has 0 steps in and every converter gives 0 Mvar, as in the campus's own load flow of the hour. The reactive check works out steps and converter Mvar for the hour, but stores only the sums (`campus_reactive.csv`). To write the corrected hour, both would have to be stored and written together; steps alone would not give the study's flow. The README says which hour the file holds.

**Later.** `claude/psse-corrected-hour` stores both for each checked hour and writes the case from them.
