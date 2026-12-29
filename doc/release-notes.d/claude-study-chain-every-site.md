* Feat(pypsa-gui): The assistant's study in eight stages, from the inputs to the report, is offered on every project and no longer on the two data-centre templates only: microgrids, hybrid plants, hydrogen, ammonia, concentrators, the generic site and an own network. At the start it says which stages the app can't mark as done yet, and why. That is a limit of the app and holds for data centres too.

* Change(pypsa-gui): Power quality is checked for data-centre loads only, and the app now says so. If it can't tell whether a project has such a load, or the load's set-up is missing, the card reads "Not checked" with the reason. Before, the card was hidden in both cases.

* Fix(pypsa-gui): In two steps of that study the assistant named tools of another kind of project, which refused every time. It now reads the project's own assumptions and its campus study.
