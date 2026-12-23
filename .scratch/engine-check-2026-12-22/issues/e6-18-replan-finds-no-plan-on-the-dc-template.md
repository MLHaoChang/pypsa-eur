<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-18 The integrated run finds no plan in round 2 on the data centre template

Status: ready-for-agent (find out which it is; needed before slice 3 shows the button)
Rank: open, GK A2 and GK GridSpine decide once the cause is known
Found by: the builder of #3059 (session_01G7qCuk7z95TmMCjNFNnQgm), on a real server, 2026-12-23

With the data centre template's own load swing, 250 MVA short-circuit power (the builder's value) and a flicker limit Pst of 1.0, round 2 of the integrated run has no feasible plan. The run says so. The run converged only after inputs were changed, and it needs the two firm-power settings typed in by hand.

**Find out:**

1. A real limit of the site, or a fault in how round 1's findings become rows for round 2? Check the binding rows by hand (an infeasible subset), then flicker and load swing by hand at 250 MVA.
2. Which short-circuit power is typical for this template's connection, and what the template assumes today, with its source.
3. Whether the user can reach a plan at all from Guided with the template as shipped, and what is missing: the two firm-power settings should have a labelled default.
4. The same run on the other eight templates.

**Done when:** each template as shipped either converges or stops with the true reason and the input that would help.

## Cause found (2026-12-23, by the builder)

The sizing rules for flicker skip the data centre template's own smoothing battery, because it is stored in a form they don't read. With it counted, the run finds a plan in round 1 (27 MW bought; every grid check that ran passes). The site itself can be planned.

No template completes the integrated run as shipped:

| Template | What stops it |
|---|---|
| Data centre, one year | this fault; load data and two firm-power settings missing |
| Microgrid, one year | ramp limit, connection rating, reliability goal and unit rating missing |
| Hydrogen hub, one year | commercial terms are not applied in this loop |
| Five staged templates | the sizing handles one investment period only |
| IPP hybrid | refused, because its connection carries no load |

Plan (no code before the GO of GK A2 and GridSpine): PR 1 from master counts the battery and names a flicker limit that can't be met; PR 2 on #3059 refuses at the start with all missing inputs at once and fills in labelled defaults. Staged plans, commercial terms and the hybrid's delivery goal are a package of their own (ALL-TEMPLATES-1), planned by the planning lead.
