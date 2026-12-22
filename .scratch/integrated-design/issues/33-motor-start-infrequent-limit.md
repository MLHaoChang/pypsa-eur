<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 33 Motor start: judge a rare start on the infrequent limit

Status: needs-triage
Size: S
Review: GK GridSpine
Blocked by: -

The motor-start check judges every start on `rvc_limit_pct` (`gridspine/static/motor_start.py`, `limit_from_profile`). A grid-code profile can also set `rvc_limit_infrequent_pct`, a higher limit for rare events, and other rows of the grid-readiness scorecard read it. Most large mill motors start rarely.

The present check uses the stricter limit, so it cannot give a false pass. It can give a false fail.

1. Decide from the clause of each profile how often a start may happen to count as infrequent.
2. Give a process unit its number of starts per day, or keep the frequent limit when that is unknown.
3. The row names which of the two limits it used.
