<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13c: three readers still take a refused outage basis as forced or usable data

Status: needs-triage
Type: implementation
Priority: P3
Group: R5
Blocked by: 13b
Gated: yes
Review: GK A
Source: GK A (62) plan GO on LG-13b, condition E6 (2026-12-19).

## Problem

LG-13b makes every adequacy engine, the reserve margin, the critical-feeder rows and the RBD refuse an outage-rate basis outside FOR/EFORd, through `occurrence.basis_refusal`. `services/adequacy/sweep.py` (the Class-B per-Link forced-outage sweep, around `meta["q"] = float(row["rate"])`) still builds a forced-outage scenario for a Link whose resolved basis is, say, "EAF". It carries that EAF-type value as the scenario's forced `q` and its `basis` in the meta. It skips only `source == "missing"`.

Two more readers do the same; the LG-13b review (mp-code-review) found them:

- `services/results/grid_risk_production.py::_outage` reads the PoC import Link's resolved `rate` as a forced `q` for `expected_outage_loss` (the island and N-1 lines), with no basis check.
- `services/adequacy/eh_readiness.py` (`outage_scan`, around the `finite(rate) and finite(mttr)` test) counts an asset with a refused basis as having usable outage data. So readiness says the data is there while every engine refuses it by name.

## Why not in 13b

What "refused" should mean in each of them is a design choice, not a gate edit. The options are: skip the Link like missing data, with a sweep note naming the basis; run the scenario but report no probability; or refuse the sweep by name, as the engines do. Each changes what the sweep table shows.

## Acceptance (draft)

- A Link with basis "EAF", "EUOF" or "EFOR" never yields a forced-outage `q` in the sweep or in the grid-risk lines, and each names the Link and the basis.
- The readiness scan does not count a refused basis as usable data, and names it.
- FOR, EFORd and unset Links sweep exactly as today.
