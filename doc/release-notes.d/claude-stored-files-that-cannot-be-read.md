* Fix(pypsa-gui): The stored files of a project are checked when they are read, in the same way everywhere, and a part that
  cannot be read is named, with what to do about it: the stored reliability study, the island settings, the island study,
  the applied frequency cuts, harmonic measurements, common-cause groups, grid codes and the notes beside the costs. A
  stored study that cannot be read is reported as such, and it holds back the steps that need a study. Applied cuts that
  cannot be read can be cleared on the page.

* Fix(pypsa-gui): An edit of the network answers with the reason when a value is a list or a number too large to
  calculate with, and changes nothing.

* Feat(pypsa-gui): New limits: a minimum up or down time is at most 8,760 hours, a write-off class at most 100 years, and
  a campus file or asset library in an imported project file at most 2 MB.

* Note(pypsa-gui): Studies stored earlier with a levelised cost of electricity or an ammonia cost need a new run before
  their report can be exported as a PDF.
