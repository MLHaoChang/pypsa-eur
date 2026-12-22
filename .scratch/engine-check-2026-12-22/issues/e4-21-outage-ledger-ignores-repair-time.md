<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-21 — The outage-data record says "sourced" when the repair time or the kind of rate no longer matches

Status: ready-for-agent
Rank: B
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/` unless they start elsewhere.

**What is wrong.** The record keeps an outage rate, its basis and a repair time with their source. The comparison with the model looks at the rate only.

**Reproduction.** `repro/e4c/e4c_small.py`: the record says 5 %, forced outage rate, 50 h. The model says 5 %, demand rate (EFORd), 500 h.

| Case | Engine | Right |
|---|---|---|
| Rate equal, repair time and basis differ | **sourced 1, drifted 0** | drifted: 8.76 events a year against 0.876 |
| Record of a repair time only, 50 h against 500 h | **sourced** | drifted |
| Record of a repair time only, a rate typed in the model | drifted, "recorded None" | the rate has no source |

**Who sees it.** The assistant's outage-data record and the study write-up it builds, both of which list what has no source.

**Line at fault.** `asset_health.py` `provenance_report`: `_close(entry["outage_rate_value"], network_rate)`.

**Fix.** Compare each value the record holds: rate, basis, repair time. Name the one that differs, with both values.

**Test.** The table above.
