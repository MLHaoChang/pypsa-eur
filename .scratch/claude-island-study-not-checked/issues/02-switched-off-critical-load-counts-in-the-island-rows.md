# A critical load that is switched off still counts in the island limits

Status: needs-triage
Severity: major
Area: island study

A critical load with `active` False still counts at its full `p_set` in the island rows (`services/solver/island.py::add_island_rows`, `_fuel`). The study then sizes and prices for a load the site does not have, and reads "pass". Same on master before #3078 (engine gatekeeper, 2026-12-22).

## Wanted

Count only the critical loads in service in each period, as `active_mask` already does for storage and generators. A site whose only critical load is switched off reads "Not checked".
