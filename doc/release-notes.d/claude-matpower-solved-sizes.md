* Feat(pypsa-gui): The MATPOWER file of a project with an up-to-date run has the sizes that the run chose for generators, lines and transformers, with the impedances that belong to them. In a plan of several periods they are the sizes built by the period of the file. What the run did not build is switched off. Without an up-to-date run the file has the entered sizes, and says so.

* Fix(pypsa-gui): The assistant can check a MATPOWER file it exported after a run. It called every such export uncertain.
