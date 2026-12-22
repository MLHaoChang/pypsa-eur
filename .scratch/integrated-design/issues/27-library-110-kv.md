<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 Library: a 110 kV cable and 110/33 kV transformers

Status: transformers in PR #3127 (open, 22 December), defaults pack 2026-12-22; the cable waits for 24 on master; session_01G7qCuk3U2uW1Dzu6ubSdNa
Size: S
Review: GK GridSpine
Blocked by: 24 for the cable

- Concentrator: its connection is 110/33 kV, about 20 MVA. The library has 220/110, 132/33, 110/20, 33/11 and 20/0.4 kV. Add cited units, as was done for 220/110 kV.
- Hybrid plant: the library has cables at 33, 20 and 11 kV only. With one connection (24) the drafted rating is 0.387 kA (73.7 MVA: 70 MW export at the draft's assumed power factor of 0.95); the flow at 70 MW and unity is 0.367 kA. From `claude/one-connection-checks` @694b62021e093a603c112f4463475d97ce36e2a7, not reviewed or merged. A reactive range for the plant (26, 09) could raise it, so add more than one size. The draft assumes a length of 10 m; the real one is an input the user must see.

The PR carries the table of all nine templates, before and after.
