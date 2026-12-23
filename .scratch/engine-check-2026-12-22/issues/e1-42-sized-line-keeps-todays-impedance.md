<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-42 A line or transformer to be sized keeps the impedance of today's size

Status: ready-for-agent (after E1-41)
Rank: A
Found by: the builder of #3280 (session_01G7qCujjHeZbTFZ2ns8JWbG); GK A (74) got the same result

50 MW load, a 30 MW transformer, a second one to be sized beside it. With 10 MW there today the solve finds no plan, although 30 + 20 MW works. With 0 MW today it ignores how the power splits between the two, so it can build a plan the network can't run.

**Do:** solve again with the impedances of the sizes just found until they fit, as PyPSA's `optimize_transmission_expansion_iteratively` does for lines; check first whether that covers transformers, several periods and our own constraints, and reuse it if so. Guard the loop: a stop rule, a cycle check, and a plain message when it doesn't settle. Measure the time on the templates and on a large ring (up to 24 h per run is accepted; accuracy goes first).

**Done when:** the example gives 30 + 20 MW; every sized plan with parallel branches passes the load flow with the built impedances; all templates before and after.
