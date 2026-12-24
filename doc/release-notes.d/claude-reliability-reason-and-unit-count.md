* Fix(pypsa-gui): The reliability check now counts a generator in its units when the project names a unit size, in the solver settings, as the build step, or in the island settings. Before, a plant of several units counted as one, so it failed as a whole. Several units can still fail together, which isn't counted yet, so where the goal is reached in only one of the two ways of counting, the result reads "not decided". Stored reliability results of such projects read out of date.

* Fix(pypsa-gui): Units that share a step-up transformer, a fuel line or a grid link now count with the power that is still running, in the reliability check. Before, such a group counted as fully out below a fixed level, so the hours down were too high where the grid and some of the units carry the site together. For the data centre template with its new units built at their largest size, 38.7 hours a year become 21.7.

* Fix(pypsa-gui): When more power supply can't reach the reliability goal, the integrated run and the scenario comparison now say so and name what stands in the way, such as a single transformer, with the value each part would have to reach. Before, the run asked for more supply that couldn't help and ended without a reason.

* Fix(pypsa-gui): The firm power rule accepts a plant that isn't a whole number of units. The rest counts as a smaller last unit.
