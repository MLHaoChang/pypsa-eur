* Fix(pypsa-gui): A finished Guided study's solve is kept with the run it came from, and an opened, created or imported project starts from an empty solver state.

* Fix(pypsa-gui): For results that came with an imported file, lost load, adequacy, reserve margin and the renewable share now say that the settings of the solve are not known, instead of saying that the solve had none. Importing a file and undoing that import brings the network and its dispatch back without these tables until the next solve; a saved project keeps its stored tables.

* Feat(pypsa-gui): A new report records the source of its figures.
