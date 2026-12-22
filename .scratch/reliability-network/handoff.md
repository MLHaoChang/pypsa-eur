<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off, 22 December 2026

No code is written and no PR is open. `spec.md` covers the assessment only. It was written before three further owner messages, relayed by the coordinator the same day, which the next version must cover:

- **RELIABILITY-OPT-1.** The end goal is an optimisation: least total cost for a chosen index (LOLE, EENS, outage frequency, outage hours of the critical load), over all outage types, generation, storage and network assets together, with the cost curve and its knee. The certified figure always comes from the full outage simulation with load flow. Method compared on a small network with a brute-force optimum; common random numbers between candidates. Six steps: wording; assessment; contribution per outage type; one goal; the curve and several goals; report, finance, chat.
- **INTEGRATED-GOAL-1.** Three parts: goal setup (Guided and Expert, one stored definition, capex by default), the chain on one shared version of the design, one integrated result. Reuse `routers/study_chain.py`, `coupling.py` and the loops. Include one worked example on the campus template. UX reviews the first and third part before code.
- **GOAL-COST-CO2-1.** Cost paths over time per technology, fading that reaches dimensioning and reliability, and sustainability goals per campus (CO2, carbon price, renewable share, hourly matching) beside reliability.

Each message asks to reuse: `frontier.py`, the margin loop, `sizing_loop.py`, `common_cause.py`, `campus_invest.py`, `campus_milp.py`, the CO2 goal, hourly matching, the multi-objective front. None of these was checked for this purpose yet.

What changes in `spec.md`: slice S7 (reinforcement chosen by hand) is replaced by the optimisation. Outage frequency as an index conflicts with section 1, which weights branch states by probability and gives no frequency; it needs a frequency-and-duration term per branch state.

**Interfaces with the reliability engine fixes** (branch `claude/reliability-engine-fixes-1`): `MCInputs.step_h` is the hours per step, shape (H,), None at 1 h; `transition_probs(step_h=)`; `_simulate_blocks` still returns per-draw LOLE and EUE per period; `sample_capacity` returns float64. The function for the upper end of the range (E4-04) has no name yet.
