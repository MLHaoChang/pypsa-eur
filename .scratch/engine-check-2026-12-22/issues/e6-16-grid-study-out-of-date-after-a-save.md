<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-16 A finished grid study reads "out of date" although nothing changed

Status: ready-for-agent
Rank: B proposed (no wrong figure, but a valid study is asked for again)
Found by: the builder of E6-01

Solve, save, run the grid study, open the project again and switch to another one. Switching saves the first project; that save writes `network.nc` with other bytes, and `_stale` in `campus_electrical_service.py` compares the file's hash. Measured on the hydrogen hub: the hash changes at the first load and save, then stays; the networks are equal under the strict `Network.equals`.

**Do:** compare the network's content, not the file's bytes, with the fingerprint the app already has for other results. Check every other study and result that compares the file's hash.

**Done when:** the steps above leave the study current on every template; a changed value, a changed order of parts with the same name, and a removed part still make it out of date; the comparison never answers "current" when it cannot read one side.
