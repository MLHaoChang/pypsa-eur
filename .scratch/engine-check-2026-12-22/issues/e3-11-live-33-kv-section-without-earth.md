<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E3-11 — Both microgrid templates: the 33 kV side of the tie transformer has no earth while islanded

Status: needs-triage
Rank: B

## What was found

The campus study reports "no earth reference in island (earthed when grid-connected)" in every island hour of `eh_microgrid` (168 of 168) and `eh_microgrid_staged` (504 of 504), in both short-circuit cases.

It is one bus: `MAINLAND`, the 33 kV side of the 25 MVA tie transformer. The study opens the tie at the grid, so the island keeps that short 33 kV section live through the transformer. A single-phase fault there gives 0 kA (two-phase: 0.5 to 1.5 kA), so an earth-fault relay cannot see it.

The buses that supply load, `ISLAND` and `HOSPITAL` (11 kV), are earthed in every hour through the gensets' neutral. In the short-circuit case "islanding" part of those hours rests on assumed earthing data (92 of 168 and 452 of 504).

The repairs in issue 04 of `.scratch/offgrid-running-diesels/` don't change this.

## Repair, in order of preference

1. Open the tie on its 11 kV side (or trip that breaker with the grid breaker) when the site islands. The 33 kV section is then dead and needs no earth. No new plant if the 11 kV breaker exists; otherwise one 11 kV breaker panel. The study needs an input for the side on which the tie opens.
2. If the 33 kV section must stay live: an earthing transformer at 33 kV on the site side of the breaker, with its own breaker and earth-fault relay. A genset's neutral at 11 kV does not help, because the tie transformer passes no zero-sequence current.

Cost: the library's price for one 11 kV breaker bay with its control equipment is EUR 40,300 (25 kA, `SG_11_25p0`, cited). For repair 2 it has a 33 kV bay, EUR 69,000 (`SG_33_25p0`, cited), but no earthing transformer; that price needs a source first.

## What to build

- An input for the side where the tie opens (grid side as today, or site side), read by the island network of the fault and earthing checks.
- The result names the bus: "the 33 kV section MAINLAND stays live without an earth", not only a count of hours in which the earthing is lost.
- The templates state the side. Which side is right is an owner decision.

## Done when

- Tie opened on the site side: the section is not part of the island and has no finding.
- Tie opened on the grid side: the finding stays, with the bus and its voltage in words.
- Before/after of the earthing results for the nine templates.
