* Feat(pypsa-gui): The gas supply line of a site can fail in the reliability simulation. All gas engines, gas turbines and gas-fed fuel cells of the site then stop at once. The good and bad case come from published figures for the country of the site, from the worst of nine countries where none is set, or from your own record.

* Feat(pypsa-gui): A new card "Gas supply" asks whether your gas contract lets the supplier cut the supply, and in which country the site is. It stands in Guided's Site step and in Expert under Connection & grid, on sites with machines on piped gas. What is not answered is listed under "To check".

* Change(pypsa-gui): If the supplier may cut the gas, a reliability goal counts as reached only if the site also reaches it without gas. Otherwise the result reads "not decided", with the hours without electricity with gas and in a year without any gas. If the question is not answered, it reads "Reached, if the gas supply is firm (assumed, not answered)". The two sizing loops follow the same rule. Energy, cost and CO₂ stay those of a year in which the gas flows, and the result says so.

* Change(pypsa-gui): Earlier reliability studies of sites with machines on gas are marked as out of date.
