* Fix(pypsa-gui): On a plan built in stages, the reserve margin that the reliability check asks for is now set for each investment period. One period with a small load, or without any critical load, no longer raises the margin of all the others. Such plans can come out smaller and cheaper.

* Fix(pypsa-gui): Where one investment period misses the availability goal and another has no reliability diagram, the plan now says which period misses the goal and which one is not judged. Periods with the same reason for having no diagram are named together.
