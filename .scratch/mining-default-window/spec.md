# Mining: the default calculation must contain the curtailed hours

Status: ready-for-agent. For the builder of task 80, as a separate PR after it.

`project_templates/eh_concentrator.py`: the default window (`WINDOW_HOURS = 1030`, line 96, from early September, weighted to the year) holds none of the 300 hours of 2027 in which the grid cuts the mine from 25 to 15 MW; the template's own note says so (line 580 ff.). Only the year build contains them. A user is asked about the cut and gets a result without it.

Wanted (accuracy first, ACCURACY-FIRST-1; up to 24 h of calculation are allowed): the default answer contains the curtailed hours. Measure first: does the full year solve in reasonable time today (issue 32 made it possible for every template)? Then the full year is the default. If not: a window that includes the cut, with a proof that its weighting gives the year's cost and product. Table old / new of cost, sizes, missed product and reliability to the coordinator before the PR is ready; the owner sees it first. Then check every other template: does its default window leave out an event the user is asked about?

Confirmed on master 01dbd662 (31 December). Two more of the same kind, to be done here:
- Planned maintenance can be entered but is "not counted yet": count it, or don't offer it until it counts.
- The own-site template (`eh_site.py`) calculates one July week repeated through the year: no winter, no season for sun, heat or price. Same measurement, same wish: the full year as default.
