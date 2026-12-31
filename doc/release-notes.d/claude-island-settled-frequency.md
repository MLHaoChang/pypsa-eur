* Fix(pypsa-gui): the plan for running without the grid keeps the frequency in range after the loss of the solar plant, of a unit, of the grid or after a load step. It held enough power for each, but not enough droop, so the frequency check could fail in some hours. A battery now counts with the smaller of its free power and what its droop gives within the allowed deviation. Saved solves with the island limits on are out of date, and so are the island study, the island check of a run and the frequency cuts made from them.

* Fix(pypsa-gui): the island check of a run now uses the site's own frequency from the campus file. It checked a 60 Hz site as if it ran at 50 Hz.

* Fix(pypsa-gui): a change of a steady frequency limit in the campus file now removes the stored island study, which was made with the old limit.

* Fix(pypsa-gui): when the grid is lost while the site exports, the plan for running without the grid no longer counts gensets that stand still as taking up the surplus. After the loss of the grid or of a charging battery, gensets that run count with what they can reduce.

* Fix(pypsa-gui): frequency cuts and recommended battery settings from a campus study of an older plan are refused, also after the project is solved again. Run the campus study again first.
