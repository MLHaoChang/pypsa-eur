# Should the app count the methane a gas engine lets through unburnt?

Status: ready-for-human

From the review of E5-31 (#3357). A question for the owner.

The app counts CO2 only. The Danish catalogue gives a gas engine 315 g of methane per GJ of fuel (sheet 51) and a gas
turbine 1.7 g (sheet 52). At a 100-year factor of 28 (IPCC AR5), in kg per MWh of electricity:

| | CO2 | methane as CO2-equivalent | together |
|---|---|---|---|
| Gas engine, 48 % | 417 | 66 | 483 |
| Gas turbine, 41 % | 488 | 0.4 | 488 |

So the engine's CO2 advantage almost disappears once methane counts. The assumptions list says so since #3357, but no
total, limit or price does.

1. **Leave it out and say so (recommended for now).** Results stay comparable with CO2 prices and limits, which mostly
   cover CO2 only. Cost: a user who compares an engine with a turbine has to read the note.
2. **Show it beside the CO2** as a second figure, in no limit and no price. Needs a methane value for every fuel-burning
   unit, with its source.
3. **Count it in the CO2 figures, limits and prices.** Changes every stored result with a gas engine, and is wrong for
   a CO2 price that does not cover methane.
