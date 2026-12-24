# 03: The staged ammonia template adds a CO2 cost in 2020 money without converting it

Status: needs-triage

`buy_cost_eur_per_mwh` (`pypsa-gui/backend/project_templates/eh_ammonia.py`) returns `BUY_EUR_PER_MWH` (97 EUR/MWh of ammonia) plus the CO2 of grey ammonia at the shipped CO2 path (80 and 120 EUR/t). The path is stated in 2020 money and is added unconverted. With 2 % a year the CO2 part is about 13 % too low at base year 2027 (1 - 1 / 1.02^7).

Settle first which year's money the 97 EUR/MWh is in; its source states the price, and nothing in the template states the year used here. Only then convert both to the base year. The finance step prices the same CO2 path through `co2_price`; check that the two agree afterwards.

This raises the cost of buying ammonia, so the template's own sizes can move. Keep it apart from the REAL-RATE-1 table.
