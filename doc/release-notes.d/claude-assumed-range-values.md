* Feat(pypsa-gui): All nine Energy Hub templates now carry sourced failure data for their electrolysers, stores, batteries, engines, fuel cells, wind farms, solar parks and grid connections: a good and a bad case each, with publication, table and page. A goal counts as reached only if it is reached in the bad case too, so some templates change their verdict. Projects created before this release keep their old values.

* Feat(pypsa-gui): New kinds of machine to choose assumed failure data for: diesel engine, gas engine, gas turbine, combined cycle, wind farm, solar park, and a grid connection with or without a transformer or with a spare one. For a spare transformer you can enter the hours until it runs. Wind farms and solar parks fail one machine at a time, not as a whole.

* Change(pypsa-gui): The reliability check of a data centre uses a sourced value for the gas supply line (0.09 h/yr, before 0.1 h/yr). It says that extreme cold, a gas shortage and contracts that let the supplier cut the gas are not counted. The reliability study's simulation still leaves the gas line out.

* Fix(pypsa-gui): A stress with weak sun or wind now also dims a solar park or wind farm that has failure data. Until now such a unit kept its full output in that stress. A unit marked as "outages already in the profile" is still left out.
