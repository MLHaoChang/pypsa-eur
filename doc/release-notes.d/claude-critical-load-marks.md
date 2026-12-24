* Fix(pypsa-gui): A data centre's cooling counts as critical in the reliability study, as it does in the electrical model: the servers stop within minutes without it. The grid-outage test, the failure-mode table and the reliability diagram, and the break-even per MWh of critical load left it out. The certified hours of unserved load always counted it and stay as they were. In a project made before, mark the cooling as critical on its load card; until then a sentence beside these figures names the difference.

* Feat(pypsa-gui): A load can be marked critical itself, wherever it is connected. Its bus and the other loads on it do not become critical with it, and if a single connection feeds it, that connection's outages are counted.

* Fix(pypsa-gui): In the reliability diagram, units on one fuel line that are too small to carry the site alone count at what the other supplies leave over. All of them were needed before, so one unit out read as a site outage.
