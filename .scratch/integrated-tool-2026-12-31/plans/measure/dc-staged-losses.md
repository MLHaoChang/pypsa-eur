# Measurement: the staged data centre with its losses modelled

Measurement only, no code changed. Master 20b89ef8, `eh_datacenter_staged`, the Energy Hub study as `tests/template_figures.py study` runs it (stages apply_pack, ens_solve, mc_certify, assemble; 500 draws, seed 0). The variant sets the efficiency of `grid_import` and `site_transformer` to the one-stage template's values before the study. Script: `measure_dc_losses.py` beside this file (copy it into `pypsa-gui/backend/tests/`, set `MEASURE_OUT`, run with pytest).

| | As shipped | Losses as in one stage |
|---|---|---|
| Efficiency, import / site transformer | 1.0 / 1.0 | 0.995 / 0.99 |
| Total system cost (present value over 2027 to 2035) | 470,630,806 | 476,755,013 (+6,124,207, +1.3 %) |
| Grid connection the study sets | 50 MW | 50 MW |
| Highest import, 2027 / 2030 / 2035 | 15.0 / 33.0 / 49.8 MW | 15.0 / 33.4 / 50.0 MW (at the limit in 2035) |
| Built: new gensets 2027 / 2030 / 2035 | 3.333 / 0.754 / 17.044 MW | the same |
| Built: batteries, other candidates | none | none |
| Hours without supply a year, 2027 / 2030 / 2035 | 18.09 / 18.09 / 18.30 | the same |
| Verdict against 3 hours a year | fail in every stage | fail in every stage |
| Investment case | not run here | not run here; the case refuses a connection with losses (`finance_case._lossy_poc`) |

What it says:

- Losses cost 1.3 % more and change nothing that is built. The import reaches the 50 MW limit in 2035, so a slightly larger load would then need more generation on site.
- The hours without supply don't move: 18.09 of them a year come from the one path through the site transformer to the must-stay-on load, which the study adds in closed form, and losses don't touch it.
- As shipped, this study reads "fail" for the staged data centre in every stage. That isn't from this measurement; it is how master stands with these settings.

The candidates: the staged template offers the new genset, CCGT, gas turbine and fuel cell as one unit per planning year, built by the same helpers with the same size per unit, price and failure data as in one stage (`eh_templates.py:1276-1312`). So "on offer again" has nothing to switch on; the only difference is that the size limit counts per year.

What a finance slice would need before the losses can be modelled in the template: the investment case's comparison bill is the served load at the meter. With a lossy connection the metered import is the served load divided by the efficiencies on the way, so the bill has to be rated on that, for the plan and for the comparison site alike; the refusal in `_lossy_poc` then goes, the ledger row that says losses aren't modelled goes, and the one-stage data centre can get its investment-case chapter by the same change.
