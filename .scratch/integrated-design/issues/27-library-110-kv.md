<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 Library: a 110 kV cable and 110/33 kV transformers

Status: needs-info; the cable's size waits for 24
Size: S
Review: GK GridSpine
Blocked by: 24 for the cable

- Concentrator: its connection is 110/33 kV, about 20 MVA. The library has 220/110, 132/33, 110/20, 33/11 and 20/0.4 kV. Add cited units, as was done for 220/110 kV.
- Hybrid plant: the library has cables at 33, 20 and 11 kV only. With one connection (24) the current is about 0.37 kA, not 0.184. The draft assumes a length of 10 m; the real one is an input the user must see.

The PR carries the table of all nine templates, before and after.
