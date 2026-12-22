# The island study of a fixed plan runs the survival check

Status: needs-triage
Severity: minor
Area: island study

A project whose batteries and generators all have a fixed size gets "Not checked" from the cost-of-islanding study: there is nothing the study may size, so it applies no island limit. The question the user then has, "does this fixed plan survive islanding?", has an answer in the code (`services/adequacy/island_survival.survival`), but it runs only inside an assistant task (`services/run_actions.py`). No button and no route offers it.

## Wanted

When every size is fixed, "Run cost-of-islanding study" runs the survival check per scenario instead and stores it with the study. The scorecard's ride-through row then reads pass or fail from it, and the costs table says "Fixed plan" with no cost.

## Until then

The "Not checked" reason must not send the user to the survival check, because the app does not offer it (GK A M6 on the "False passes" package). Update that sentence in `solver/island.py` (`_skipped_reason`) with this issue.

A fully fixed plan also leaves the "Fuel on site" line Not checked, although a tank's size can be checked without a solve (GK A on #3078). Check it here too.
