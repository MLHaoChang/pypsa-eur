<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-07 · A · Equipment bought later gets a tax write-off that has closed by then

Status: needs-triage

**Wrong.** What is bought again during the case (a battery's power part, for example) is written off on the schedule worked out for the first build (`services/finance/engine.py:489` `_replacement_vintages`, `services/finance/tax.py:349` `_vintage_classes`). Two of these schedules are open only for purchases up to a date, which the packs state themselves:

- Germany, declining balance (`db_…`): bought from 2025-07-01 to 2027-12-31.
- Canada, the first-year allowance on Class 43.1: 100 % if in use before 2030, 75 % in 2030-2031, 55 % in 2032-2033, then the ordinary half-year rule (15 %).

A later building stage has the same fault on the Canadian class. For stages the engine refuses US bonus and German declining balance (`_refuse_dated_stage_classes`, engine.py:476) but not `cca_…`; for replacements it refuses nothing. No message names it.

| Case | NPV shown, EUR | Right, EUR | Too high by |
|---|---|---|---|
| `eh_ipp_hybrid`, Germany, `db_0.15_20`, first build bought 2027-10 | 15 732 543 | 14 851 146 | 881 398 |
| `eh_ipp_hybrid`, Canada, `cca_43.1`, province 11.5 % | 21 886 819 | 21 090 329 | 796 490 |
| `eh_microgrid_staged`, Canada, stages 2027, 2030 and 2035 | 26 963 253 | 26 383 255 | 579 998 |

The shipped templates use straight-line classes, so their figures are right.

**Routes.** (1) The code above, against the dates in `packs/eu_de.py:57` and `packs/ca_federal.py`. (2) Tax rebuilt by hand from the case's cash and costs (`e5-scripts/tax_chk.py`, `tax_stage.py`): with every purchase on the first build's schedule it equals the engine to the cent; with each purchase at its own year it gives the "right" column.

**Fix, for the builder.** Work out the schedule for each purchase from its own year. Until then refuse dated classes for replacements and `cca_…` for later stages, as is done for the other two.

**Also seen, small.** A US asset bought before 2025-01-20 passes its reduced bonus (0 to 40 %) on to what is bought again later, which would qualify for 100 %. This makes the figure too low.
