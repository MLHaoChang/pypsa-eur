* Fix(pypsa-gui): Sizing and the finance step now use the same interest rate. Costs in a project are in constant money, but sizing charged them the nominal discount rate (7 %), while the finance step also raises prices by the inflation (2 %). Sizing now takes the inflation off: 7 % with 2 % inflation is 4.90 % real. The rate is used for investments, batteries, reliability upgrades, the campus island study and the present value of later periods.

* Change(pypsa-gui): All example projects state their 2 % inflation. New projects made from them are sized at 4.90 % real, so they invest more, most of all in the staged hydrogen hub. The finance step's NPV can still fall: it replaces battery cells when they wear out, counts tax, and values the end of the study at the nominal rate, which sizing does not.

* Change(pypsa-gui): Projects saved before keep their figures. A saved project with an inflation keeps the old calculation until you switch it under Economics, Rates. A saved project without one is still sized at its stated rate, and the investment case names the difference.

* Fix(pypsa-gui): A contract price fixed in nominal money that takes part in dispatch is now deflated to the money of the first modelled year in the sizing. Billing and the finance step are unchanged.

* Change(pypsa-gui): A discount rate and an inflation that leave a real rate below 0 % are refused, naming both, also when it is an asset's own discount rate; a stored project, snapshot or bundle with such rates is not opened, and the open project stays as it was.

* Known fault(pypsa-gui): Sizing assumes that battery cells last their stated life, 25 years in the examples, while the finance step replaces them when they wear out, for example after 7 years. Sizing can therefore build a battery that is too large, and the new rate makes it larger still. New projects from the hybrid plant, hydrogen hub and concentrator examples are affected. Results now say so beside the battery's size and beside the NPV, with both lives. A later update corrects the sizing.

* Change(pypsa-gui): Costs of reliability upgrades now use the project's own rate instead of a fixed 7 %. In a saved project with 0 % inflation, typing an inflation now changes the sizing, because it is taken out of the discount rate.

* Fix(pypsa-gui): Options for storage or grid connection whose costs differ only by rounding in the solver are now reported as equal, not as a choice.
