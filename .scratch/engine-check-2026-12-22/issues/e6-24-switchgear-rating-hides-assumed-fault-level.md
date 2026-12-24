<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-24 A switchgear rating reads as passed on an assumed highest fault level

Status: ready-for-agent
Rank: B proposed (unsafe side), GK GridSpine decides
Found by: the builder of #3358, asked by the coordinator, 2026-12-24

When the grid's highest fault level is not known, the campus draft writes a copy of the lowest (or a value typical for the voltage), marked Assumed, because the short-circuit study needs a number. The filter treats it as missing (#3358). The rating of breakers and busbars uses it as it is: neither the rating rows, their assumptions list nor the equipment schedule says so, and the row reads as a plain pass. A real grid with a higher level would need stronger switchgear.

**Do**
1. One rule for "is this fault level stated" (source Measured or Datasheet), shared with the filter of #3358; no second copy.
2. A rating whose short-circuit current depends on an assumed highest level reads as passed only for that level. The status is not a plain pass; the row names the assumed level and asks for the grid operator's figure, by the field's name. A fail stays a fail.
3. Say how much margin there is: the highest grid fault level at which the chosen rating still holds, calculated with the study's own method.
4. The same in the equipment schedule, the report and the exports that carry the rating. Generic for every template and voltage level.
5. A rating the grid level does not reach (for example behind a transformer, where the change is small) still states the assumption; the margin shows that it matters little.

**Tests:** stated level: result unchanged; assumed level: not a plain pass, with the field's name and the margin; margin checked by hand on one busbar; a fail stays a fail; schedule, report and export agree. Results that change need an engine revision number from the merge lead.
