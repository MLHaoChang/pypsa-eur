<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-09 research record: one US C&I tariff pilot (2026-12-19)

Baseline: master `1c98dfb1c821565ea23cd70be7e08ce2b9e7c4f0`. Overlap checked: `docs/agents/outsourced.md` has no tariff row; open PRs #2911 and #2936 do not touch `urdb.py`, `tariff_engine.py` or the tariff tests.

**Decision: NEEDS INFO (rights), then owner decision LG09-LIPA = A (user-scoped only): proceed with a synthetic fixture; no LIPA or URDB value ships.** The schedule below is a sound candidate, but admitting any value needs an owner rights clearance, and the bill can only be "complete" for the delivery charges with named exclusions. No value is admitted by this record; the numeric oracle table is held back until the clearance.

## Candidate

LIPA (Long Island Power Authority, EIA id 11171), Service Classification No. 2-MRP, **Rate Code 284, Secondary**, delivery service, effective 1 January 2026.

| Item | Value |
|---|---|
| URDB resource | bulk file `https://openei.org/apps/USURDB/download/usurdb.csv.gz`, retrieved 2026-12-19, SHA256 `2b408c256ff22798e1d72084a1b88104784a9416e819b609cb371a47fd3820b4` (12,218,252 bytes) |
| URDB row | label `697801cf0f1fa7fd8d0e7b48`, name "284 - Secondary Service", servicetype "Delivery", startdate 2026-01-01, latest_update 2026-01-27 12:54:43, supersedes `663bf16b9a2f77ee16037bcc` |
| Not this row | `697802703832714bb307e13c` is the same name with servicetype "Delivery with Standard Offer" (adds the Power Supply Charge); `697801123832714bb307e13b` is the Primary level |
| Official source | `https://www.lipower.org/wp-content/uploads/2026/01/LIPA-Tariff-January-2026.pdf`, SHA256 `edba84c9d3f4cf14ae089cb8bc41dfb14dfc84bbc8b3b7f89c976a65f5ba8186` (2,702,450 bytes, 533 pages), tariff page `https://www.lipower.org/about-us/tariff/` |
| Official locations | PDF page 324 = Leaf 227 (table "Rate Code 284", rows Service Charge per day, Demand Charge per kW, Energy Charge per kWh, Minimum Demand Charge, all in the Secondary column); page 325 = Leaf 228 (5. How Demand is Determined, 6. Minimum Demand Charges); Leaf 99 (10. Daylight Savings Time) |
| Consumer | `services/library/urdb.py` `urdb_to_tariff` into `services/commercial/tariff_engine.py` (TOU energy, TOU demand, fixed charge); no change to saved projects |

## Field/source map (Rate Code 284, Secondary)

| Native field | URDB column | Official location | Match |
|---|---|---|---|
| Service charge, USD/day | `fixedchargefirstmeter`, `fixedchargeunits=$/day` | Leaf 227, "Service Charge per day", Secondary | equal |
| Demand charge per period (USD/kW-month) | `demandratestructure/period{0,1,2}/tier0rate` | Leaf 227, "Demand Charge per kW", Secondary | equal; period 0 off-peak = "none" |
| Energy charge per period (USD/kWh) | `energyratestructure/period{0,1,2}/tier0rate` | Leaf 227, "Energy Charge per kWh", Secondary | equal |
| Period map | `energyweekdayschedule`, `energyweekendschedule`, `demandweekdayschedule`, `demandweekendschedule` | Leaf 227 header: off-peak all year 23:00-07:00; on-peak June-September weekdays 12:00-20:00; intermediate all other hours | equal (checked month x hour for all four 12x24 grids) |
| Demand interval | not in URDB | Leaf 228 section 5: maximum 15-minute demand during the month in each Rate Period, to 0.1 kW | official only |
| Timezone / DST | not in URDB | Leaf 99: periods follow clock time, DST between the second Sunday in March and the first Sunday in November | official only |
| Currency, money year | USD, 2026 (tariff effective 2026-01-01) | Leaf 227 footer "Effective: January 1, 2026" | stated |

## Disagreements and clauses the URDB record does not carry

1. **Riders folded into rates.** URDB stores a per-period `adj` (0.0259, 0.0287, 0.0277 USD/kWh) that the importer adds to `rate` (`urdb.py` header, "The rate is `rate + adj`"). The official schedule leaf lists the charge without it and says only that the bill is "adjusted" for PILOT, Shoreham, DER cost recovery, Merchant Function Charge, State assessment, Revenue Decoupling and Securitization Offset. The `adj` values have no row on Leaf 227. This is the LG-09-01 case: with `adj` the energy rate differs from the official charge. Rule for the pilot: bill the official charge, treat the riders as excluded and listed, do not use `rate + adj`.
2. **Annual Minimum Demand Charge** (Leaf 227 "Minimum Demand Charge per Meter per kW"; Leaf 228 section 6: annual true-up of billed demand revenue against the highest recorded demand per period times the minimum charge, excluded for new and net-billing customers). URDB `mincharge` is empty for this record, so the clause is missing there; the engine refuses `mincharge` by design. It stays an unsupported component.
3. **Reactive demand charge** (Leaf 228 section 4) applies only to primary and transmission customers who choose it: not applicable to Secondary.
4. Power Supply Charge, taxes and surcharges are outside the delivery row.

So "complete" can only mean: service charge + TOU energy + TOU demand of the delivery rate, with the minimum demand true-up and the riders stated as excluded in the item (the LG-08 convention). A total sold as the full bill would be wrong (LG-09-03).

## Rights evidence

- URDB: the OpenEI wiki page says content is "available under Creative Commons Zero unless otherwise noted". The owner decision of 2026-10-21 (TERMS-INDEX.md) says URDB is a user-scoped import and never ships. A URDB-derived value in a common item therefore needs a new owner clearance.
- LIPA: the website Terms of Use (`https://www.lipower.org/terms-of-use/`) permit personal, non-commercial use only and bar reproducing, republishing or storing material. The tariff is a regulated public filing, but no re-use statement was found for the PDF. No existing clearance covers LIPA. `automatic_import_approved` stays false.

## Independent oracle (values filled after clearance)

Computed with Python `Decimal` from the Leaf 227 numbers, never from the production parser:

1. Monthly bill for a fixed 15-minute trace: service charge x days + sum over periods of period-energy x rate + period-peak x demand rate; one winter month and one June weekday month.
2. A 15-minute spike inside the 12:00-20:00 June weekday window whose hourly average is lower: demand from 15-minute data differs from hourly (LG-09-02); the oracle uses Leaf 228 section 5.
3. Annual total = 12 monthly bills; riders and the minimum true-up are listed as excluded, not zero.
4. Clock-time boundaries around the spring DST day (Leaf 99).
5. USD only; a CAD or EUR reference is refused without a conversion (LG-09-04).

## Canadian and Mexican follow-ups (staged, not built)

For each province or utility the next ticket needs: the regulator-approved schedule (for example Ontario Energy Board rate orders, Hydro-Quebec Rate GDP/M, BC Hydro Rate 1823, Alberta distribution tariff riders, CFE DAC and GDMTH tariff tables from the Diario Oficial), its exact revision, its re-use terms, CAD or MXN with a money year, the demand-interval and ratchet rules, regional tax and rider structure, and a cleared exchange-rate policy. None is checked here.

## Next step

Owner question to the coordinator: clear the exact URDB row and the LIPA leaf rows for common use, or keep the item user-scoped (no common item; the PR carries this record only).
