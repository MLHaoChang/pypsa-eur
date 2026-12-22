<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 A plant counts as supplied when any source is left, however small

Status: needs-triage
Type: engine
Found in: the concentrator template, measured for OUTAGE-DATA-4 (22 December 2026)

`process_loss.units_cut_off` asks whether a process unit still has a path to a source while a link is out. It does not ask whether that source carries enough; its docstring says "A path is not a capacity".

In the concentrator the grid connection fails and the solar and batteries on site stay. An 8.8 MW mill then counts as supplied by whatever they deliver. `expected_outage_loss` returns no stopped units and an empty `by_period`, with 0.2 % and 12 h as well as with 0.21 % and 509.2 h.

**What reads it today**

- The link ranking (`sweep._attach_process_loss`) stores `process_loss: {"status": "ok", "stopped_units": [], "by_period": {}}` on the row. No screen, report or export reads that field, so nobody sees it yet. Anyone who shows it must not turn it into "nothing lost".
- The grid-risk section's N-1 line (`grid_risk_production._n_1`) leaves such a site transformer out and names it as "not counted: no outage rate, no repair time or no process unit behind it". For a transformer with a small source behind it that reason is wrong.
- The gate `process.n_1.site_transformer` (`run_gates_concentrator.n_1_site_transformer_of`) writes "out of service stops no process unit" and counts it as passed.

**Wanted**

1. A result that tells "nothing is lost" from "not worked out, because a source is left whose size was not checked".
2. The gate and the grid-risk line use it.
3. To decide with the gatekeeper: compare the remaining sources' capacity with the unit's demand, or take the lost production from the ranking's own re-solve with the link out.
