# TEST_HUB: island hour h18

A PSS/E v33 handoff for the client-grade island study (island plan I8). The first-pass checks that chose this hour are screenings; this case is for the study that decides.

## Event

Islanding: trip the grid machine at bus 1, ID '1', at t = 0 (the .raw is the hour before it, grid-connected).

## Records

- GENSAL: 1
- DEGOV1: 1
- SEXS: 1
- GENCLS: 1
- grid-forming converters in gfm_models.csv: 1

## Reactive power of the hour

This case is hour h18 before reactive correction: the steps are those of the campus's own load flow of the hour, and the converters give 0 Mvar. No reactive check of this hour was given.

## Pending verification

- REGFM_A1 / REGFM_B1 records await verification of their PSS/E CON order; their parameters are in gfm_models.csv by name, not in the .dyr

## Drafted values

Every value below was drafted, not given by a datasheet for this unit; replace them with the OEM's before the study is relied on.

| unit | record | parameter | value | source |
|---|---|---|---|---|
| GEN1 | GENSAL | t_do_p | 2 | typical (assumed) |
| GEN1 | GENSAL | t_do_pp | 0.03 | typical (assumed) |
| GEN1 | GENSAL | t_qo_pp | 0.05 | typical (assumed) |
| GEN1 | GENSAL | h_s | 1.5 | campus (assumed) |
| GEN1 | GENSAL | d | 0 | typical (assumed) |
| GEN1 | GENSAL | xd | 2 | campus (assumed) |
| GEN1 | GENSAL | xq | 1.2 | typical (assumed) |
| GEN1 | GENSAL | xd_p | 0.25 | typical (assumed) |
| GEN1 | GENSAL | xd_pp | 0.15 | campus (assumed) |
| GEN1 | GENSAL | xl | 0.075 | typical (assumed) |
| GEN1 | GENSAL | s1 | 0.1 | typical (assumed) |
| GEN1 | GENSAL | s12 | 0.4 | typical (assumed) |
| GEN1 | DEGOV1 | m | 1 | typical (assumed) |
| GEN1 | DEGOV1 | t1 | 0.058 | measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed) |
| GEN1 | DEGOV1 | t2 | 0.021 | measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed) |
| GEN1 | DEGOV1 | t3 | 0.49 | measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed) |
| GEN1 | DEGOV1 | k | 27.2 | measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed) |
| GEN1 | DEGOV1 | t4 | 0.056 | measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed) |
| GEN1 | DEGOV1 | t5 | 0.0058 | measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed) |
| GEN1 | DEGOV1 | t6 | 0.017 | measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed) |
| GEN1 | DEGOV1 | td | 0.024 | typical (assumed) |
| GEN1 | DEGOV1 | tmax | 0.8 | P_n / MBASE |
| GEN1 | DEGOV1 | tmin | 0 | typical (assumed) |
| GEN1 | DEGOV1 | droop | 0.05 | campus (assumed) x MBASE / P_n |
| GEN1 | DEGOV1 | te | 0.1 | typical (assumed) |
| GEN1 | SEXS | ta_tb | 0.1 | typical (assumed) |
| GEN1 | SEXS | tb | 10 | typical (assumed) |
| GEN1 | SEXS | k | 50 | typical (assumed) |
| GEN1 | SEXS | te | 0.05 | typical (assumed) |
| GEN1 | SEXS | emin | 0 | typical (assumed) |
| GEN1 | SEXS | emax | 4 | typical for avr_pmg (assumed) |

Grid-forming parameters and their sources are in gfm_models.csv.

## Converter control

PSCAD: emt/converter_controls.csv; PowerFactory: the same table with dgs_name, in powerfactory/<case>/converter_controls.csv. It carries each converter's control mode (GFM droop, GFM VSM or GFL) and its tuned droop, H_v, current limit and Q droop. PSS/E: the REGFM_A1/B1 records stay out of the .dyr until their CON order is verified (owner decision I8); their parameters are in gfm_models.csv by name.

## Omissions

- PV1: a grid-following converter: REGCA1/REECA1 need the OEM's parameters, none is invented

## Ledger

- campus bundle: every genset governor is DEGOV1, the PSS/E diesel-engine model; a gas engine is approximated by it (owner decision)
- campus bundle: a genset's GENSAL X_d is its saturated xd_sat; X'd, X_q, X_l, the time constants and the saturation points are typical values (assumed)
- campus bundle: the grid is a GENCLS with H = 0, an infinite bus, until the islanding trip
- campus bundle: GFM droops and limits are converted from P_n to the inverter's S_n base: mp = R S_n / P_n, mq = k_q S_n / P_n, Pmax = P_n / S_n
- campus bundle: a DEGOV1's K and T1 to T6 were measured on one 320 kW / 400 kVA diesel set (C. Shah et al., arXiv 2204.13894, Table I, page 7), which does not say on which power K is given nor how long the engine's delay is: K is written on MBASE, the delay is 0.024 s (assumed). Each genset was checked alone on its island at rated output and constant power, for small changes only: stable at once and 2 times the delay, with a phase margin of at least 30 degrees (our choice), with K read on either power. Its fuel limit is P_n / MBASE, so below nominal speed it gives a little less than rated power. T5 is 5.8 ms: run with a time step well below it
- campus bundle: the droop and power limits of a genset's DEGOV1 and TGOV1 are converted from P_n to the machine's MBASE: DROOP = R MBASE / P_n, Pmax = P_n / MBASE. Both models read them on MBASE (NERC, Application Guide for Modeling Turbine-Governor and Active Power-Frequency Controls in Stability Studies, June 2019, Table 1.4); not run in PSS/E
