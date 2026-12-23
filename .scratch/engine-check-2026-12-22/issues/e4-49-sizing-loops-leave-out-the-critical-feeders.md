<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-49 The sizing loops say "met" without letting the feeders of must-stay-on buses fail

Status: ready-for-agent (session_01G7qCujivZVhezLxTxntsGc, after E4-42)
Rank: A proposed, GK A2 decides
Found by: the failure-data builder, 2026-12-23

The two sizing loops (limit on unserved energy, reserve margin) don't let the feeders of must-stay-on buses fail. The note under the result says so, the verdict doesn't. Staged microgrid, goal 2 h a year: the loop reads 1.27 h and says "met"; the reliability study reads 2.83 h, because the hospital's feeder alone is out 1.95 h a year. A guided run then ends with the goal "met". With the assumed goal of 3 h both are below it, so the template as shipped isn't affected.

**Do:** the loops count these feeders as the study does, through the same function; no second calculation.

**Done when:** loop and study give the same figure on the same plan, in all templates with must-stay-on buses; where a feeder alone breaks the goal, the loop says at the start that no added supply can help and names the feeder.
