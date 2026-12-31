* Fix(pypsa-gui): In the investment case, a battery that loses capacity now changes the energy bought from a grid supply that also takes the site's export by the import less the export. It counted the import alone, so the ageing battery's cost of energy was too high on such sites. Stored cases of these sites show as out of date.

* Fix(pypsa-gui): The investment case names variable costs (per MWh, per start or per hour) that were recorded in another year's money. They are used as recorded.

* Fix(pypsa-gui): A result whose report records no currency shows the bare amount and says "in the report's currency" beside it, instead of showing euros or "report currency 11 m".

* Fix(pypsa-gui): The investment case names the purchase cost of a plant without an owner in the case's own money, as it would buy it. It named the recorded cost, in the money of the year it was recorded. Stored cases with such a plant show as out of date.

* Fix(pypsa-gui): The investment case is refused, with the field to change, when an escalation rate is -100 % a year or less. It gave zero or negative amounts, or stopped with an error. A business case that builds on it is refused too, and stored cases with such a rate show as out of date.

* Fix(pypsa-gui): The investment case writes very high rates out in full ("100,000,000 %" instead of "1e+08 %").
