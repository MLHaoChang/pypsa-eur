# The island summaries show raw names in their first column

Status: ready-for-agent

UX on #3124 (comment 7960392975) wants it as the next PR on the campus island page, for the page and the report. Names for the frequency summary:

| Now | Wanted |
|---|---|
| `scenarios` | Scenarios |
| `island_hours` | Island hours checked |
| `every_hour_e1` | Grid opening checked in every hour |
| `failing_hours` | Hours that fail |
| `bridge_failing_hours` | Hours in which the bridge until the gensets run fails |
| `planned_infeasible_hours` | Hours in which planned islanding is not possible |
| `e1_failing_hours` | All hours in which the grid opening fails |
| `e1_failing_not_selected` | Of these, not among the island hours checked |
| `tie_open_hours` | Hours with the tie to the grid open |
| `e1_bridge_note` | Grid opening and bridge |
| `running_rule` | Which gensets count |
| `not_viable_hours` | Hours in which the running units cannot form the island |
| `keep_running` | What would help |

- "Hours that fail", "What would help" and "Which gensets count" come first; hours read "hour 0 of 2030"; the static summary gets names too.
- "keeps N units running at ... MW" and "Enlarging ... from ... to ... MW" round as `_mw_words` in `services/solver/island.py`.
- `failing_hours` also counts the reruns at another current limit, which the verdict does not. UX: name it "Hours that fail" and count only what the verdict counts. When the reruns add hours, a sentence below the table: "At another current limit, 2 more hours fail. The verdict does not count them." (one: "1 more hour fails. The verdict does not count it.").
