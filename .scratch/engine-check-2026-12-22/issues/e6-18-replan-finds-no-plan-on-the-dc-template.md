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
