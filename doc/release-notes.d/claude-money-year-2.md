* Feat(pypsa-gui): The investment case converts costs recorded in another year's money to the case's "Currency year", at its capex escalation, instead of mixing the years or refusing the case. This covers the purchase costs of the project's own assets and of a grid study's equipment, their renewals, and the yearly fixed upkeep. The report, the workbook, the printed report and the assistant say what was converted, from which year and at which rate. In the renewables IPP template the project NPV falls from € 31.1 m to € 21.0 m, because its 2025 prices now count in 2030 money; the other templates keep their figures. Stored cases with such costs show as out of date.

* Feat(pypsa-gui): The investment case warns, beside its figures, about costs in another currency than its own. The app does not convert currencies.

* Fix(pypsa-gui): On a plant without load, the Guided results no longer repeat a refused investment case's reason on every figure.

* Fix(pypsa-gui): A money year or currency in a project file that cannot be one counts as not recorded, and a report leaves out stored cost conversions it cannot read.
