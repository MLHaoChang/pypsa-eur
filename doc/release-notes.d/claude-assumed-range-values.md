* Feat(pypsa-gui): All nine Energy Hub templates now carry sourced failure data for their electrolysers, stores, batteries, engines, fuel cells, wind farms, solar parks, grid connections, the data centre's site transformer and the microgrid's hospital feeder: a good and a bad case each, with publication, table and page. A goal counts as reached only if it is reached in the bad case too, so some templates change their verdict. Projects created before this release keep their old values.

* Feat(pypsa-gui): New kinds of machine to choose assumed failure data for: diesel engine, gas engine, gas turbine, combined cycle, wind farm, solar park, and a grid connection with or without a transformer or with a spare one. For a spare transformer you can enter the hours until it runs. Wind farms and solar parks fail one machine at a time, not as a whole: the simulation draws how many of their machines are out, also where the park grows from stage to stage.

* Change(pypsa-gui): The reliability check of a data centre uses a sourced value for the gas supply line (0.09 h/yr, before 0.1 h/yr). It says that extreme cold, a gas shortage and contracts that let the supplier cut the gas are not counted. The reliability study's simulation still leaves the gas line out.

* Fix(pypsa-gui): A stress with weak sun or wind now also dims a solar park or wind farm that has failure data. Until now such a unit kept its full output in that stress. That holds for a unit marked as "outages already in the profile" too. Saved futures that apply such a stress are marked as out of date.

* Feat(pypsa-gui): Reliability results say more about what they leave out: that a battery's failures are counted on average only, and which demand the hours without electricity cover. The "To check" list has one row for each kind of machine with assumed failure data, with the names of the machines.

* Feat(pypsa-gui): Where one machine's assumed failure data decide a goal, the result says whether that machine's own data can settle it, or which other machines matter too.

* Change(pypsa-gui): The note on a sun or wind unit that has both an availability over time and failure data is written in plain words. It says when applying both is right, and Guided shows it as a hint with a link to the asset, no longer as a point to check.
* Fix(pypsa-gui): The reserve margin search no longer says that a goal is out of reach without trying the largest margin the site can have. This happened when its first step went past 500 %.

* Change(pypsa-gui): A search for a plan that reaches the reliability goal does not start where the feeders of loads that must stay on take more hours than the goal in the bad case of their assumed failure data. It now says "not decided" where their good case allows the goal, and "no plan can reach the goal" only where that case misses it too.
