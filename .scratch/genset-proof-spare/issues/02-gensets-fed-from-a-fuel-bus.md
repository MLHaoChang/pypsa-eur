# The backup proof cannot test a genset fed from a fuel bus

Status: needs-triage

Found by GK A2 in the review of E4-20.

A genset can be a Generator, or a Link from a fuel bus (`services/solver/island.py`, `_genset_out`). `dc_backup` sizes, prices and takes out Generators only. With a Link genset the proof reads "not shown" and names it. Before E4-20 it passed: the Link ran through the outage, also in the row for batteries alone, which passed with 1 % of the strings' energy.

Wanted: `genset_units` counts both, with a Link's electrical MW (`p_nom` times efficiency); `apply_backup` removes both in battery mode; the spare units, the fleet's cost and its fuel curve read both. Then the refusal goes.

## The same for a plant the island settings do not list

A gas turbine or fuel cell candidate (`ccgt_candidate`, `scgt_candidate`, `fuel_cell_candidate`) is in the network but in no island settings. The proof left it running: uncounted, unnamed, without a spare. With the turbine at 20 MW, the row for batteries alone at 1 % of their energy was 19.8 MWh short instead of 99.2 (GK A2). Since E4-20 the proof reads "not shown" and names it. The same holds for a Link from a fuel bus that the settings do not list.

Wanted: the builder writes these candidates into the island settings as gensets, with their unit size, so the check counts them and takes out a spare. Then the refusal is left for plants a user added without listing them.
