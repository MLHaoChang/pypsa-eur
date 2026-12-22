<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-30 (C): after applying a trade-off design, the next solve is refused

Status: needs-triage

**What is wrong.** The trade-off study offers "apply this design". It fixes every asset that may grow at the design's size, and an asset the design does not build gets a fixed size of 0. The validation before a solve refuses a fixed asset of 0. So the project cannot be solved until the person finds that asset and removes it or lets it grow again. Most designs leave some candidate unbuilt.

**Numbers** (`harness/e8_front_apply.py`, through the app: 100 MW load, a gas and a clean candidate; design 0 is 100 MW gas, no clean): apply answers 200, "fixed: 2"; the next solve ends with `validation_failed`, "p_nom must be > 0 when p_nom_extendable=False (got -0)". Design 1, with 50 MW of each, solves.

**Line at fault.** `services/adequacy/front_runner.py` `_apply_rows`: `"updates": {nom: float(size), f"{nom}_extendable": False}` for every size, 0 included. `services/results/baseline.py` meets the same rule and keeps such a row extendable with a limit near 0.

**Fix.** Give an unbuilt asset the baseline's treatment, or set it inactive, and say which assets the design leaves out. Test: design 0, then a solve.
