<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-45 Two must-stay-on buses that back each other up get no reliability result

Status: ready-for-agent
Rank: A proposed by GK A2
Found by: GK A2, reviewing #3270; older than that PR

Two must-stay-on buses, each with units of its own, and a Link between them that works both ways: the study stops with "MC certification failed: feeder tie is in two pockets". Two data halls that can back each other up are an ordinary layout. It is an error, not a false pass.

**Do:** give that layout a result, with the Link's outage and its size counted once for both sides. One hall may only send what it has left over after its own critical load.

**Done when:** a hand-calculated site agrees, also with the Link too small and with the Link out; three halls in a ring at least refuse with a clear reason; the nine templates are shown before and after.
