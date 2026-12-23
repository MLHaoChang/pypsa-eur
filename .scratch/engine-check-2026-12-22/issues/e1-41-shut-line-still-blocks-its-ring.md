<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-41 A line that is shut for an hour still blocks its ring

Status: ready-for-agent (after issue 09)
Rank: A
Found by: the builder of #3280 (session_01G7qCujjHeZbTFZ2ns8JWbG); GK A (74) got the same result

A line shut by the hour (`s_max_pu` 0) stays in PyPSA's cycle constraints, so no power may flow through the rest of its ring. In a ring of three lines, shutting the weak one should let 100 MW through; the solve delivers 0 MW in that hour.

**Do:** leave a shut line out of the cycle constraints in its hours; say in the result which lines were open in which hours. Check every other user of the same rows: N-1 (SCLOPF), several periods, the rolling solve, and the load flow after the solve, which must treat the line as open too.

**Done when:** the ring delivers 100 MW; random rings match a separate solve per hour with the line taken out; all templates before and after, naming those with a ring or parallel transformers.
